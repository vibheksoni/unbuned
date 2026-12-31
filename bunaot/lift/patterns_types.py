"""
Result records of the instruction patterns, and the register names they use.

Every recognizer answers with one of these namedtuples, so a lifter can unpack
the fields it needs. `canonical_register` folds the sub-register names that the
decoder prints (`eax`, `al`, `r8d`) onto the 64-bit register that holds them,
which is the name the patterns report for a tested register.
"""

import collections

InstanceSlot = collections.namedtuple('InstanceSlot', ['kind', 'index', 'name', 'details'])
Guard = collections.namedtuple('Guard', ['kind', 'register', 'fail_target', 'pass_target', 'details'])
JsConstant = collections.namedtuple('JsConstant', ['kind', 'value'])
FieldAccess = collections.namedtuple(
    'FieldAccess',
    ['register', 'shape', 'offset', 'name', 'is_store', 'value_register'],
)

REGISTER_FAMILIES = (
    ('rax', ('eax', 'ax', 'al', 'ah')),
    ('rbx', ('ebx', 'bx', 'bl', 'bh')),
    ('rcx', ('ecx', 'cx', 'cl', 'ch')),
    ('rdx', ('edx', 'dx', 'dl', 'dh')),
    ('rsi', ('esi', 'si', 'sil')),
    ('rdi', ('edi', 'di', 'dil')),
    ('rbp', ('ebp', 'bp', 'bpl')),
    ('rsp', ('esp', 'sp', 'spl')),
)
NUMBERED_SUFFIXES = ('d', 'w', 'b')


def canonical_register(name):
    """
    Fold a register name onto its 64-bit register.

    Args:
        name (str|None): A register name as the decoder prints it, or None.

    Returns:
        str|None: The 64-bit name, such as `rax` for `eax` or `r8` for `r8d`, or None when no name is given.
    """
    if name is None:
        return None
    for wide, narrow in REGISTER_FAMILIES:
        if name == wide or name in narrow:
            return wide
    if name.startswith('r') and name[-1:] in NUMBERED_SUFFIXES and name[1:-1].isdigit():
        return name[:-1]
    return name
