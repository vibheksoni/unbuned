"""
Values of the symbolic walk: constants, addresses, folded arithmetic and the outcome of branches.

The walk in `leaf_stubs_walk` keeps registers as the tuples documented there.
This module builds those tuples, folds arithmetic on constants, combines
stack and instance offsets, and decides a condition code against the flags of
a path when both operands are known. A decision it cannot make is None, and the
walk then takes both sides of the branch.
"""

MASK64 = (1 << 64) - 1
INSTANCE_REGISTER = 'r13'
CAGE_REGISTER = 'r14'
STACK_REGISTER = 'rsp'

MASK32 = (1 << 32) - 1

def mask_of(size):
    """
    Bit mask of an operand size.

    Args:
        size (int): Operand size in bytes.

    Returns:
        int: The mask with `size * 8` low bits set.
    """
    return (1 << (8 * size)) - 1

def signed_of(value, size):
    """
    Read an unsigned value of a size as a signed integer.

    Args:
        value (int): The unsigned value.
        size (int): Size in bytes.

    Returns:
        int: The signed value.
    """
    sign = 1 << (8 * size - 1)
    return value - (sign << 1) if value & sign else value

def immediate_value(value):
    """
    Build an immediate value from an integer, masked to 64 bits.

    Args:
        value (int): Any integer.

    Returns:
        tuple: ('imm', value) with the value masked to 64 bits.
    """
    return ('imm', value & MASK64)

def is_imm(value):
    """
    Whether a value is a known constant.

    Args:
        value (tuple): A value of the walk.

    Returns:
        bool: True for ('imm', ...) values.
    """
    return value[0] == 'imm'

def make_address(base, index, scale, displacement):
    """
    Combine the parts of a memory address into one value.

    Args:
        base (tuple|None): Value of the base register, None when there is none.
        index (tuple|None): Value of the index register, None when there is none.
        scale (int): Multiplier of the index.
        displacement (int): Signed displacement.

    Returns:
        tuple: The address value, with instance and stack pointers folded into their forms.
    """
    if base is None and index is None:
        return immediate_value(displacement)
    if index is None and base is not None and base[0] in ('inst', 'stack') and is_imm_offset(base):
        return (base[0], base[1] + displacement)
    if index is None and base is not None and base[0] == 'addr' and base[2] is None and base[3] == 1:
        return ('addr', base[1], None, 1, base[4] + displacement)
    if base is None and index is not None and is_imm(index):
        return immediate_value(index[1] * scale + displacement)
    if base is not None and base[0] == 'inst' and index is not None:
        return ('instx', base[1] + displacement, index, scale)
    return ('addr', base, index, scale, displacement)

def is_imm_offset(value):
    """
    Whether a pointer value carries a plain offset.

    Args:
        value (tuple): An ('inst', ...) or ('stack', ...) value.

    Returns:
        bool: True when the value has an integer offset.
    """
    return isinstance(value[1], int)

def combine(name, left, right, width):
    """
    Compute one arithmetic or logic operation, folding constants and stack or instance offsets.

    Args:
        name (str): Operation name: add, sub, and, or, xor, shl, shr, sar or imul.
        left (tuple): Left operand.
        right (tuple): Right operand.
        width (int): Operation size in bytes.

    Returns:
        tuple: The result value.
    """
    if is_imm(left) and is_imm(right):
        return immediate_value(fold(name, left[1], right[1], width))
    if name == 'add' and width == 8 and (left == ('runtime',) or right == ('runtime',)):
        other = right if left == ('runtime',) else left
        if is_imm(other):
            return ('addr', ('runtime',), None, 1, signed_of(other[1], 8))
    if name in ('add', 'sub') and left[0] in ('inst', 'stack') and isinstance(left[1], int) and is_imm(right) and width == 8:
        offset = right[1] if name == 'add' else -signed_of(right[1], 8)
        return (left[0], left[1] + offset)
    if name == 'add' and right[0] in ('inst', 'stack') and isinstance(right[1], int) and is_imm(left) and width == 8:
        return (right[0], right[1] + signed_of(left[1], 8))
    return ('op', name, left, right, width)

