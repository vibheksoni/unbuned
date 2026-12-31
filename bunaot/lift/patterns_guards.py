"""
Recognizers for the test-and-branch sequences that compiled code emits.

A guard is a `cmp` or a `test` followed by a conditional jump, or a poll, which
is an access to the loop poll page that faults once the page is protected and
needs no branch of its own. Each recognizer names the property it checks (a
cell, an int32, a shape, a cell type range and so on), the register it checks
and the two paths out of it. The pass and fail paths come from the flags that
the jump reads: a small flag model evaluates the jump on representative values
of the property, so the path that the holding values take is the pass path,
whatever the layout of the code. A type range is the exception. Its pass path
is the fall-through, its fail path the jump target, and its byte sets are
reported so that the lifter can read the jump either way.
"""

from ..x86 import Immediate, Memory, Register
from .patterns_types import Guard, canonical_register
from .patterns_values import (
    MASK32,
    MASK64,
    NOT_CELL_MASK,
    NUMBER_TAG,
    OFFSET_OF_CELL_STATE,
    OFFSET_OF_SHAPE_WORD,
    VALUE_UNDEFINED,
    canonical_of,
    shape_of_word,
)

OFFSET_OF_SHAPE_HIGH_BYTE = OFFSET_OF_SHAPE_WORD + 3
OFFSET_OF_TYPE_BYTE = 5
SLIM_CLOSURE_BYTES = frozenset(range(0x40, 0x80))
COMPILED_OBJECT_BYTES = frozenset(range(0x80, 0x100))
BARRIER_LOOKBACK = 8
BYTE_SPLITS = {}
CELL_SAMPLE = 0x00007F0000001000
STACK_SAMPLE = 0x00007F0000000000
INT32_SAMPLE = 0xFFFE000000000005
DOUBLE_SAMPLE = (1 << 49) + 0x3FF0000000000000
OTHER_SAMPLE = 0x2
UNDEFINED_OR_NULL_MASK = (~VALUE_UNDEFINED) & MASK64
TEST_MNEMONICS = ('cmp', 'test')


class GuardContext(object):
    """
    The instance offsets and image counts that the guard recognizers consult.
    """

    def __init__(self, members, poll_offset, number_of_shapes, stack_limit_in_mirror):
        """
        Hold what the recognizers need to know about the instance.

        Args:
            members (dict): Instance member names to their fixed offsets.
            poll_offset (int): Offset of the loop poll page from the instance pointer.
            number_of_shapes (int): Number of shapes the image has.
            stack_limit_in_mirror (int): Offset of the stack limit word inside the stack mirror member.
        """
        self.poll_offset = poll_offset
        self.number_of_shapes = number_of_shapes
        self.number_tag_offset = members['numberTag']
        self.not_cell_mask_offset = members['notCellMask']
        self.barrier_threshold_offset = members['barrierThreshold']
        self.not_undefined_or_null_offset = members['notUndefinedOrNullMask']
        self.stack_limit_offset = members['stackMirror'] + stack_limit_in_mirror


def flags_taken(mnemonic, condition, left, right, width):
    """
    Evaluate the condition of a jump that reads the flags of a `cmp` or a `test`.

    Args:
        mnemonic (str): `cmp` or `test`.
        condition (str): The condition code without the `j`, such as `ne`.
        left (int): The first operand's value.
        right (int): The second operand's value.
        width (int): Operand width in bits.

    Returns:
        bool: True when the jump is taken.
    """
    mask = (1 << width) - 1
    a = left & mask
    b = right & mask
    if mnemonic == 'test':
        result = a & b
        carry = 0
        overflow = 0
    else:
        result = (a - b) & mask
        carry = int(a < b)
        overflow = ((a ^ b) & (a ^ result)) >> (width - 1) & 1
    zero = int(result == 0)
    sign = (result >> (width - 1)) & 1
    table = {
        'e': zero,
        'z': zero,
        'ne': 1 - zero,
        'nz': 1 - zero,
        'b': carry,
        'c': carry,
        'ae': 1 - carry,
        'nc': 1 - carry,
        'be': carry | zero,
        'a': 1 - (carry | zero),
        's': sign,
        'ns': 1 - sign,
        'o': overflow,
        'no': 1 - overflow,
        'l': sign ^ overflow,
        'ge': 1 - (sign ^ overflow),
        'le': zero | (sign ^ overflow),
        'g': 1 - (zero | (sign ^ overflow)),
    }
    return bool(table[condition])


