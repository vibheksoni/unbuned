"""
Names for the shared stubs that compiled code calls.

Shared code starts the code region and runs up to the first function. Only
stubs the runtime looks up by key are listed in `StubAddresses`; stubs that
compiled code calls directly lose their keys at link time. A listed stub is
named from its key. Any other entry is named from what its body does: the
runtime table entries it calls through the instance, the instance tables it
dispatches through and the listed stubs it reaches. Bodies are laid out in key
order, so the listed stubs around an entry bound the families it can be.
"""

import bisect
import collections
import struct

from ..engine import StubKey, tables_for
from ..x86 import DecodeError, Memory, Register, decode

STUB_ADDRESS_FORMAT = '<QII'
STUB_ADDRESS_SIZE = struct.calcsize(STUB_ADDRESS_FORMAT)
ABSENT_STUB = 0xFFFFFFFF
INSTANCE_REGISTER = 'r13'
RUNTIME_TABLE_OFFSET = 0
POINTER_SIZE = 8
MAX_BODY_INSTRUCTIONS = 600
MAX_BODY_BYTES = 0x4000
ENDS_OF_PATH = ('ret', 'int3', 'hlt', 'ud2', '(bad)')

StubInfo = collections.namedtuple('StubInfo', [
    'offset',
    'name',
    'key',
    'listed',
    'operations',
    'instance_tables',
    'reached',
    'family_range',
])


