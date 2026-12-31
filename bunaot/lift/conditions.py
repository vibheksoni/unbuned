"""
Conditions of conditional jumps, built from the flags their compare set.

The flags are recorded as the instruction that set them and its two operand
values. A jump's condition code then picks the comparison operator; signed and
unsigned forms map to the same JavaScript operator.
"""

from .ir import Binary, Literal, Unary

INVERSE = {
    '===': '!==', '!==': '===', '==': '!=', '!=': '==',
    '<': '>=', '>=': '<', '>': '<=', '<=': '>',
}

COMPARE_OPERATOR = {
    'e': '===', 'z': '===', 'ne': '!==', 'nz': '!==',
    'l': '<', 'b': '<', 'nae': '<', 'c': '<',
    'le': '<=', 'be': '<=', 'na': '<=',
    'g': '>', 'a': '>', 'nbe': '>',
    'ge': '>=', 'ae': '>=', 'nb': '>=', 'nc': '>=',
}


def invert(test):
    """
    Invert a comparison by flipping its operator.

    Args:
        test (Node): A condition.

    Returns:
        Node: The inverted comparison, or None when the condition is not a comparison.
    """
    if isinstance(test, Binary) and test.operator in INVERSE:
        return Binary(INVERSE[test.operator], test.left, test.right)
    return None


def is_zero(value):
    """
    Whether a value is the literal zero.

    Args:
        value (Node): A value.

    Returns:
        bool: True for 0.
    """
    return isinstance(value, Literal) and value.value == 0 and not isinstance(value.value, bool)


def condition_of(flags, mnemonic):
    """
    The condition under which a conditional jump is taken.

    Args:
        flags (tuple): (setter mnemonic, left value, right value) as nodes, or None when unknown.
        mnemonic (str): The jump mnemonic, such as `jne` or `jle`.

    Returns:
        Node: The condition, or None when the flags are unknown.
    """
    if flags is None:
        return None
    setter, left, right = flags
    code = mnemonic[1:]
    if setter == 'test':
        if left is right or (repr(left) == repr(right)):
            subject = left
        elif is_zero(right):
            subject = Literal(0)
        else:
            subject = Binary('&', left, right)
        if code in ('e', 'z'):
            return Unary('!', subject)
        if code in ('ne', 'nz'):
            return subject
        if code == 's':
            return Binary('<', subject, Literal(0))
        if code == 'ns':
            return Binary('>=', subject, Literal(0))
        return None
    if setter == 'cmp':
        operator = COMPARE_OPERATOR.get(code)
        if operator is not None:
            return Binary(operator, left, right)
        if code == 's':
            return Binary('<', Binary('-', left, right), Literal(0))
        if code == 'ns':
            return Binary('>=', Binary('-', left, right), Literal(0))
        return None
    if setter == 'value':
        if code in ('e', 'z'):
            return Unary('!', left)
        if code in ('ne', 'nz'):
            return left
        if code == 's':
            return Binary('<', left, Literal(0))
        if code == 'ns':
            return Binary('>=', left, Literal(0))
    if setter == 'test-condition':
        if code in ('e', 'z'):
            return Unary('!', left)
        if code in ('ne', 'nz'):
            return left
    if setter == 'zero-condition':
        if code in ('e', 'z'):
            return left
        if code in ('ne', 'nz'):
            return Unary('!', left)
    return None
