"""
The engine's guards in AArch64 code, and the slow paths they branch to.

A guard tests a property of a value and leaves for a slow path when it does
not hold. The slow paths of AArch64 code lie after the fast code of the unit
and branch back, so leaving their edges out keeps the fast path, as the x86-64
lifter does with its guards. The pass side is the side the holding values
take, whatever the layout:

* is_cell: `tst x, x28` with the not-cell mask holds when the result is zero;
* is_int32: `cmp x, x27` with the number tag holds when x is not below it;
* is_number: `tst x, x27` holds when the result is not zero;
* stack_limit: `cmp sp, limit` holds when sp is not below the limit;
* fence: `ldurb w, [x26, #mutatorShouldBeFenced]` and `cbnz` leave for the fence;
* shape_is: the shape word at offset 12 compared with a constant holds when equal.
"""

from ...arm64 import Immediate, Memory, Register
from .conditions import code_of
from .conventions import INSTANCE_REGISTER, NOT_CELL_MASK_REGISTER, NUMBER_TAG_REGISTER, STACK_REGISTER
from .state import canonical

OFFSET_OF_SHAPE_WORD = 12
HOLDS_WHEN = {
    'is_cell': ('eq',),
    'is_int32': ('hs', 'cs'),
    'is_number': ('ne',),
    'stack_limit': ('hs', 'cs'),
    'shape_is': ('eq',),
}
FAILS_WHEN = {
    'is_cell': ('ne',),
    'is_int32': ('lo', 'cc'),
    'is_number': ('eq',),
    'stack_limit': ('lo', 'cc'),
    'shape_is': ('ne',),
}


def register_name(operand):
    """
    Tracked name of a register operand.

    Args:
        operand (object): An operand.

    Returns:
        str: The name, or None for other operands.
    """
    return canonical(operand.name) if isinstance(operand, Register) else None


def last_writer(instructions, index, register):
    """
    The last instruction before an index that writes a register.

    Args:
        instructions (tuple): Instructions of a block.
        index (int): Index to look before.
        register (str): Tracked register name.

    Returns:
        Instruction: The writer, or None when the block does not write it.
    """
    for place in range(index - 1, -1, -1):
        instruction = instructions[place]
        operands = instruction.operands
        if instruction.mnemonic in ('cmp', 'cmn', 'tst', 'fcmp', 'ccmp'):
            continue
        if instruction.mnemonic.startswith('st') or instruction.is_jump or instruction.is_call:
            if instruction.is_call:
                return instruction
            continue
        if operands and register_name(operands[0]) == register:
            return instruction
    return None


def kind_of_test(instructions, index):
    """
    The property a compare or test before a conditional branch checks.

    Args:
        instructions (tuple): Instructions of the block.
        index (int): Index of the compare or test.

    Returns:
        str: A guard kind, or None.
    """
    test = instructions[index]
    if len(test.operands) != 2:
        return None
    left = register_name(test.operands[0])
    right = test.operands[1]
    right_name = register_name(right)
    if test.mnemonic == 'tst' and right_name == NOT_CELL_MASK_REGISTER:
        return 'is_cell'
    if test.mnemonic == 'tst' and right_name == NUMBER_TAG_REGISTER:
        return 'is_number'
    if test.mnemonic == 'cmp' and right_name == NUMBER_TAG_REGISTER:
        return 'is_int32'
    if test.mnemonic == 'cmp' and left == STACK_REGISTER and right_name is not None:
        return 'stack_limit'
    if test.mnemonic in ('cmp', 'cmn') and left is not None and test.operands[0].size == 4:
        writer = last_writer(instructions, index, left)
        source = writer.operands[-1] if writer is not None and writer.operands else None
        if writer is not None and writer.mnemonic in ('ldur', 'ldr') and isinstance(source, Memory) and source.index is None and source.displacement == OFFSET_OF_SHAPE_WORD and source.base != INSTANCE_REGISTER:
            if isinstance(right, Immediate) or right_name is not None:
                return 'shape_is'
    return None


def fail_target(block, fence_offset):
    """
    The successor of a branch block that a guard's failing values take.

    Args:
        block (BasicBlock): A block that ends in a conditional branch with two successors.
        fence_offset (int): Instance offset of `mutatorShouldBeFenced`, or None.

    Returns:
        int: The failing successor, or None when the branch is no guard.
    """
    instructions = block.instructions
    last = instructions[-1]
    taken, following = block.successors
    if last.mnemonic == 'cbnz' and fence_offset is not None:
        tested = register_name(last.operands[0])
        writer = last_writer(instructions, len(instructions) - 1, tested)
        source = writer.operands[-1] if writer is not None and writer.operands else None
        if writer is not None and writer.mnemonic in ('ldrb', 'ldurb') and isinstance(source, Memory) and source.base == INSTANCE_REGISTER and source.index is None and source.displacement == fence_offset:
            return taken
        return None
    code = code_of(last.mnemonic)
    if code is None or len(instructions) < 2:
        return None
    kind = kind_of_test(instructions, len(instructions) - 2)
    if kind is None:
        return None
    if code in FAILS_WHEN[kind]:
        return taken
    if code in HOLDS_WHEN[kind]:
        return following
    return None


def slow_edges(flow, fence_offset):
    """
    Edges into slow paths: the failing side of engine guards.

    A block a guard fails into is a slow path, so every other branch into it,
    such as an empty-slot test that shares the guard's slow path, is a slow
    edge too.

    Args:
        flow (Arm64ControlFlow): The unit's blocks.
        fence_offset (int): Instance offset of `mutatorShouldBeFenced`, or None.

    Returns:
        set: (block start, target start) edges to leave out.
    """
    edges = set()
    for start, block in flow.blocks.items():
        if block.kind != 'branch' or len(block.successors) != 2:
            continue
        target = fail_target(block, fence_offset)
        if target is not None:
            edges.add((start, target))
    slow = {target for _, target in edges}
    for start, block in flow.blocks.items():
        if len(block.successors) < 2:
            continue
        for target in block.successors:
            if target in slow and any(other not in slow for other in block.successors):
                edges.add((start, target))
    return edges
