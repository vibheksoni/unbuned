"""
The x87 floating point escapes D8 to DF, memory and register forms.

Each escape is a group selected by the reg field for memory operands, and by
the whole ModRM byte for register operands, where the stack slot is named by
the rm field.
"""

from .tables import build_map, group, op

TWO_OPERAND_STACK = frozenset(
    [
        'fcmovb',
        'fcmove',
        'fcmovbe',
        'fcmovu',
        'fcmovnb',
        'fcmovne',
        'fcmovnbe',
        'fcmovnu',
    ]
)
MEMORY_FORMS = {
    0xD8: (['fadd', 'fmul', 'fcom', 'fcomp', 'fsub', 'fsubr', 'fdiv', 'fdivr'], 'Md'),
    0xDA: (['fiadd', 'fimul', 'ficom', 'ficomp', 'fisub', 'fisubr', 'fidiv', 'fidivr'], 'Md'),
    0xDC: (['fadd', 'fmul', 'fcom', 'fcomp', 'fsub', 'fsubr', 'fdiv', 'fdivr'], 'Mq'),
    0xDE: (['fiadd', 'fimul', 'ficom', 'ficomp', 'fisub', 'fisubr', 'fidiv', 'fidivr'], 'Mw'),
}
MEMORY_GROUPS = {
    0xD9: [
        op('fld', 'Md'),
        None,
        op('fst', 'Md'),
        op('fstp', 'Md'),
        op('fldenv', 'M'),
        op('fldcw', 'Mw'),
        op('fnstenv', 'M'),
        op('fnstcw', 'Mw'),
    ],
    0xDB: [
        op('fild', 'Md'),
        op('fisttp', 'Md'),
        op('fist', 'Md'),
        op('fistp', 'Md'),
        None,
        op('fld', 'Mt'),
        None,
        op('fstp', 'Mt'),
    ],
    0xDD: [
        op('fld', 'Mq'),
        op('fisttp', 'Mq'),
        op('fst', 'Mq'),
        op('fstp', 'Mq'),
        op('frstor', 'Md'),
        None,
        op('fnsave', 'Md'),
        op('fnstsw', 'Mw'),
    ],
    0xDF: [
        op('fild', 'Mw'),
        op('fisttp', 'Mw'),
        op('fist', 'Mw'),
        op('fistp', 'Mw'),
        op('fbld', 'Mt'),
        op('fild', 'Mq'),
        op('fbstp', 'Mt'),
        op('fistp', 'Mq'),
    ],
}
STACK_FORMS = {
    0xD8: [(0xC0, ['fadd', 'fmul', 'fcom', 'fcomp', 'fsub', 'fsubr', 'fdiv', 'fdivr'])],
    0xD9: [(0xC0, ['fld']), (0xC8, ['fxch'])],
    0xDA: [
        (0xC0, ['fcmovb', 'fcmove', 'fcmovbe', 'fcmovu']),
    ],
    0xDB: [
        (0xC0, ['fcmovnb', 'fcmovne', 'fcmovnbe', 'fcmovnu']),
        (0xE8, ['fucomi']),
        (0xF0, ['fcomi']),
    ],
    0xDC: [
        (0xC0, ['fadd']),
        (0xC8, ['fmul']),
        (0xE0, ['fsubr']),
        (0xE8, ['fsub']),
        (0xF0, ['fdivr']),
        (0xF8, ['fdiv']),
    ],
    0xDD: [(0xC0, ['ffree']), (0xD0, ['fst']), (0xD8, ['fstp']), (0xE0, ['fucom']), (0xE8, ['fucomp'])],
    0xDE: [
        (0xC0, ['faddp']),
        (0xC8, ['fmulp']),
        (0xE0, ['fsubrp']),
        (0xE8, ['fsubp']),
        (0xF0, ['fdivrp']),
        (0xF8, ['fdivp']),
    ],
    0xDF: [(0xC0, ['ffreep']), (0xE8, ['fucompi']), (0xF0, ['fcompi'])],
}
SINGLE_BYTE_FORMS = {
    0xD9: {
        0xD0: 'fnop',
        0xE0: 'fchs',
        0xE1: 'fabs',
        0xE4: 'ftst',
        0xE5: 'fxam',
        0xE8: 'fld1',
        0xE9: 'fldl2t',
        0xEA: 'fldl2e',
        0xEB: 'fldpi',
        0xEC: 'fldlg2',
        0xED: 'fldln2',
        0xEE: 'fldz',
        0xF0: 'f2xm1',
        0xF1: 'fyl2x',
        0xF2: 'fptan',
        0xF3: 'fpatan',
        0xF4: 'fxtract',
        0xF5: 'fprem1',
        0xF6: 'fdecstp',
        0xF7: 'fincstp',
        0xF8: 'fprem',
        0xF9: 'fyl2xp1',
        0xFA: 'fsqrt',
        0xFB: 'fsincos',
        0xFC: 'frndint',
        0xFD: 'fscale',
        0xFE: 'fsin',
        0xFF: 'fcos',
    },
    0xDA: {0xE9: 'fucompp'},
    0xDB: {0xE2: 'fnclex', 0xE3: 'fninit'},
    0xDE: {0xD9: 'fcompp'},
    0xDF: {0xE0: 'fnstsw'},
}


def _stack_specs(opcode, name):
    """
    Name the operands of a register form of an x87 escape.

    Args:
        opcode (int): The escape byte, D8 to DF.
        name (str): Mnemonic of the form.

    Returns:
        str: `ST0,ST` for the conditional moves, `ST,ST0` for the DC arithmetic forms, else `ST`.
    """
    if name in TWO_OPERAND_STACK:
        return 'ST0,ST'
    if opcode == 0xDC:
        return 'ST,ST0'
    return 'ST'


def _register_entries(opcode):
    """
    List the register forms of one escape, keyed by the whole ModRM byte.

    Args:
        opcode (int): The escape byte, D8 to DF.

    Returns:
        dict: The entries keyed by ModRM byte, 0xC0 to 0xFF.
    """
    entries = {}
    for modrm, name in SINGLE_BYTE_FORMS.get(opcode, {}).items():
        entries[modrm] = op(name)
    for base, names in STACK_FORMS.get(opcode, []):
        for offset, name in enumerate(names):
            specs = _stack_specs(opcode, name)
            for index in range(8):
                entries[base + offset * 8 + index] = op(name, specs)
    return entries


def _escape(opcode):
    """
    Build the group of one x87 escape.

    Args:
        opcode (int): The escape byte, D8 to DF.

    Returns:
        Group: The group selected by the reg field, with register forms by ModRM byte.
    """
    if opcode in MEMORY_GROUPS:
        slots = MEMORY_GROUPS[opcode]
    else:
        names, specs = MEMORY_FORMS[opcode]
        slots = [op(name, specs) for name in names]
    entries = _register_entries(opcode)
    return group(slots, entries)


MAP_X87 = build_map({opcode: _escape(opcode) for opcode in range(0xD8, 0xE0)}, 256)
