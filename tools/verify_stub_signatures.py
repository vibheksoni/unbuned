"""
Check the register claims of the stub signatures against the call sites of a real binary.

`bunaot.lift.signatures` says which registers carry the inputs and the
arguments of a call to each stub. This tool takes the direct calls that a
compiled image makes to its listed stubs, samples them per family, and looks
backwards from each call through the instructions of its function. Each
claimed register gets one of four outcomes: written, when the nearest write
before the call sets it; live on entry, when the search reaches the start of
the function without a write; blocked, when a call that clobbers it comes
first, where a call returns in rax and clobbers only what the image shows; and
absent, when the window runs out first. A site passes when none of its claims
is blocked or absent. The report gives, per family, the share of passing sites,
the share of consistent claims for each register, and the four outcome shares.
Calls to stubs the image does not list are taken to clobber every caller-saved
register, which is why blocked outcomes are an upper bound.

The tool also cross-checks the convention flag that the image stores in
`StubAddresses` against the recipes, and resolves the site names that
`CallMethodAtSite` immediates name, from the `mov r10d, imm32` before each call.

Usage:

    python tools/verify_stub_signatures.py [--binary PATH] [--per-family N] [--seed S] [--family NAME ...]
"""

import argparse
import bisect
import collections
import mmap
import os
import random
import re
import struct
import sys

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPOSITORY)

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.functions import FunctionTable
from unbuned.bunaot.lift import signatures
from unbuned.bunaot.lift.stubs import StubMap
from unbuned.bunaot.program_tables import ProgramTables
from unbuned.bunaot.sites import SiteNames
from unbuned.bunaot.x86 import DecodeError, Immediate, Register, decode