class StubMap(object):
    """
    Every stub entry of one image, by code offset.
    """

    def __init__(self, image, code=None, end_of_shared_code=None):
        """
        Read the listed stubs and prepare to name the rest.

        Args:
            image (Image): The image whose stubs to name.
            code (bytes): The image's code, read from the image when omitted.
            end_of_shared_code (int): Code offset of the first function; shared code ends there.
        """
        self.image = image
        self.tables = tables_for(image.format_version)
        self.code = code if code is not None else image.code()
        self.end_of_shared_code = end_of_shared_code if end_of_shared_code is not None else len(self.code)
        self.listed = {}
        self.listed_keys = {}
        section = image.section('StubAddresses')
        for index in range(len(section) // STUB_ADDRESS_SIZE):
            bits, offset, _ = struct.unpack_from(STUB_ADDRESS_FORMAT, section, index * STUB_ADDRESS_SIZE)
            if offset == ABSENT_STUB:
                continue
            key = StubKey(bits, self.tables)
            self.listed_keys.setdefault(offset, key)
            self.listed.setdefault(offset, key.name())
        self.listed_offsets = sorted(self.listed_keys)
        self.cache = {}
        self.decoded = {}

    def is_shared(self, offset):
        """
        Whether a code offset lies in shared code.

        Args:
            offset (int): Code offset.

        Returns:
            bool: True for offsets below the first function.
        """
        return 0 <= offset < self.end_of_shared_code

    def runtime_entry(self, index):
        """
        Name of a runtime table entry.

        Args:
            index (int): Entry number, the byte offset in the table divided by 8.

        Returns:
            str: The operation name without its `operationAOT` prefix, or `entry<n>`.
        """
        entries = self.tables.runtime_entries
        if 0 <= index < len(entries):
            name = entries[index]
            return name[len('operationAOT'):] if name.startswith('operationAOT') else name
        return 'entry{}'.format(index)

    def family_range(self, offset):
        """
        Families a stub entry can belong to, from the listed stubs around it.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            tuple: (lowest family index, highest family index).
        """
        place = bisect.bisect_left(self.listed_offsets, offset)
        families = self.tables.stub_families
        below = self.listed_keys[self.listed_offsets[place - 1]].family_index if place > 0 else 0
        above = self.listed_keys[self.listed_offsets[place]].family_index if place < len(self.listed_offsets) else len(families) - 1
        return (min(below, above), max(below, above))

    def describe(self, offset):
        """
        Describe the stub entry at a code offset.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            StubInfo: What is known about the entry.
        """
        info = self.cache.get(offset)
        if info is None:
            info = self.build(offset)
            self.cache[offset] = info
        return info

    def name_of(self, offset):
        """
        Readable name of the stub entry at a code offset.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            str: The name.
        """
        return self.describe(offset).name

    def build(self, offset):
        """
        Work out what the entry at a code offset is.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            StubInfo: The description.
        """
        if offset in self.listed:
            key = self.listed_keys[offset]
            return StubInfo(offset, self.listed[offset], key, True, (), (), (), (key.family_index, key.family_index))
        operations, instance_tables, reached = self.scan(offset)
        return StubInfo(offset, self.compose_name(offset, operations, instance_tables, reached), None, False,
                        operations, instance_tables, reached, self.family_range(offset))

    def compose_name(self, offset, operations, instance_tables, reached):
        """
        Make a name for an unlisted entry from what its body does.

        Args:
            offset (int): Code offset of the entry.
            operations (tuple): Runtime operations the body calls.
            instance_tables (tuple): Instance offsets of tables the body dispatches through.
            reached (tuple): Names of listed stubs the body reaches.

        Returns:
            str: The name.
        """
        if reached and not operations:
            return '{}@{:x}'.format(reached[0], offset)
        if operations:
            return '{}@{:x}'.format('_'.join(operations[:2]), offset)
        if instance_tables:
            return 'Dispatch{:x}@{:x}'.format(instance_tables[0], offset)
        return 'stub@{:x}'.format(offset)

    def scan(self, offset):
        """
        Walk the body behind an entry and collect what it calls.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            tuple: (operations, instance tables, listed stubs reached), each a tuple in order of discovery.
        """
        operations = []
        instance_tables = []
        reached = []
        pending = [offset]
        visited = set()
        budget = MAX_BODY_INSTRUCTIONS
        while pending and budget > 0:
            start = pending.pop()
            if start in visited or not self.is_shared(start):
                continue
            visited.add(start)
            table_registers = set()
            for instruction in self.walk(start):
                budget -= 1
                if budget <= 0:
                    break
                mnemonic = instruction.mnemonic
                operands = instruction.operands
                if mnemonic == 'mov' and len(operands) == 2 and isinstance(operands[0], Register):
                    source = operands[1]
                    if isinstance(source, Memory) and source.base == INSTANCE_REGISTER and source.index is None and source.displacement == RUNTIME_TABLE_OFFSET:
                        table_registers.add(operands[0].name)
                    else:
                        table_registers.discard(operands[0].name)
                if mnemonic in ('call', 'jmp') and operands:
                    target = operands[0]
                    if isinstance(target, Memory):
                        self.note_indirect(target, table_registers, operations, instance_tables)
                    elif instruction.target is not None:
                        destination = instruction.target
                        if destination in self.listed and destination != offset:
                            name = self.listed[destination]
                            if name not in reached:
                                reached.append(name)
                        elif mnemonic == 'jmp' and self.is_shared(destination):
                            pending.append(destination)
                elif instruction.is_conditional_jump and instruction.target is not None and self.is_shared(instruction.target):
                    pending.append(instruction.target)
                if mnemonic in ENDS_OF_PATH or mnemonic == 'jmp':
                    break
        return tuple(operations), tuple(instance_tables), tuple(reached)

    def walk(self, start):
        """
        Decode instructions one at a time from a code offset.

        Args:
            start (int): Code offset to start at.

        Instructions are decoded once per offset and kept, since many entries
        lead into the same shared code.

        Yields:
            Instruction: Each instruction until shared code ends or decoding fails.
        """
        offset = start
        end = min(start + MAX_BODY_BYTES, self.end_of_shared_code)
        decoded = self.decoded
        while offset < end:
            instruction = decoded.get(offset, False)
            if instruction is False:
                try:
                    instruction = decode(self.code, offset, offset)
                except (DecodeError, IndexError):
                    instruction = None
                decoded[offset] = instruction
            if instruction is None:
                return
            yield instruction
            offset += instruction.size

    def note_indirect(self, target, table_registers, operations, instance_tables):
        """
        Record an indirect call or jump through memory.

        Args:
            target (Memory): The memory operand called through.
            table_registers (set): Registers holding the runtime table pointer.
            operations (list): Runtime operations found so far, extended in place.
            instance_tables (list): Instance tables found so far, extended in place.
        """
        if target.base in table_registers and target.index is None:
            name = self.runtime_entry(target.displacement // POINTER_SIZE)
            if name not in operations:
                operations.append(name)
        elif target.base == INSTANCE_REGISTER and target.index is not None:
            if target.displacement not in instance_tables:
                instance_tables.append(target.displacement)
