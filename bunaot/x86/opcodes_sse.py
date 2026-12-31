"""
The MMX, SSE, SSE2, SSE3, SSSE3 and SSE4 entries of the opcode maps.

`MAP_0F_SSE` holds the two-byte entries, the MMX forms included, for the
decoder to merge with the general purpose ones. `MAP_0F38` and `MAP_0F3A`
hold the three-byte maps. Mandatory prefixes select between the variants of
an entry: none for MMX or packed single precision, 66 for XMM packed double
precision and integer forms, F3 and F2 for the scalar forms.
"""

from .tables import FLAG_PREDICATE, group, op, prefixed

PREDICATES = ('eq', 'lt', 'le', 'unord', 'neq', 'nlt', 'nle', 'ord')

MMX_INTEGER_NAMES = {
    0x60: 'punpcklbw',
    0x61: 'punpcklwd',
    0x62: 'punpckldq',
    0x63: 'packsswb',
    0x64: 'pcmpgtb',
    0x65: 'pcmpgtw',
    0x66: 'pcmpgtd',
    0x67: 'packuswb',
    0x68: 'punpckhbw',
    0x69: 'punpckhwd',
    0x6A: 'punpckhdq',
    0x6B: 'packssdw',
    0x74: 'pcmpeqb',
    0x75: 'pcmpeqw',
    0x76: 'pcmpeqd',
    0xD1: 'psrlw',
    0xD2: 'psrld',
    0xD3: 'psrlq',
    0xD4: 'paddq',
    0xD5: 'pmullw',
    0xD8: 'psubusb',
    0xD9: 'psubusw',
    0xDA: 'pminub',
    0xDB: 'pand',
    0xDC: 'paddusb',
    0xDD: 'paddusw',
    0xDE: 'pmaxub',
    0xDF: 'pandn',
    0xE0: 'pavgb',
    0xE1: 'psraw',
    0xE2: 'psrad',
    0xE3: 'pavgw',
    0xE4: 'pmulhuw',
    0xE5: 'pmulhw',
    0xE8: 'psubsb',
    0xE9: 'psubsw',
    0xEA: 'pminsw',
    0xEB: 'por',
    0xEC: 'paddsb',
    0xED: 'paddsw',
    0xEE: 'pmaxsw',
    0xEF: 'pxor',
    0xF1: 'psllw',
    0xF2: 'pslld',
    0xF3: 'psllq',
    0xF4: 'pmuludq',
    0xF5: 'pmaddwd',
    0xF6: 'psadbw',
    0xF8: 'psubb',
    0xF9: 'psubw',
    0xFA: 'psubd',
    0xFB: 'psubq',
    0xFC: 'paddb',
    0xFD: 'paddw',
    0xFE: 'paddd',
}