DEFAULT_BINARY = 'C:/Users/win/.local/bin/claude.exe'
DEFAULT_PER_FAMILY = 300
DEFAULT_SEED = 7
STUB_ADDRESS_FORMAT = '<QII'
STUB_ADDRESS_SIZE = struct.calcsize(STUB_ADDRESS_FORMAT)
ABSENT_STUB = 0xFFFFFFFF
CALLED_BY_CODE = 'CalledByCode'
CLOBBERS_ONLY_SCRATCH = 'ClobbersOnlyScratch'
CALLER_SAVED = frozenset(('rax', 'rcx', 'rdx', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11'))
NO_DESTINATION = frozenset((
    'cmp', 'test', 'push', 'jmp', 'call', 'ret', 'nop', 'int3', 'ud2', 'hlt', 'bt',
    'ucomisd', 'ucomiss', 'comisd', 'comiss',
))
IMPLICIT_PAIRS = {
    'div': ('rax', 'rdx'),
    'idiv': ('rax', 'rdx'),
    'mul': ('rax', 'rdx'),
    'cqo': ('rdx',),
    'cdq': ('rdx',),
}
WINDOW = 400
CALL_PATTERN = re.compile(b'(?=\xe8(....))', re.S)
UNIT_CACHE = 256
SITE_DISTANCE_MOVE = 'mov'


def register_names():
    """
    Map every general-purpose register name, in any width, to its 64-bit name.

    Returns:
        dict: Map of names such as `eax`, `r8d` or `dil` to `rax`, `r8` or `rdi`.
    """
    wide = ['rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi'] + ['r{}'.format(number) for number in range(8, 16)]
    narrow = ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi'] + ['r{}d'.format(number) for number in range(8, 16)]
    words = ['ax', 'cx', 'dx', 'bx', 'sp', 'bp', 'si', 'di'] + ['r{}w'.format(number) for number in range(8, 16)]
    bytes_ = ['al', 'cl', 'dl', 'bl', 'spl', 'bpl', 'sil', 'dil'] + ['r{}b'.format(number) for number in range(8, 16)]
    high = {'ah': 'rax', 'ch': 'rcx', 'dh': 'rdx', 'bh': 'rbx'}
    names = {}
    for group in (narrow, words, bytes_):
        for name, full in zip(group, wide):
            names[name] = full
    names.update(high)
    for full in wide:
        names[full] = full
    return names


REGISTERS = register_names()


def canonical(name):
    """
    Give the 64-bit name of a register operand.

    Args:
        name (str): The register's name in any width.

    Returns:
        str|None: The 64-bit name, or None for a register the table does not name.
    """
    return REGISTERS.get(name)


def destinations(instruction):
    """
    List the 64-bit registers that an instruction writes.

    Args:
        instruction (Instruction): A decoded instruction.

    Returns:
        set: The 64-bit names of the registers it writes.
    """
    mnemonic = instruction.mnemonic
    if mnemonic in NO_DESTINATION or mnemonic.startswith('j'):
        return set()
    if mnemonic in IMPLICIT_PAIRS:
        return set(IMPLICIT_PAIRS[mnemonic])
    if not instruction.operands:
        return set()
    if mnemonic == 'xchg':
        return set(canonical(operand.name) for operand in instruction.operands if isinstance(operand, Register))
    first = instruction.operands[0]
    if isinstance(first, Register):
        name = canonical(first.name)
        return {name} if name else set()
    return set()


WRITTEN = 'written'
LIVE_IN = 'live_in'
BLOCKED = 'blocked'
ABSENT = 'absent'


def scan_write(window, index, register, clobbers_call):
    """
    Search backwards from a call for the nearest write of a register.

    A call returns in rax, so it counts as a write of rax. For any other
    caller-saved register, a call that clobbers it ends the search as blocked,
    and a call that keeps it lets the search go on. A search that reaches the
    start of the function without a write finds the register live on entry.
    A search that runs out of window first is absent.

    Args:
        window (list): Instructions of the function, in address order.
        index (int): Position of the call in the list.
        register (str): The 64-bit name of the register.
        clobbers_call (callable): Takes a call instruction and tells whether that call clobbers the register.

    Returns:
        str: `written`, `live_in` when the function starts with the value, `blocked` by a clobbering call, or `absent` from the window.
    """
    for position in range(index - 1, max(-1, index - WINDOW - 1), -1):
        instruction = window[position]
        if instruction.mnemonic == 'call':
            if register == 'rax':
                return WRITTEN
            if register in CALLER_SAVED and clobbers_call(instruction):
                return BLOCKED
            continue
        if register in destinations(instruction):
            return WRITTEN
    if index - WINDOW - 1 < 0:
        return LIVE_IN
    return ABSENT


def written_before(window, index, register, clobbers_call):
    """
    Tell whether the nearest write of a register before an index writes it with a value.

    Args:
        window (list): Instructions of the function, in address order.
        index (int): Position of the call in the list.
        register (str): The 64-bit name of the register.
        clobbers_call (callable): Takes a call instruction and tells whether that call clobbers the register.

    Returns:
        bool: True when a write before the call sets the register.
    """
    return scan_write(window, index, register, clobbers_call) == WRITTEN


class UnitDecoder(object):
    """
    Decodes the functions that hold the call sites, and keeps the last few of them.
    """

    def __init__(self, code, units):
        """
        Hold the code and the function units that index it.

        Args:
            code (bytes): The code of the image.
            units (list): Function units, each with `start` and `end` code offsets.
        """
        self.code = code
        self.units = sorted(units, key=lambda unit: unit.start)
        self.starts = [unit.start for unit in self.units]
        self.cache = collections.OrderedDict()

    def unit_of(self, position):
        """
        Find the function unit that holds a code offset.

        Args:
            position (int): Code offset.

        Returns:
            Unit|None: The unit, or None when the offset is in no unit.
        """
        index = bisect.bisect_right(self.starts, position) - 1
        if index < 0:
            return None
        unit = self.units[index]
        return unit if position < unit.end else None

    def decoded(self, unit):
        """
        Decode a function unit from its first byte, and remember it.

        Args:
            unit (Unit): The unit to decode.

        Returns:
            tuple: The instructions in address order, and a map from address to position.
        """
        if unit.start in self.cache:
            self.cache.move_to_end(unit.start)
            return self.cache[unit.start]
        instructions = []
        offset = unit.start
        while offset < unit.end:
            try:
                instruction = decode(self.code, offset, offset)
            except DecodeError:
                break
            instructions.append(instruction)
            offset += instruction.size
        positions = {instruction.address: index for index, instruction in enumerate(instructions)}
        self.cache[unit.start] = (instructions, positions)
        if len(self.cache) > UNIT_CACHE:
            self.cache.popitem(last=False)
        return self.cache[unit.start]

    def window_of(self, position):
        """
        Give the instructions of the function that holds a call, and the call's position in them.

        Args:
            position (int): Code offset of the call instruction.

        Returns:
            tuple: The instructions of the function and the index of the call, or (None, None).
        """
        unit = self.unit_of(position)
        if unit is None:
            return None, None
        instructions, positions = self.decoded(unit)
        index = positions.get(position)
        if index is None:
            return None, None
        return instructions, index


def site_distance_before(window, index):
    """
    Read the immediate that the nearest `mov r10d, imm` before a call loads.

    Args:
        window (list): Instructions of the function.
        index (int): Position of the call.

    Returns:
        int|None: The immediate, or None when r10 is not loaded by a constant move before the call.
    """
    for position in range(index - 1, max(-1, index - WINDOW - 1), -1):
        instruction = window[position]
        if instruction.mnemonic == 'call':
            return None
        if 'r10' in destinations(instruction):
            operands = instruction.operands
            if instruction.mnemonic == SITE_DISTANCE_MOVE and len(operands) == 2 and isinstance(operands[1], Immediate):
                return operands[1].value
            return None
    return None


class Verifier(object):
    """
    Holds the loaded image and runs the checks of the signatures against its call sites.
    """

    def __init__(self, binary):
        """
        Load the stub entries, the functions and the site names of an image.

        Args:
            binary (str): Path of the executable that carries the image.
        """
        handle = open(binary, 'rb')
        self.data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(self.data)
        location = bunaot.find_image(self.data, section.file_offset, section.file_offset + section.size)
        self.image = bunaot.Image(self.data, location.offset)
        tables = ProgramTables(self.image)
        text = bunaot.ImageText(self.image)
        self.functions = FunctionTable(self.image, tables, text)
        self.code = self.image.code()
        self.shared_end = self.functions.units[0].start
        self.stubs = StubMap(self.image, self.code, self.shared_end)
        self.sites = SiteNames(self.image, text)
        self.decoder = UnitDecoder(self.code, self.functions.units)
        self.convention_flags = self.read_convention_flags()
        self.calls = None

    def call_clobbers(self, instruction):
        """
        Tell whether a call clobbers the caller-saved registers, as far as the image shows.

        A direct call to a listed shared stub whose family clobbers only scratch
        registers keeps the rest. Any other call, including a call to a stub the
        image does not list, is taken to clobber them all.

        Args:
            instruction (Instruction): The call instruction.

        Returns:
            bool: False only for a call to a listed stub that clobbers only scratch registers.
        """
        target = instruction.target
        if target is None or target >= self.shared_end:
            return True
        key = self.stubs.listed_keys.get(target)
        if key is None or key.family is None:
            return True
        return CLOBBERS_ONLY_SCRATCH not in key.family.columns

    def read_convention_flags(self):
        """
        Read the uses-calling-convention flag that each listed stub carries in the image.

        Returns:
            dict: Map of code offset to the flag, for every listed stub with a code offset.
        """
        section = self.image.section('StubAddresses')
        flags = {}
        for index in range(len(section) // STUB_ADDRESS_SIZE):
            _, offset, uses = struct.unpack_from(STUB_ADDRESS_FORMAT, section, index * STUB_ADDRESS_SIZE)
            if offset != ABSENT_STUB:
                flags.setdefault(offset, bool(uses))
        return flags

    def direct_calls(self):
        """
        Find the direct calls from compiled code to listed stubs.

        Returns:
            list: Tuples of the call's code offset and the stub entry it calls.
        """
        if self.calls is None:
            calls = []
            for match in CALL_PATTERN.finditer(self.code, self.shared_end):
                position = match.start()
                target = position + 5 + struct.unpack('<i', match.group(1))[0]
                if 0 <= target < self.shared_end and target in self.stubs.listed_keys:
                    calls.append((position, target))
            self.calls = calls
        return self.calls


def sample_calls(verifier, families, per_family, seed):
    """
    Group the direct calls by family and sample each group.

    Args:
        verifier (Verifier): The loaded image.
        families (set|None): Family names to keep, or None for every family.
        per_family (int): Largest sample per family.
        seed (int): Seed of the sampling.

    Returns:
        dict: Map of family name to a list of `(call offset, key)` pairs.
    """
    groups = collections.defaultdict(list)
    for position, target in verifier.direct_calls():
        key = verifier.stubs.listed_keys[target]
        if key.family is None:
            continue
        if families is not None and key.family.name not in families:
            continue
        groups[key.family.name].append((position, key))
    random.seed(seed)
    sample = {}
    for name in sorted(groups):
        calls = groups[name]
        sample[name] = random.sample(calls, min(per_family, len(calls)))
    return sample


def claims_of(signature):
    """
    List the registers that a signature claims a call writes before it.

    Args:
        signature (StubSignature): The signature of the stub.

    Returns:
        list: Tuples of role and register name, for the inputs and the arguments that are registers.
    """
    claims = [(role, register) for role, register in sorted(signature.inputs.items())]
    if signature.details['arguments_rule'] != 'dynamic':
        claims += [('argument{}'.format(index), register) for index, register in enumerate(signature.arguments) if register != signatures.STACK_MARKER]
    return claims


def check_family(verifier, name, calls):
    """
    Check every sampled call of one family against its signature.

    Args:
        verifier (Verifier): The loaded image.
        name (str): The family name.
        calls (list): `(call offset, key)` pairs of the family.

    Returns:
        dict: Counts of sites, of passing sites, of written claims per role, and of the site names resolved.
    """
    result = {'sites': 0, 'passed': 0, 'roles': collections.Counter(), 'claims': collections.Counter(), 'outcomes': collections.Counter(), 'names': [], 'unreadable': 0}
    for position, key in calls:
        signature = signatures.signature_of(key)
        if signature is None:
            continue
        instructions, index = verifier.decoder.window_of(position)
        if instructions is None:
            result['unreadable'] += 1
            continue
        result['sites'] += 1
        passed = True
        for role, register in claims_of(signature):
            result['claims'][role] += 1
            outcome = scan_write(instructions, index, register, verifier.call_clobbers)
            result['outcomes'][outcome] += 1
            if outcome in (WRITTEN, LIVE_IN):
                result['roles'][role] += 1
            else:
                passed = False
        if passed:
            result['passed'] += 1
        if name == 'CallMethodAtSite' and len(result['names']) < 8:
            distance = site_distance_before(instructions, index)
            if distance is not None:
                number = verifier.sites.site_number_of_distance(distance)
                if number is not None:
                    result['names'].append(verifier.sites.name_of(number))
    return result


def convention_report(verifier):
    """
    Compare the convention flag of every listed stub with the recipe of its family.

    The image sets the flag only for stubs of the `CalledByCode` linkage, so the
    other linkages are counted apart and are expected to carry no flag.

    Args:
        verifier (Verifier): The loaded image.

    Returns:
        tuple: Stubs compared for `CalledByCode`, those that disagree, and listed stubs of other linkages.
    """
    compared = 0
    disagree = 0
    other = 0
    for offset, key in verifier.stubs.listed_keys.items():
        recipes = signatures.recipes_for(key.tables.format_version).RECIPES
        if key.family is None or key.family.name not in recipes:
            continue
        flag = verifier.convention_flags.get(offset)
        if key.family.kind != CALLED_BY_CODE:
            other += 1
            continue
        if flag is None:
            continue
        compared += 1
        if flag != recipes[key.family.name][0]:
            disagree += 1
    return compared, disagree, other


def percent(part, whole):
    """
    Give a share as a percentage with one decimal.

    Args:
        part (int): The numerator.
        whole (int): The denominator.

    Returns:
        str: The percentage, or `-` when the denominator is zero.
    """
    if whole == 0:
        return '-'
    return '{:.1f}'.format(100.0 * part / whole)


def print_report(results, calls_total, convention):
    """
    Print the per-family table and the cross-checks.

    Args:
        results (dict): Family name to the result of `check_family`.
        calls_total (int): Number of direct calls to listed stubs in the image.
        convention (tuple): Stubs compared and stubs that disagree on the convention flag.
    """
    print('direct calls to listed stubs: {}'.format(calls_total))
    print('convention flag against recipe (CalledByCode): {} compared, {} disagree; {} other-linkage stubs unflagged'.format(convention[0], convention[1], convention[2]))
    print('family  sites  pass%  claims (role pass%)')
    for name in sorted(results, key=lambda item: -results[item]['sites']):
        result = results[name]
        roles = ', '.join(
            '{} {}'.format(role, percent(result['roles'][role], result['claims'][role]))
            for role in sorted(result['claims'])
        )
        outcomes = result['outcomes']
        total = sum(outcomes.values())
        print('{} {} {} [{}]'.format(name, result['sites'], percent(result['passed'], result['sites']), roles))
        print('    claims {}: written {}%, live on entry {}%, blocked by a call {}%, absent from window {}%'.format(
            total, percent(outcomes[WRITTEN], total), percent(outcomes[LIVE_IN], total), percent(outcomes[BLOCKED], total), percent(outcomes[ABSENT], total)))
        if result['names']:
            print('    site names: {}'.format(', '.join(str(item) for item in result['names'])))


def parse_arguments(argv):
    """
    Read the command line.

    Args:
        argv (list): Arguments after the program name.

    Returns:
        argparse.Namespace: The binary, the sample size, the seed and the families to check.
    """
    parser = argparse.ArgumentParser(description='Check stub signature register claims against real call sites.')
    parser.add_argument('--binary', default=DEFAULT_BINARY)
    parser.add_argument('--per-family', type=int, default=DEFAULT_PER_FAMILY)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--family', action='append', default=None)
    return parser.parse_args(argv)


def main(argv):
    """
    Load the binary, sample the calls, check every family and print the report.

    Args:
        argv (list): Arguments after the program name.

    Returns:
        int: Zero when the report was printed.
    """
    options = parse_arguments(argv)
    verifier = Verifier(options.binary)
    families = set(options.family) if options.family else None
    sample = sample_calls(verifier, families, options.per_family, options.seed)
    results = {}
    for name in sorted(sample):
        results[name] = check_family(verifier, name, sample[name])
    total = sum(len(calls) for calls in sample.values())
    print_report(results, total, convention_report(verifier))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
