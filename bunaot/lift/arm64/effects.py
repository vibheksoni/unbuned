"""
Registers each AArch64 instruction reads and writes, for liveness.

The first operand is the destination of most instructions. Stores, compares,
tests and the compare-and-branch forms read every register they name; loads
and load pairs write their transfer registers; `movk` and the bitfield inserts
read the register they write. A memory operand reads its base and index and,
with a pre- or post-index, writes its base back. Calls write every register a
call may change and read the registers the callee is known to read.
"""

from ...arm64 import Memory, Register
from .conventions import DEFAULT_STUB_READS, RESULT_REGISTER
from .state import canonical
from .steps import LOAD_PAIRS, LOADS

READ_ONLY = frozenset((
    'cmp', 'cmn', 'tst', 'ccmp', 'ccmn', 'fcmp', 'fcmpe', 'fccmp', 'fccmpe', 'cbz', 'cbnz', 'tbz', 'tbnz',
    'br', 'blr', 'b', 'bl', 'ret', 'prfm', 'prfum',
))
READS_DESTINATION = frozenset(('movk', 'bfi', 'bfxil', 'bfm'))
IGNORED = ('xzr', 'sp')


def operand_registers(operand):
    """
    Registers a memory operand reads, and the one it writes back.

    Args:
        operand (Memory): The operand.

    Returns:
        tuple: (set of registers read, register written back or None).
    """
    read = set()
    if operand.base:
        read.add(canonical(operand.base))
    if operand.index:
        read.add(canonical(operand.index))
    written = canonical(operand.base) if operand.mode in ('pre', 'post') else None
    return read, written


def instruction_effects(instruction, inside, call_reads, call_writes):
    """
    Registers an instruction reads and writes.

    Args:
        instruction (Instruction): The instruction.
        inside (callable): Whether a code offset lies in the unit.
        call_reads (callable): Registers a call or exit to a code offset reads, or None when unknown.
        call_writes (callable): Registers a call to a code offset, or None for an indirect call, may change.

    Returns:
        tuple: (set of registers read, set of registers written), tracked names.
    """
    read = set()
    written = set()
    mnemonic = instruction.mnemonic
    operands = instruction.operands
    stores = mnemonic.startswith('st')
    loads = mnemonic in LOADS or mnemonic in LOAD_PAIRS
    for position, operand in enumerate(operands):
        if isinstance(operand, Memory):
            used, moved = operand_registers(operand)
            read |= used
            if moved:
                written.add(moved)
        elif isinstance(operand, Register):
            name = canonical(operand.name)
            if mnemonic in READ_ONLY or stores:
                read.add(name)
            elif loads:
                written.add(name)
            elif position == 0:
                written.add(name)
                if mnemonic in READS_DESTINATION:
                    read.add(name)
            else:
                read.add(name)
    if instruction.is_call or (instruction.is_jump and not instruction.is_conditional_jump and (instruction.target is None or not inside(instruction.target))):
        known = call_reads(instruction.target) if instruction.target is not None else None
        read.update(known if known is not None else DEFAULT_STUB_READS)
        if instruction.is_call:
            written.update(call_writes(instruction.target))
    if instruction.is_return:
        read.add(RESULT_REGISTER)
    for name in IGNORED:
        read.discard(name)
        written.discard(name)
    return read, written