PACKED_ARITHMETIC = {0x51: 'sqrt', 0x58: 'add', 0x59: 'mul', 0x5C: 'sub', 0x5D: 'min', 0x5E: 'div', 0x5F: 'max'}
LOGICAL = {0x54: 'and', 0x55: 'andn', 0x56: 'or', 0x57: 'xor'}
PACKED_DOUBLE_NAMES = {
    0x6C: 'punpcklqdq',
    0x6D: 'punpckhqdq',
}
SHIFT_IMMEDIATE_NAMES = {
    0x71: {2: 'psrlw', 4: 'psraw', 6: 'psllw'},
    0x72: {2: 'psrld', 4: 'psrad', 6: 'pslld'},
}
SHUFFLE_NAMES = {
    0x00: 'pshufb',
    0x01: 'phaddw',
    0x02: 'phaddd',
    0x03: 'phaddsw',
    0x04: 'pmaddubsw',
    0x05: 'phsubw',
    0x06: 'phsubd',
    0x07: 'phsubsw',
    0x08: 'psignb',
    0x09: 'psignw',
    0x0A: 'psignd',
    0x0B: 'pmulhrsw',
    0x1C: 'pabsb',
    0x1D: 'pabsw',
    0x1E: 'pabsd',
}
PACKED_DOUBLE_38_NAMES = {
    0x28: 'pmuldq',
    0x29: 'pcmpeqq',
    0x2A: 'movntdqa',
    0x2B: 'packusdw',
    0x37: 'pcmpgtq',
    0x38: 'pminsb',
    0x39: 'pminsd',
    0x3A: 'pminuw',
    0x3B: 'pminud',
    0x3C: 'pmaxsb',
    0x3D: 'pmaxsd',
    0x3E: 'pmaxuw',
    0x3F: 'pmaxud',
    0x40: 'pmulld',
    0x41: 'phminposuw',
}
WIDENING = {
    0x20: ('pmovsxbw', 'Vx,Wq'),
    0x21: ('pmovsxbd', 'Vx,Wd'),
    0x22: ('pmovsxbq', 'Vx,Wd'),
    0x23: ('pmovsxwd', 'Vx,Wq'),
    0x24: ('pmovsxwq', 'Vx,Wd'),
    0x25: ('pmovsxdq', 'Vx,Wq'),
    0x30: ('pmovzxbw', 'Vx,Wq'),
    0x31: ('pmovzxbd', 'Vx,Wd'),
    0x32: ('pmovzxbq', 'Vx,Wd'),
    0x33: ('pmovzxwd', 'Vx,Wq'),
    0x34: ('pmovzxwq', 'Vx,Wd'),
    0x35: ('pmovzxdq', 'Vx,Wq'),
}
THREE_BYTE_3A_NAMES = {
    0x08: ('roundps', 'Vx,Wx,Ib'),
    0x09: ('roundpd', 'Vx,Wx,Ib'),
    0x0A: ('roundss', 'Vx,Wd,Ib'),
    0x0B: ('roundsd', 'Vx,Wq,Ib'),
    0x0C: ('blendps', 'Vx,Wx,Ib'),
    0x0D: ('blendpd', 'Vx,Wx,Ib'),
    0x0E: ('pblendw', 'Vx,Wx,Ib'),
    0x21: ('insertps', 'Vx,Wd,Ib'),
    0x40: ('dpps', 'Vx,Wx,Ib'),
    0x41: ('dppd', 'Vx,Wx,Ib'),
    0x42: ('mpsadbw', 'Vx,Wx,Ib'),
    0x44: ('pclmulqdq', 'Vx,Wx,Ib'),
    0x60: ('pcmpestrm', 'Vx,Wx,Ib'),
    0x61: ('pcmpestri', 'Vx,Wx,Ib'),
    0x62: ('pcmpistrm', 'Vx,Wx,Ib'),
    0x63: ('pcmpistri', 'Vx,Wx,Ib'),
}


def _mmx_or_xmm(name, specs='Pq,Qq', xmm_specs='Vx,Wx'):
    """
    Build an entry that has an MMX form under no prefix and an XMM form under 66.

    Args:
        name (str): Mnemonic shared by both forms.
        specs (str): Operand specs of the MMX form.
        xmm_specs (str): Operand specs of the XMM form.

    Returns:
        Prefixed: The entry with both variants.
    """
    return prefixed(none=op(name, specs), p66=op(name, xmm_specs))


def _p66(name, specs='Vx,Wx'):
    """
    Build an entry that only exists under the 66 prefix.

    Args:
        name (str): Mnemonic.
        specs (str): Operand specs in Intel order.

    Returns:
        Prefixed: The entry for the 66 prefix.
    """
    return prefixed(p66=op(name, specs))


def _arithmetic(stem):
    """
    Build the four precisions of one arithmetic operation.

    Args:
        stem (str): Operation stem, such as `add`.

    Returns:
        Prefixed: Packed single, packed double, scalar single and scalar double.
    """
    return prefixed(
        none=op(stem + 'ps', 'Vx,Wx'),
        p66=op(stem + 'pd', 'Vx,Wx'),
        f3=op(stem + 'ss', 'Vx,Wd'),
        f2=op(stem + 'sd', 'Vx,Wq'),
    )