def fold(name, left, right, width):
    """
    Compute an arithmetic operation on two constants.

    Args:
        name (str): Operation name.
        left (int): Left constant.
        right (int): Right constant.
        width (int): Operation size in bytes.

    Returns:
        int: The result masked to the operation size.
    """
    mask = mask_of(width)
    if name == 'add':
        return (left + right) & mask
    if name == 'sub':
        return (left - right) & mask
    if name == 'and':
        return left & right & mask
    if name == 'or':
        return (left | right) & mask
    if name == 'xor':
        return (left ^ right) & mask
    if name == 'imul':
        return (left * right) & mask
    if name == 'shl':
        return (left << (right & 63)) & mask
    if name == 'shr':
        return (left & mask) >> (right & 63)
    return (signed_of(left & mask, width) >> (right & 63)) & mask

def flags_operands(flags):
    """
    Give the operands of a flags value, for a guard.

    Args:
        flags (tuple|None): The flags value of a path.

    Returns:
        tuple: (left, right, size) of the flags, unknown placeholders when there are none.
    """
    if flags is None:
        return (('unknown', 'flags', 0), ('unknown', 'flags', 0), 0)
    if flags[0] == 'cmp' or flags[0] == 'test':
        return (flags[1], flags[2], flags[3])
    return (flags[1], ('imm', 0), flags[2])

def evaluate(condition, flags):
    """
    Decide a condition code against the flags of a path, when the operands are known.

    Args:
        condition (str): Condition code without the j, such as `e`, `a` or `ns`.
        flags (tuple|None): The flags value of the path.

    Returns:
        bool|None: The outcome, or None when the operands are symbolic.
    """
    if flags is None:
        return None
    kind = flags[0]
    if kind == 'cmp':
        return evaluate_compare(condition, flags[1], flags[2], flags[3])
    if kind == 'test':
        return evaluate_test(condition, flags[1], flags[2], flags[3])
    return None

def evaluate_compare(condition, left, right, size):
    """
    Decide a condition after a compare.

    Args:
        condition (str): Condition code.
        left (tuple): Left operand.
        right (tuple): Right operand.
        size (int): Operand size in bytes.

    Returns:
        bool|None: The outcome, or None when the operands are symbolic.
    """
    if left == right:
        return {'e': True, 'z': True, 'ne': False, 'nz': False, 'ae': True, 'nc': True, 'be': True, 'na': True,
                'a': False, 'b': False, 'c': False, 'ge': True, 'le': True, 'l': False, 'g': False}.get(condition)
    if not (is_imm(left) and is_imm(right)):
        return None
    a, b = left[1], right[1]
    sa, sb = signed_of(a, size), signed_of(b, size)
    results = {
        'e': a == b, 'z': a == b, 'ne': a != b, 'nz': a != b,
        'b': a < b, 'c': a < b, 'ae': a >= b, 'nc': a >= b,
        'be': a <= b, 'a': a > b, 'l': sa < sb, 'ge': sa >= sb,
        'le': sa <= sb, 'g': sa > sb,
    }
    return results.get(condition)

def evaluate_test(condition, left, right, size):
    """
    Decide a condition after a test, whose carry and overflow flags are clear.

    Args:
        condition (str): Condition code.
        left (tuple): Left operand.
        right (tuple): Right operand.
        size (int): Operand size in bytes.

    Returns:
        bool|None: The outcome, or None when the operands are symbolic.
    """
    if is_imm(left) and is_imm(right):
        value = left[1] & right[1] & mask_of(size)
        sign = value >> (8 * size - 1) & 1
        results = {
            'e': value == 0, 'z': value == 0, 'ne': value != 0, 'nz': value != 0,
            's': sign == 1, 'ns': sign == 0, 'b': False, 'c': False, 'ae': True, 'nc': True,
            'be': value == 0, 'a': value != 0, 'l': sign == 1, 'ge': sign == 0,
            'le': value == 0 or sign == 1, 'g': value != 0 and sign == 0, 'o': False, 'no': True,
        }
        return results.get(condition)
    results = {'b': False, 'c': False, 'ae': True, 'nc': True, 'o': False, 'no': True}
    return results.get(condition)