def direction_of(mnemonic, condition, width, samples, holds):
    """
    Decide whether the pass path of a property is the jump's target.

    Args:
        mnemonic (str): `cmp` or `test`.
        condition (str): The jump's condition code without the `j`.
        width (int): Operand width in bits.
        samples (list): (left, right) value pairs on which the property is judged.
        holds (callable): Takes (left, right) and returns whether the property holds.

    Returns:
        str|None: `taken` when the jump is taken for every holding sample, `fall` when it is not taken for any of them, or None when the samples do not settle it.
    """
    outcomes = {}
    for left, right in samples:
        key = bool(holds(left, right))
        outcomes.setdefault(key, set()).add(flags_taken(mnemonic, condition, left, right, width))
    if set(outcomes) != {True, False} or any(len(values) != 1 for values in outcomes.values()):
        return None
    return 'taken' if outcomes[True].pop() else 'fall'


def targets_of(direction, jump):
    """
    Give the pass and fail addresses of a jump whose direction is known.

    Args:
        direction (str): `taken` when the pass path is the jump's target, `fall` when it is the fall-through.
        jump (Instruction): The conditional jump.

    Returns:
        tuple: (pass target, fail target) as code offsets.
    """
    fallthrough = jump.address + jump.size
    if direction == 'taken':
        return jump.target, fallthrough
    return fallthrough, jump.target


def intervals_of(values):
    """
    Spell a set of byte values as sorted closed intervals.

    Args:
        values (set): Integers.

    Returns:
        list: (low, high) pairs in ascending order, covering the set exactly.
    """
    spans = []
    for value in sorted(values):
        if spans and spans[-1][1] == value - 1:
            spans[-1][1] = value
        else:
            spans.append([value, value])
    return [tuple(span) for span in spans]


def judged(kind, register, mnemonic, condition, jump, width, samples, holds, details=None):
    """
    Build a guard whose pass and fail paths come from the direction of its jump.

    Args:
        kind (str): The guard kind.
        register (str|None): Canonical name of the tested register.
        mnemonic (str): `cmp` or `test`.
        condition (str): The jump's condition code without the `j`.
        jump (Instruction): The conditional jump.
        width (int): Operand width in bits.
        samples (list): (left, right) values that judge the property.
        holds (callable): Whether the property holds for (left, right).
        details (dict|None): Extra details of the guard.

    Returns:
        Guard|None: The guard, or None when the jump does not settle the direction.
    """
    direction = direction_of(mnemonic, condition, width, samples, holds)
    if direction is None:
        return None
    pass_target, fail_target = targets_of(direction, jump)
    return Guard(kind, register, fail_target, pass_target, dict(details or {}))


def recognize_poll(context, instruction):
    """
    Recognize a poll: an access to the loop poll page, which needs no branch of its own.

    Args:
        context (GuardContext): The instance offsets of the image.
        instruction (Instruction): The instruction to judge.

    Returns:
        Guard|None: A poll guard without targets, or None when the instruction does not touch the poll page.
    """
    for operand in instruction.operands:
        if isinstance(operand, Memory) and operand.base == 'r13' and operand.index is None and operand.displacement == context.poll_offset:
            return Guard('poll', None, None, None, {'page': context.poll_offset})
    return None