def _logical(stem):
    """
    Build the packed single and packed double forms of one logical operation.

    Args:
        stem (str): Operation stem, such as `and`.

    Returns:
        Prefixed: Packed single under no prefix, packed double under 66.
    """
    return prefixed(none=op(stem + 'ps', 'Vx,Wx'), p66=op(stem + 'pd', 'Vx,Wx'))


def _shift_immediate(names, specs):
    """
    Build the group of immediate shifts that the reg field selects.

    Args:
        names (dict): Mnemonic keyed by the reg field value.
        specs (str): Operand specs of every shift.

    Returns:
        Group: The shifts, None on the other reg values.
    """
    return group([op(names[reg], specs) if reg in names else None for reg in range(8)])


def _two_byte_moves():
    """
    Collect the move, convert and compare entries of the two-byte map.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    return {
        0x10: prefixed(
            none=op('movups', 'Vx,Wx'),
            p66=op('movupd', 'Vx,Wx'),
            f3=op('movss', 'Vx,Wd'),
            f2=op('movsd', 'Vx,Wq'),
        ),
        0x11: prefixed(
            none=op('movups', 'Wx,Vx'),
            p66=op('movupd', 'Wx,Vx'),
            f3=op('movss', 'Wd,Vx'),
            f2=op('movsd', 'Wq,Vx'),
        ),
        0x12: prefixed(
            none=op('movlps', 'Vx,Wq'),
            p66=op('movlpd', 'Vx,Wq'),
            f3=op('movsldup', 'Vx,Wx'),
            f2=op('movddup', 'Vx,Wq'),
        ),
        0x13: prefixed(none=op('movlps', 'Mq,Vx'), p66=op('movlpd', 'Mq,Vx')),
        0x14: prefixed(none=op('unpcklps', 'Vx,Wx'), p66=op('unpcklpd', 'Vx,Wx')),
        0x15: prefixed(none=op('unpckhps', 'Vx,Wx'), p66=op('unpckhpd', 'Vx,Wx')),
        0x16: prefixed(
            none=op('movhps', 'Vx,Wq'),
            p66=op('movhpd', 'Vx,Wq'),
            f3=op('movshdup', 'Vx,Wx'),
        ),
        0x17: prefixed(none=op('movhps', 'Mq,Vx'), p66=op('movhpd', 'Mq,Vx')),
        0x28: prefixed(none=op('movaps', 'Vx,Wx'), p66=op('movapd', 'Vx,Wx')),
        0x29: prefixed(none=op('movaps', 'Wx,Vx'), p66=op('movapd', 'Wx,Vx')),
        0x2A: prefixed(
            none=op('cvtpi2ps', 'Vx,Qq'),
            p66=op('cvtpi2pd', 'Vx,Qq'),
            f3=op('cvtsi2ss', 'Vx,Ey'),
            f2=op('cvtsi2sd', 'Vx,Ey'),
        ),
        0x2B: prefixed(none=op('movntps', 'Mx,Vx'), p66=op('movntpd', 'Mx,Vx')),
        0x2C: prefixed(
            none=op('cvttps2pi', 'Pq,Wq'),
            p66=op('cvttpd2pi', 'Pq,Wx'),
            f3=op('cvttss2si', 'Gy,Wd'),
            f2=op('cvttsd2si', 'Gy,Wq'),
        ),
        0x2D: prefixed(
            none=op('cvtps2pi', 'Pq,Wq'),
            p66=op('cvtpd2pi', 'Pq,Wx'),
            f3=op('cvtss2si', 'Gy,Wd'),
            f2=op('cvtsd2si', 'Gy,Wq'),
        ),
        0x2E: prefixed(none=op('ucomiss', 'Vx,Wd'), p66=op('ucomisd', 'Vx,Wq')),
        0x2F: prefixed(none=op('comiss', 'Vx,Wd'), p66=op('comisd', 'Vx,Wx')),
        0x50: prefixed(none=op('movmskps', 'Gd,Ux'), p66=op('movmskpd', 'Gd,Ux')),
        0x52: prefixed(none=op('rsqrtps', 'Vx,Wx'), f3=op('rsqrtss', 'Vx,Wd')),
        0x53: prefixed(none=op('rcpps', 'Vx,Wx'), f3=op('rcpss', 'Vx,Wd')),
        0x5A: prefixed(
            none=op('cvtps2pd', 'Vx,Wq'),
            p66=op('cvtpd2ps', 'Vx,Wx'),
            f3=op('cvtss2sd', 'Vx,Wd'),
            f2=op('cvtsd2ss', 'Vx,Wq'),
        ),
        0x5B: prefixed(
            none=op('cvtdq2ps', 'Vx,Wx'),
            p66=op('cvtps2dq', 'Vx,Wx'),
            f3=op('cvttps2dq', 'Vx,Wx'),
        ),
        0x6E: prefixed(none=op(('movd', 'movq'), 'Pq,Ey'), p66=op(('movd', 'movq'), 'Vx,Ey')),
        0x6F: prefixed(none=op('movq', 'Pq,Qq'), p66=op('movdqa', 'Vx,Wx'), f3=op('movdqu', 'Vx,Wx')),
        0x70: prefixed(
            none=op('pshufw', 'Pq,Qq,Ib'),
            p66=op('pshufd', 'Vx,Wx,Ib'),
            f3=op('pshufhw', 'Vx,Wx,Ib'),
            f2=op('pshuflw', 'Vx,Wx,Ib'),
        ),
        0x7C: prefixed(p66=op('haddpd', 'Vx,Wx'), f2=op('haddps', 'Vx,Wx')),
        0x7D: prefixed(p66=op('hsubpd', 'Vx,Wx'), f2=op('hsubps', 'Vx,Wx')),
        0x7E: prefixed(
            none=op(('movd', 'movq'), 'Ey,Pq'),
            p66=op(('movd', 'movq'), 'Ey,Vx'),
            f3=op('movq', 'Vx,Wq'),
        ),
        0x7F: prefixed(none=op('movq', 'Qq,Pq'), p66=op('movdqa', 'Wx,Vx'), f3=op('movdqu', 'Wx,Vx')),
        0xC2: prefixed(
            none=op('cmpps', 'Vx,Wx,Ib', FLAG_PREDICATE),
            p66=op('cmppd', 'Vx,Wx,Ib', FLAG_PREDICATE),
            f3=op('cmpss', 'Vx,Wd,Ib', FLAG_PREDICATE),
            f2=op('cmpsd', 'Vx,Wq,Ib', FLAG_PREDICATE),
        ),
        0xC4: prefixed(none=op('pinsrw', 'Pq,Ed,Ib'), p66=op('pinsrw', 'Vx,Ed,Ib')),
        0xC5: prefixed(none=op('pextrw', 'Gd,Nq,Ib'), p66=op('pextrw', 'Gd,Ux,Ib')),
        0xC6: prefixed(none=op('shufps', 'Vx,Wx,Ib'), p66=op('shufpd', 'Vx,Wx,Ib')),
        0xD0: prefixed(p66=op('addsubpd', 'Vx,Wx'), f2=op('addsubps', 'Vx,Wx')),
        0xD6: prefixed(p66=op('movq', 'Wq,Vx'), f3=op('movq2dq', 'Vx,Nq'), f2=op('movdq2q', 'Pq,Ux')),
        0xD7: prefixed(none=op('pmovmskb', 'Gd,Nq'), p66=op('pmovmskb', 'Gd,Ux')),
        0xE6: prefixed(p66=op('cvttpd2dq', 'Vx,Wx'), f3=op('cvtdq2pd', 'Vx,Wq'), f2=op('cvtpd2dq', 'Vx,Wx')),
        0xE7: prefixed(none=op('movntq', 'Mq,Pq'), p66=op('movntdq', 'Mx,Vx')),
        0xF0: prefixed(f2=op('lddqu', 'Vx,Mx')),
        0xF7: prefixed(none=op('maskmovq', 'Pq,Nq'), p66=op('maskmovdqu', 'Vx,Ux')),
    }


def _two_byte_entries():
    """
    Collect the MMX and SSE entries of the two-byte map.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    entries = _two_byte_moves()
    for opcode, name in MMX_INTEGER_NAMES.items():
        entries[opcode] = _mmx_or_xmm(name)
    for opcode, stem in PACKED_ARITHMETIC.items():
        entries[opcode] = _arithmetic(stem)
    for opcode, stem in LOGICAL.items():
        entries[opcode] = _logical(stem)
    for opcode, name in PACKED_DOUBLE_NAMES.items():
        entries[opcode] = _p66(name)
    for opcode, names in SHIFT_IMMEDIATE_NAMES.items():
        entries[opcode] = prefixed(
            none=group([None] * 8),
            p66=_shift_immediate(names, 'Ux,Ib'),
        )
    entries[0x73] = prefixed(
        none=group(
            [None, None, op('psrlq', 'Nq,Ib'), None, None, None, op('psllq', 'Nq,Ib'), None]
        ),
        p66=group(
            [
                None,
                None,
                op('psrlq', 'Ux,Ib'),
                op('psrldq', 'Ux,Ib'),
                None,
                None,
                op('psllq', 'Ux,Ib'),
                op('pslldq', 'Ux,Ib'),
            ]
        ),
    )
    entries[0x77] = op('emms')
    return entries


