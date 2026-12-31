"""
Conditions of AArch64 branches, built from the flags their compare set.

Flags are recorded as (setter, left, right): `cmp` for `cmp` and `subs`, whose
left and right are compared, `cmn` compares left with the negated right and is
recorded as a `cmp`; `tst` for `tst` and `ands`; `value` for a result compared
with zero; `fcmp` for a floating point compare; `test-condition` for a stub
that leaves a JavaScript truth value in the flags. A condition code then picks
the JavaScript operator; signed and unsigned forms map to the same operator.
`cbz`, `cbnz`, `tbz` and `tbnz` test a register without the flags.
"""

from ..ir import Binary, Call, Literal, Name, Unary

COMPARE_OPERATOR = {
    'eq': '===', 'ne': '!==',
    'hs': '>=', 'cs': '>=', 'lo': '<', 'cc': '<',
    'hi': '>', 'ls': '<=',
    'ge': '>=', 'lt': '<', 'gt': '>', 'le': '<=',
}
FLOAT_OPERATOR = {
    'eq': '===', 'ne': '!==',
    'mi': '<', 'lo': '<', 'cc': '<', 'lt': '<',
    'ls': '<=', 'le': '<=',
    'gt': '>', 'hi': '>',
    'ge': '>=', 'hs': '>=', 'cs': '>=', 'pl': '>=',
}
INVERSE_CODES = {
    'eq': 'ne', 'ne': 'eq', 'hs': 'lo', 'lo': 'hs', 'cs': 'cc', 'cc': 'cs',
    'mi': 'pl', 'pl': 'mi', 'vs': 'vc', 'vc': 'vs', 'hi': 'ls', 'ls': 'hi',
    'ge': 'lt', 'lt': 'ge', 'gt': 'le', 'le': 'gt',
}
SIGN_BITS = (31, 63)


def is_zero(value):
    """
    Whether a value is the literal zero.

    Args:
        value (Node): A value.

    Returns:
        bool: True for 0.
    """
    return isinstance(value, Literal) and value.value == 0 and not isinstance(value.value, bool)


def code_of(mnemonic):
    """
    The condition code of a conditional branch mnemonic.

    Args:
        mnemonic (str): Such as `b.ne`.

    Returns:
        str: The code, such as `ne`, or None for other mnemonics.
    """
    if mnemonic.startswith('b.'):
        return mnemonic[2:]
    return None


def invert_code(code):
    """
    The condition code that holds exactly when another does not.

    Args:
        code (str): A condition code.

    Returns:
        str: The inverse code, or None for `al` and `nv`.
    """
    return INVERSE_CODES.get(code)


def condition_of(flags, code):
    """
    The condition under which a branch with a condition code is taken.

    Args:
        flags (tuple): (setter, left, right) as nodes, or None when unknown.
        code (str): The condition code, such as `ne` or `ls`.

    Returns:
        Node: The condition, or None when the flags or the code say nothing JavaScript can show.
    """
    if flags is None or code is None:
        return None
    setter, left, right = flags
    if setter == 'tst':
        if left is right or repr(left) == repr(right):
            subject = left
        elif is_zero(right):
            subject = Literal(0)
        else:
            subject = Binary('&', left, right)
        return truth_of(subject, code)
    if setter == 'cmp':
        operator = COMPARE_OPERATOR.get(code)
        if operator is not None:
            return Binary(operator, left, right)
        if code in ('mi', 'pl'):
            return Binary('<' if code == 'mi' else '>=', Binary('-', left, right), Literal(0))
        return None
    if setter == 'fcmp':
        operator = FLOAT_OPERATOR.get(code)
        return Binary(operator, left, right) if operator is not None else None
    if setter == 'value':
        return truth_of(left, code)
    if setter == 'test-condition':
        if code == 'eq':
            return Unary('!', left)
        if code == 'ne':
            return left
    return None


def negation(value):
    """
    The logical negation of a value, without stacking negations of booleans.

    Args:
        value (Node): The value.

    Returns:
        Node: `!value`, or the operand of `value` when that is already a negated boolean.
    """
    if isinstance(value, Unary) and value.operator == '!':
        inner = value.operand
        if isinstance(inner, Unary) and inner.operator == '!':
            return inner
        if isinstance(inner, Call) and isinstance(inner.callee, Name) and inner.callee.name == 'Boolean':
            return inner
    return Unary('!', value)


def truth_of(subject, code):
    """
    The condition a code reads from a value compared with zero.

    Args:
        subject (Node): The value.
        code (str): The condition code.

    Returns:
        Node: The condition, or None for codes that need the carry or overflow.
    """
    if code == 'eq':
        return negation(subject)
    if code == 'ne':
        return subject
    if code == 'mi':
        return Binary('<', subject, Literal(0))
    if code == 'pl':
        return Binary('>=', subject, Literal(0))
    return None


def compare_branch_condition(mnemonic, value, bit=None):
    """
    The condition under which `cbz`, `cbnz`, `tbz` or `tbnz` is taken.

    Args:
        mnemonic (str): The mnemonic.
        value (Node): The tested register's value.
        bit (int): Bit number tested by `tbz` and `tbnz`.

    Returns:
        Node: The condition, or None for other mnemonics.
    """
    if mnemonic == 'cbz':
        return negation(value)
    if mnemonic == 'cbnz':
        return value
    if mnemonic in ('tbz', 'tbnz') and bit is not None:
        if bit in SIGN_BITS:
            test = Binary('<', value, Literal(0))
            return test if mnemonic == 'tbnz' else Binary('>=', value, Literal(0))
        masked = Binary('&', value, Literal(1 << bit))
        return masked if mnemonic == 'tbnz' else Unary('!', masked)
    return None