def classify_guard(context, instructions, index):
    """
    Recognize the guard that an instruction starts or ends.

    Args:
        context (GuardContext): The instance offsets and shape count of the image.
        instructions (list): Decoded instructions of one function, in address order.
        index (int): Index of a `cmp`, a `test`, a conditional jump or a poll.

    Returns:
        Guard|None: The guard, or None when the instructions do not form a known one.
    """
    instruction = instructions[index]
    poll = recognize_poll(context, instruction)
    if poll is not None:
        return poll
    if instruction.is_conditional_jump:
        if index == 0:
            return None
        test_index, jump = index - 1, instruction
    else:
        if index + 1 >= len(instructions) or not instructions[index + 1].is_conditional_jump:
            return None
        test_index, jump = index, instructions[index + 1]
    test = instructions[test_index]
    if test.base_mnemonic not in TEST_MNEMONICS or len(test.operands) != 2 or jump.target is None:
        return None
    return _recognize(context, instructions, test_index, test, jump)


def _recognize(context, instructions, test_index, test, jump):
    """
    Dispatch a `cmp` or `test` with its jump to the recognizer of its operands.

    Args:
        context (GuardContext): The instance offsets and shape count of the image.
        instructions (list): Decoded instructions of one function, in address order.
        test_index (int): Index of the `cmp` or `test`.
        test (Instruction): The `cmp` or `test` instruction.
        jump (Instruction): The conditional jump.

    Returns:
        Guard|None: The recognized guard, or None.
    """
    condition = jump.base_mnemonic[1:]
    left, right = test.operands
    if test.base_mnemonic == 'test':
        return _recognize_test(context, test, jump, condition, left, right)
    if isinstance(left, Memory) and left.base == 'r13' and left.index is None and isinstance(right, Register):
        if left.displacement == context.barrier_threshold_offset:
            return _recognize_barrier(instructions, test_index, test, jump, condition, right)
        return None
    if isinstance(left, Register) and isinstance(right, Memory) and right.base == 'r13' and right.index is None:
        return _recognize_register_against_instance(context, test, jump, condition, left, right)
    if isinstance(left, Memory) and left.index is None and left.base not in (None, 'r13', 'rip') and isinstance(right, Immediate):
        return _recognize_memory_immediate(context, test, jump, condition, left, right)
    if isinstance(left, Register) and isinstance(right, Immediate) and (right.value & MASK64) == VALUE_UNDEFINED:
        return _recognize_undefined(test, jump, condition, left)
    return None


def _recognize_test(context, test, jump, condition, left, right):
    """
    Recognize a guard that a `test` makes: a cell, a number, or an undefined-or-null value.

    Args:
        context (GuardContext): The instance offsets of the image.
        test (Instruction): The `test` instruction.
        jump (Instruction): The conditional jump.
        condition (str): The jump's condition code without the `j`.
        left (object): The first operand.
        right (object): The second operand.

    Returns:
        Guard|None: The recognized guard, or None.
    """
    if isinstance(left, Memory) and left.base == 'r13' and left.index is None and isinstance(right, Register):
        register = canonical_of(right)
        values = (CELL_SAMPLE, INT32_SAMPLE, DOUBLE_SAMPLE, OTHER_SAMPLE)
        if left.displacement == context.not_cell_mask_offset:
            samples = [(NOT_CELL_MASK, value) for value in values]
            return judged('is_cell', register, 'test', condition, jump, 64, samples, lambda a, b: (a & b) == 0)
        if left.displacement == context.number_tag_offset:
            samples = [(NUMBER_TAG, value) for value in values]
            return judged('is_number', register, 'test', condition, jump, 64, samples, lambda a, b: (a & b) != 0)
        if left.displacement == context.not_undefined_or_null_offset:
            samples = [(UNDEFINED_OR_NULL_MASK, value) for value in (VALUE_UNDEFINED, OTHER_SAMPLE, 0, CELL_SAMPLE, 6)]
            return judged('is_undefined_or_null', register, 'test', condition, jump, 64, samples, lambda a, b: (a & b) == 0)
        return None
    if isinstance(left, Register) and isinstance(right, Immediate) and (right.value & MASK64) == UNDEFINED_OR_NULL_MASK:
        samples = [(value, right.value) for value in (VALUE_UNDEFINED, OTHER_SAMPLE, 0, CELL_SAMPLE, 6)]
        return judged('is_undefined_or_null', canonical_of(left), 'test', condition, jump, 64, samples, lambda a, b: (a & b) == 0)
    return None


