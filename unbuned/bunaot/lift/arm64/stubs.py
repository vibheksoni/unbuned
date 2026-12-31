"""
Names for the shared stubs that compiled AArch64 code calls.

A `bl` reaches 128 MiB either way, so an AArch64 image places its shared code
where every unit reaches it, and a large image places several copies of it.
`SharedCodeCopies` holds the code offset of each copy and
`ImageHeader::code.sharedCodeSize` their common size; `Image::locate` in
`image/AOTImage.cpp` treats an offset as stub code when it lies within that
size after a copy, and `Image::stubAddress` adds the offset `StubAddresses`
records to the first copy. So a target is shared code when it falls inside a
copy, and its offset within the copy, moved to the first copy, is what the
listed stubs and every cache here are keyed by.

Unlisted entries are named from their bodies the way `StubMap` names them for
x86-64: by the runtime operations they call through the instance's runtime
table, the instance tables they dispatch through and the listed stubs they
reach.
"""

import struct

from ...arm64 import DecodeError, Memory, Register, decode
from ..stubs import MAX_BODY_BYTES, MAX_BODY_INSTRUCTIONS, POINTER_SIZE, RUNTIME_TABLE_OFFSET, StubMap
from .conventions import INSTANCE_REGISTER

COPY_FORMAT = '<I'
ENDS_OF_PATH = ('ret', 'udf', 'brk', 'hlt', '(bad)')


def shared_code_copies(image):
    """
    Code offsets of the copies of shared code.

    Args:
        image (Image): The image.

    Returns:
        tuple: Offsets in increasing order.
    """
    section = image.section('SharedCodeCopies')
    count = len(section) // struct.calcsize(COPY_FORMAT)
    return struct.unpack('<{}I'.format(count), section[:count * 4])


class Arm64StubMap(StubMap):
    """
    Every stub entry of one AArch64 image, by code offset in the first copy of shared code.
    """

    def __init__(self, image, code):
        """
        Read the listed stubs and the copies of shared code.

        Args:
            image (Image): The image whose stubs to name.
            code (bytes): The image's code.
        """
        self.copies = shared_code_copies(image) or (0,)
        self.shared_size = image.header.code.shared_code_size
        self.first_copy = self.copies[0]
        StubMap.__init__(self, image, code, self.first_copy + self.shared_size)
        self.listed = {self.first_copy + offset: name for offset, name in self.listed.items()}
        self.listed_keys = {self.first_copy + offset: key for offset, key in self.listed_keys.items()}
        self.listed_offsets = sorted(self.listed_keys)

    def copy_of(self, offset):
        """
        The copy of shared code a code offset lies in.

        Args:
            offset (int): Code offset.

        Returns:
            int: Code offset of the copy, or None outside shared code.
        """
        for copy in self.copies:
            if copy <= offset < copy + self.shared_size:
                return copy
        return None

    def is_shared(self, offset):
        """
        Whether a code offset lies in a copy of shared code.

        Args:
            offset (int): Code offset.

        Returns:
            bool: True inside a copy.
        """
        return offset is not None and self.copy_of(offset) is not None

    def canonical(self, offset):
        """
        The offset in the first copy that stands for an offset in any copy.

        Args:
            offset (int): Code offset inside shared code.

        Returns:
            int: The same place in the first copy, or the offset itself outside shared code.
        """
        copy = self.copy_of(offset)
        if copy is None:
            return offset
        return offset - copy + self.first_copy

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
            loaded = {}
            for instruction in self.walk(start):
                budget -= 1
                if budget <= 0:
                    break
                mnemonic = instruction.mnemonic
                operands = instruction.operands
                self.note_load(instruction, table_registers, loaded, instance_tables)
                if mnemonic in ('blr', 'br') and operands and isinstance(operands[0], Register):
                    name = loaded.get(operands[0].name)
                    if name is not None and name not in operations:
                        operations.append(name)
                elif mnemonic in ('bl', 'b') and instruction.target is not None:
                    destination = instruction.target
                    if destination in self.listed and destination != offset:
                        name = self.listed[destination]
                        if name not in reached:
                            reached.append(name)
                    elif mnemonic == 'b' and self.is_shared(destination):
                        pending.append(destination)
                elif instruction.is_conditional_jump and instruction.target is not None and self.is_shared(instruction.target):
                    pending.append(instruction.target)
                if mnemonic in ENDS_OF_PATH or mnemonic in ('b', 'br'):
                    break
        return tuple(operations), tuple(instance_tables), tuple(reached)

    def note_load(self, instruction, table_registers, loaded, instance_tables):
        """
        Follow the loads that reach a runtime operation through the instance.

        `ldur x11, [x26]` loads the runtime table, `ldr x11, [x11, #0xf8]` an
        entry of it, and `blr x11` calls the entry.

        Args:
            instruction (Instruction): The instruction.
            table_registers (set): Registers holding the runtime table, updated in place.
            loaded (dict): Register to the operation name it holds, updated in place.
            instance_tables (list): Instance tables dispatched through, extended in place.
        """
        operands = instruction.operands
        if not instruction.mnemonic.startswith('ld') or len(operands) < 2 or not isinstance(operands[0], Register):
            if operands and isinstance(operands[0], Register) and instruction.mnemonic not in ('blr', 'br', 'cbz', 'cbnz', 'tbz', 'tbnz', 'cmp', 'cmn', 'tst'):
                table_registers.discard(operands[0].name)
                loaded.pop(operands[0].name, None)
            return
        destination = operands[0].name
        source = operands[-1]
        from_table = isinstance(source, Memory) and source.base in table_registers and source.index is None
        table_registers.discard(destination)
        loaded.pop(destination, None)
        if not isinstance(source, Memory):
            return
        if source.base == INSTANCE_REGISTER and source.index is None and source.displacement == RUNTIME_TABLE_OFFSET:
            table_registers.add(destination)
        elif from_table:
            loaded[destination] = self.runtime_entry(source.displacement // POINTER_SIZE)
        elif source.base == INSTANCE_REGISTER and source.index is not None:
            if source.displacement not in instance_tables:
                instance_tables.append(source.displacement)

    def walk(self, start):
        """
        Decode instructions one at a time from a code offset.

        Args:
            start (int): Code offset to start at.

        Yields:
            Instruction: Each instruction until the copy of shared code ends or decoding fails.
        """
        copy = self.copy_of(start)
        if copy is None:
            return
        offset = start
        end = min(start + MAX_BODY_BYTES, copy + self.shared_size)
        while offset < end:
            try:
                instruction = decode(self.code, offset, offset)
            except DecodeError:
                return
            yield instruction
            offset += instruction.size