def _three_byte_38():
    """
    Collect the entries of the 0F 38 map.

    Returns:
        dict: The entries keyed by the third opcode byte.
    """
    entries = {}
    for opcode, name in SHUFFLE_NAMES.items():
        entries[opcode] = _mmx_or_xmm(name)
    for opcode, name in PACKED_DOUBLE_38_NAMES.items():
        entries[opcode] = _p66(name)
    for opcode, (name, specs) in WIDENING.items():
        entries[opcode] = _p66(name, specs)
    entries[0x10] = _p66('pblendvb')
    entries[0x14] = _p66('blendvps')
    entries[0x15] = _p66('blendvpd')
    entries[0x17] = _p66('ptest')
    entries[0xF0] = prefixed(none=op('movbe', 'Gv,Mv'), f2=op('crc32', 'Gy,Eb'))
    entries[0xF1] = prefixed(none=op('movbe', 'Mv,Gv'), f2=op('crc32', 'Gy,Ev'))
    return entries


def _three_byte_3a():
    """
    Collect the entries of the 0F 3A map.

    Returns:
        dict: The entries keyed by the third opcode byte.
    """
    entries = {}
    for opcode, (name, specs) in THREE_BYTE_3A_NAMES.items():
        entries[opcode] = _p66(name, specs)
    entries[0x0F] = prefixed(none=op('palignr', 'Pq,Qq,Ib'), p66=op('palignr', 'Vx,Wx,Ib'))
    entries[0x14] = _p66('pextrb', 'Ed,Vx,Ib')
    entries[0x15] = _p66('pextrw', 'Ed,Vx,Ib')
    entries[0x16] = _p66(('pextrd', 'pextrq'), 'Ey,Vx,Ib')
    entries[0x17] = _p66('extractps', 'Ed,Vx,Ib')
    entries[0x20] = _p66('pinsrb', 'Vx,Ed,Ib')
    entries[0x22] = _p66(('pinsrd', 'pinsrq'), 'Vx,Ey,Ib')
    return entries


MAP_0F_SSE = _two_byte_entries()
MAP_0F38 = _three_byte_38()
MAP_0F3A = _three_byte_3a()