def _recognize_register_against_instance(context, test, jump, condition, left, right):
    """
    Recognize a register compared with an instance word: an int32 test or a stack limit.

    Args:
        context (GuardContext): The instance offsets of the image.
        test (Instruction): The `cmp` instruction.
        jump (Instruction): The conditional jump.
        condition (str): The jump's condition code without the `j`.
        left (Register): The compared register.
        right (Memory): The instance word.

    Returns:
        Guard|None: The recognized guard, or None.
    """
    register = canonical_of(left)
    if right.displacement == context.number_tag_offset:
        values = (INT32_SAMPLE, CELL_SAMPLE, DOUBLE_SAMPLE, OTHER_SAMPLE)
        samples = [(value, NUMBER_TAG) for value in values]
        return judged('is_int32', register, 'cmp', condition, jump, 64, samples, lambda a, b: a >= b)
    if right.displacement == context.stack_limit_offset and register == 'rsp':
        limit = STACK_SAMPLE
        samples = [(limit, limit), (limit - 8, limit), (limit + 0x1000, limit), (0, limit)]
        return judged('stack_limit', register, 'cmp', condition, jump, 64, samples, lambda a, b: a >= b)
    return None


def _recognize_barrier(instructions, test_index, test, jump, condition, state):
    """
    Recognize a barrier: a cell's state byte compared with the instance threshold.

    The pass path is the fast one, taken when the cell's state lies above the threshold. The cell is the one whose state byte was loaded into the compared register.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        test_index (int): Index of the `cmp` instruction.
        test (Instruction): The `cmp` instruction.
        jump (Instruction): The conditional jump.
        condition (str): The jump's condition code without the `j`.
        state (Register): The register holding the cell's state byte.

    Returns:
        Guard|None: The barrier guard with the cell's register, or None.
    """
    owner = _state_owner(instructions, test_index, canonical_of(state))
    if owner is None:
        return None
    samples = [(1, 2), (2, 1), (5, 5), (0, 255)]
    return judged('barrier', owner, 'cmp', condition, jump, 32, samples, lambda a, b: b > a)


def _state_owner(instructions, test_index, state):
    """
    Find the cell whose state byte a register was loaded from.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        test_index (int): Index the walk begins just before.
        state (str): Canonical name of the register holding the state byte.

    Returns:
        str|None: Canonical name of the cell's register, or None when no such load is in reach.
    """
    position = test_index - 1
    lowest = max(0, test_index - BARRIER_LOOKBACK)
    while position >= lowest:
        candidate = instructions[position]
        if candidate.base_mnemonic in ('movzx', 'mov') and len(candidate.operands) == 2 and canonical_of(candidate.operands[0]) == state:
            source = candidate.operands[1]
            if isinstance(source, Memory) and source.displacement == OFFSET_OF_CELL_STATE and source.base not in (None, 'r13', 'rip'):
                return canonical_register(source.base)
            return None
        position -= 1
    return None


def _recognize_undefined(test, jump, condition, register):
    """
    Recognize a register compared with undefined, which is `is_undefined`, or with the small-value bound, which is the truthy split.

    The small-value bound covers null, false, true, undefined and the empty marker, every value that is neither a number nor a cell, so the truthy branch of a value uses it.

    Args:
        test (Instruction): The `cmp` instruction.
        jump (Instruction): The conditional jump.
        condition (str): The jump's condition code without the `j`.
        register (Register): The compared register.

    Returns:
        Guard|None: The recognized guard, or None.
    """
    name = canonical_of(register)
    samples = [(value, VALUE_UNDEFINED) for value in (0, 2, 6, 7, VALUE_UNDEFINED, 11, CELL_SAMPLE, NUMBER_TAG)]
    if condition in ('e', 'ne'):
        return judged('is_undefined', name, 'cmp', condition, jump, 64, samples, lambda a, b: a == b)
    return judged('truthy', name, 'cmp', condition, jump, 64, samples, lambda a, b: a <= b, {'of': 'small_value'})


def _recognize_memory_immediate(context, test, jump, condition, memory, immediate):
    """
    Recognize a memory word compared with an immediate: a cell type byte, the top byte of a shape word, or a shape word.

    Args:
        context (GuardContext): The instance offsets and shape count of the image.
        test (Instruction): The `cmp` instruction.
        jump (Instruction): The conditional jump.
        condition (str): The jump's condition code without the `j`.
        memory (Memory): The compared memory operand.
        immediate (Immediate): The compared immediate.

    Returns:
        Guard|None: The recognized guard, or None.
    """
    register = canonical_register(memory.base)
    if memory.size == 1 and memory.displacement == OFFSET_OF_TYPE_BYTE:
        return _type_range(test, jump, condition, register, memory.displacement, immediate.value, 'cell_type')
    if memory.size == 1 and memory.displacement == OFFSET_OF_SHAPE_HIGH_BYTE:
        return _type_range(test, jump, condition, register, memory.displacement, immediate.value, 'shape_high_byte')
    if memory.size == 4 and memory.displacement == OFFSET_OF_SHAPE_WORD:
        shape = shape_of_word(immediate.value)
        if not 1 <= shape <= context.number_of_shapes:
            return None
        word = immediate.value & MASK32
        samples = [(word, word), (word, (word + 1) & MASK32), ((word + 1) & MASK32, word), (0, word)]
        return judged('shape_is', register, 'cmp', condition, jump, 32, samples, lambda a, b: a == b, {'shape': shape, 'word': word})
    return None


def _type_range(test, jump, condition, register, displacement, immediate, word):
    """
    Describe a byte compared with an immediate as the byte values that take the jump.

    The pass path of a range is the fall-through and its fail path the jump's target. A range that is exactly the slim closure bytes or the compiled object bytes of the shape word is named as such.

    Args:
        test (Instruction): The `cmp` instruction.
        jump (Instruction): The conditional jump.
        condition (str): The jump's condition code without the `j`.
        register (str): Canonical name of the cell's register.
        displacement (int): The byte's offset in the cell.
        immediate (int): The compared immediate.
        word (str): `cell_type` for the type byte, or `shape_high_byte` for the top byte of the shape word.

    Returns:
        Guard: The guard, with the taken and fall-through byte ranges in its details.
    """
    taken, fallthrough = _byte_split(test.base_mnemonic, condition, immediate & 0xFF)
    meaning = None
    for named, bytes_of in (('slim_closure_word', SLIM_CLOSURE_BYTES), ('compiled_object_shape', COMPILED_OBJECT_BYTES)):
        if taken == bytes_of or fallthrough == bytes_of:
            meaning = named
    fall_ranges = intervals_of(fallthrough)
    low, high = fall_ranges[0] if len(fall_ranges) == 1 else (None, None)
    details = {
        'word': word,
        'byte_offset': displacement,
        'taken': intervals_of(taken),
        'fallthrough': fall_ranges,
        'low': low,
        'high': high,
        'meaning': meaning,
    }
    return Guard('type_range', register, jump.target, jump.address + jump.size, details)


def _byte_split(mnemonic, condition, immediate):
    """
    Split the byte values into those a compare-and-jump takes and those it does not.

    Args:
        mnemonic (str): `cmp` or `test`.
        condition (str): The jump's condition code without the `j`.
        immediate (int): The compared immediate, a byte.

    Returns:
        tuple: (frozenset of values that take the jump, frozenset of values that fall through), computed once per key.
    """
    key = (mnemonic, condition, immediate)
    split = BYTE_SPLITS.get(key)
    if split is None:
        taken = frozenset(value for value in range(256) if flags_taken(mnemonic, condition, value, immediate, 8))
        split = BYTE_SPLITS[key] = (taken, frozenset(range(256)) - taken)
    return split
