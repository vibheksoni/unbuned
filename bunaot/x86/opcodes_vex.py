"""
The VEX-encoded AVX and AVX2 entries of the three opcode maps.

Entries are written against the VEX fields the decoder fills in: the `V`
operands name the reg field, `H` the vvvv field, `W` the rm field, and the
`l` sizes follow VEX.L. An opcode that is absent here still decodes at the
right length, the decoder reading a ModRM byte and an imm8 for the maps that
carry one, so a linear sweep stays in step over code it does not name.
"""

from .opcodes_sse import MMX_INTEGER_NAMES, SHUFFLE_NAMES, WIDENING
from .tables import group, op, prefixed

VECTOR_SHIFT_COUNTS = frozenset([0xD1, 0xD2, 0xD3, 0xE1, 0xE2, 0xF1, 0xF2, 0xF3])
ABSOLUTE_NAMES = {0x1C: 'pabsb', 0x1D: 'pabsw', 0x1E: 'pabsd'}
THREE_OPERAND_38 = {
    0x28: 'pmuldq',
    0x29: 'pcmpeqq',
    0x2B: 'packusdw',
    0x36: 'permd',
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
}
TWO_OPERAND_38 = {
    0x17: 'ptest',
    0x2A: 'movntdqa',
    0x41: 'phminposuw',
}
THREE_BYTE_3A_NAMES = {
    0x00: ('vpermq', 'Vl,Wl,Ib'),
    0x01: ('vpermpd', 'Vl,Wl,Ib'),
    0x02: ('vpblendd', 'Vl,Hl,Wl,Ib'),
    0x04: ('vpermilps', 'Vl,Wl,Ib'),
    0x05: ('vpermilpd', 'Vl,Wl,Ib'),
    0x06: ('vperm2f128', 'Vl,Hl,Wl,Ib'),
    0x08: ('vroundps', 'Vl,Wl,Ib'),
    0x09: ('vroundpd', 'Vl,Wl,Ib'),
    0x0A: ('vroundss', 'Vx,Hx,Wd,Ib'),
    0x0B: ('vroundsd', 'Vx,Hx,Wq,Ib'),
    0x0C: ('vblendps', 'Vl,Hl,Wl,Ib'),
    0x0D: ('vblendpd', 'Vl,Hl,Wl,Ib'),
    0x0E: ('vpblendw', 'Vl,Hl,Wl,Ib'),
    0x0F: ('vpalignr', 'Vl,Hl,Wl,Ib'),
    0x18: ('vinsertf128', 'Vl,Hl,Wx,Ib'),
    0x19: ('vextractf128', 'Wx,Vl,Ib'),
    0x21: ('vinsertps', 'Vx,Hx,Wd,Ib'),
    0x38: ('vinserti128', 'Vl,Hl,Wx,Ib'),
    0x39: ('vextracti128', 'Wx,Vl,Ib'),
    0x40: ('vdpps', 'Vl,Hl,Wl,Ib'),
    0x41: ('vdppd', 'Vx,Hx,Wx,Ib'),
    0x42: ('vmpsadbw', 'Vl,Hl,Wl,Ib'),
    0x44: ('vpclmulqdq', 'Vx,Hx,Wx,Ib'),
    0x46: ('vperm2i128', 'Vl,Hl,Wl,Ib'),
    0x4A: ('vblendvps', 'Vl,Hl,Wl,Lx'),
    0x4B: ('vblendvpd', 'Vl,Hl,Wl,Lx'),
    0x4C: ('vpblendvb', 'Vl,Hl,Wl,Lx'),
    0x60: ('vpcmpestrm', 'Vx,Wx,Ib'),
    0x61: ('vpcmpestri', 'Vx,Wx,Ib'),
    0x62: ('vpcmpistrm', 'Vx,Wx,Ib'),
    0x63: ('vpcmpistri', 'Vx,Wx,Ib'),
}
ARITHMETIC_SCALARS = {0x58: 'vadd', 0x59: 'vmul', 0x5C: 'vsub', 0x5D: 'vmin', 0x5E: 'vdiv', 0x5F: 'vmax'}
LOGICAL_PACKED = {0x54: 'vand', 0x55: 'vandn', 0x56: 'vor', 0x57: 'vxor'}


def _mod_split(memory, register):
    """
    Choose between a memory form and a register form by the mod field.

    Args:
        memory (Op): Entry for a ModRM byte with mod other than 3.
        register (Op): Entry for a ModRM byte with mod 3.

    Returns:
        Group: The entry that picks `register` for mod 3 and `memory` otherwise.
    """
    return group([memory] * 8, {modrm: register for modrm in range(0xC0, 0x100)})


def _vpacked(name, specs='Vl,Hl,Wl'):
    """
    Build a VEX entry that exists under the 66 prefix only.

    Args:
        name (str): Mnemonic with the v prefix.
        specs (str): Operand specs in Intel order.

    Returns:
        Prefixed: The entry for the 66 prefix.
    """
    return prefixed(p66=op(name, specs))


def _map1_moves():
    """
    Collect the VEX moves, conversions and compares of the 0F map.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    return {
        0x10: prefixed(
            none=op('vmovups', 'Vl,Wl'),
            p66=op('vmovupd', 'Vl,Wl'),
            f3=_mod_split(op('vmovss', 'Vx,Wd'), op('vmovss', 'Vx,Hx,Wx')),
            f2=_mod_split(op('vmovsd', 'Vx,Wq'), op('vmovsd', 'Vx,Hx,Wx')),
        ),
        0x11: prefixed(
            none=op('vmovups', 'Wl,Vl'),
            p66=op('vmovupd', 'Wl,Vl'),
            f3=_mod_split(op('vmovss', 'Wd,Vx'), op('vmovss', 'Wx,Hx,Vx')),
            f2=_mod_split(op('vmovsd', 'Wq,Vx'), op('vmovsd', 'Wx,Hx,Vx')),
        ),
        0x12: prefixed(
            none=op('vmovlps', 'Vx,Hx,Wq'),
            p66=op('vmovlpd', 'Vx,Hx,Wq'),
            f3=op('vmovsldup', 'Vl,Wl'),
            f2=op('vmovddup', 'Vl,Wl'),
        ),
        0x13: prefixed(none=op('vmovlps', 'Mq,Vx'), p66=op('vmovlpd', 'Mq,Vx')),
        0x14: prefixed(none=op('vunpcklps', 'Vl,Hl,Wl'), p66=op('vunpcklpd', 'Vl,Hl,Wl')),
        0x15: prefixed(none=op('vunpckhps', 'Vl,Hl,Wl'), p66=op('vunpckhpd', 'Vl,Hl,Wl')),
        0x16: prefixed(
            none=op('vmovhps', 'Vx,Hx,Wq'),
            p66=op('vmovhpd', 'Vx,Hx,Wq'),
            f3=op('vmovshdup', 'Vl,Wl'),
        ),
        0x17: prefixed(none=op('vmovhps', 'Mq,Vx'), p66=op('vmovhpd', 'Mq,Vx')),
        0x28: prefixed(none=op('vmovaps', 'Vl,Wl'), p66=op('vmovapd', 'Vl,Wl')),
        0x29: prefixed(none=op('vmovaps', 'Wl,Vl'), p66=op('vmovapd', 'Wl,Vl')),
        0x2A: prefixed(f3=op('vcvtsi2ss', 'Vx,Hx,Ey'), f2=op('vcvtsi2sd', 'Vx,Hx,Ey')),
        0x2B: prefixed(none=op('vmovntps', 'Mx,Vx'), p66=op('vmovntpd', 'Mx,Vx')),
        0x2C: prefixed(f3=op('vcvttss2si', 'Gy,Wd'), f2=op('vcvttsd2si', 'Gy,Wq')),
        0x2D: prefixed(f3=op('vcvtss2si', 'Gy,Wd'), f2=op('vcvtsd2si', 'Gy,Wq')),
        0x2E: prefixed(none=op('vucomiss', 'Vx,Wd'), p66=op('vucomisd', 'Vx,Wq')),
        0x2F: prefixed(none=op('vcomiss', 'Vx,Wd'), p66=op('vcomisd', 'Vx,Wq')),
        0x50: prefixed(none=op('vmovmskps', 'Gd,Ul'), p66=op('vmovmskpd', 'Gd,Ul')),
        0x52: prefixed(none=op('vrsqrtps', 'Vl,Wl'), f3=op('vrsqrtss', 'Vx,Hx,Wd')),
        0x53: prefixed(none=op('vrcpps', 'Vl,Wl'), f3=op('vrcpss', 'Vx,Hx,Wd')),
        0x5A: prefixed(
            none=op('vcvtps2pd', 'Vl,Wx'),
            p66=op('vcvtpd2ps', 'Vx,Wl'),
            f3=op('vcvtss2sd', 'Vx,Hx,Wd'),
            f2=op('vcvtsd2ss', 'Vx,Hx,Wq'),
        ),
        0x5B: prefixed(
            none=op('vcvtdq2ps', 'Vl,Wl'),
            p66=op('vcvtps2dq', 'Vl,Wl'),
            f3=op('vcvttps2dq', 'Vl,Wl'),
        ),
        0x6E: prefixed(p66=op(('vmovd', 'vmovq'), 'Vx,Ey')),
        0x6F: prefixed(p66=op('vmovdqa', 'Vl,Wl'), f3=op('vmovdqu', 'Vl,Wl')),
        0x70: prefixed(
            p66=op('vpshufd', 'Vl,Wl,Ib'),
            f3=op('vpshufhw', 'Vl,Wl,Ib'),
            f2=op('vpshuflw', 'Vl,Wl,Ib'),
        ),
        0x7C: prefixed(p66=op('vhaddpd', 'Vl,Hl,Wl'), f2=op('vhaddps', 'Vl,Hl,Wl')),
        0x7D: prefixed(p66=op('vhsubpd', 'Vl,Hl,Wl'), f2=op('vhsubps', 'Vl,Hl,Wl')),
        0x7E: prefixed(p66=op(('vmovd', 'vmovq'), 'Ey,Vx'), f3=op('vmovq', 'Vx,Wq')),
        0x7F: prefixed(p66=op('vmovdqa', 'Wl,Vl'), f3=op('vmovdqu', 'Wl,Vl')),
        0xC2: prefixed(
            none=op('vcmpps', 'Vl,Hl,Wl,Ib'),
            p66=op('vcmppd', 'Vl,Hl,Wl,Ib'),
            f3=op('vcmpss', 'Vx,Hx,Wd,Ib'),
            f2=op('vcmpsd', 'Vx,Hx,Wq,Ib'),
        ),
        0xC4: prefixed(p66=op('vpinsrw', 'Vx,Hx,Ed,Ib')),
        0xC5: prefixed(p66=op('vpextrw', 'Gd,Ux,Ib')),
        0xC6: prefixed(none=op('vshufps', 'Vl,Hl,Wl,Ib'), p66=op('vshufpd', 'Vl,Hl,Wl,Ib')),
        0xD0: prefixed(p66=op('vaddsubpd', 'Vl,Hl,Wl'), f2=op('vaddsubps', 'Vl,Hl,Wl')),
        0xD6: prefixed(p66=op('vmovq', 'Wq,Vx')),
        0xD7: prefixed(p66=op('vpmovmskb', 'Gd,Ul')),
        0xE6: prefixed(
            p66=op('vcvttpd2dq', 'Vx,Wl'),
            f3=op('vcvtdq2pd', 'Vl,Wx'),
            f2=op('vcvtpd2dq', 'Vx,Wl'),
        ),
        0xE7: prefixed(p66=op('vmovntdq', 'Mx,Vl')),
        0xF0: prefixed(f2=op('vlddqu', 'Vl,Mx')),
        0xF7: prefixed(p66=op('vmaskmovdqu', 'Vx,Ux')),
    }


def _map1_integer():
    """
    Collect the VEX integer operations of the 0F map, all under the 66 prefix.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    entries = {}
    for opcode, name in MMX_INTEGER_NAMES.items():
        specs = 'Vl,Hl,Wx' if opcode in VECTOR_SHIFT_COUNTS else 'Vl,Hl,Wl'
        entries[opcode] = prefixed(p66=op('v' + name, specs))
    shifts = {
        0x71: {2: 'vpsrlw', 4: 'vpsraw', 6: 'vpsllw'},
        0x72: {2: 'vpsrld', 4: 'vpsrad', 6: 'vpslld'},
        0x73: {2: 'vpsrlq', 3: 'vpsrldq', 6: 'vpsllq', 7: 'vpslldq'},
    }
    for opcode, names in shifts.items():
        entries[opcode] = prefixed(
            p66=group([op(names[reg], 'Hl,Ul,Ib') if reg in names else None for reg in range(8)])
        )
    entries[0x77] = op('vzeroupper')
    entries[0x6C] = _vpacked('vpunpcklqdq')
    entries[0x6D] = _vpacked('vpunpckhqdq')
    return entries


def _map1_arithmetic():
    """
    Collect the VEX arithmetic and logical operations of the 0F map.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    entries = {}
    for opcode, stem in ARITHMETIC_SCALARS.items():
        entries[opcode] = prefixed(
            none=op(stem + 'ps', 'Vl,Hl,Wl'),
            p66=op(stem + 'pd', 'Vl,Hl,Wl'),
            f3=op(stem + 'ss', 'Vx,Hx,Wd'),
            f2=op(stem + 'sd', 'Vx,Hx,Wq'),
        )
    entries[0x51] = prefixed(
        none=op('vsqrtps', 'Vl,Wl'),
        p66=op('vsqrtpd', 'Vl,Wl'),
        f3=op('vsqrtss', 'Vx,Hx,Wd'),
        f2=op('vsqrtsd', 'Vx,Hx,Wq'),
    )
    for opcode, stem in LOGICAL_PACKED.items():
        entries[opcode] = prefixed(
            none=op(stem + 'ps', 'Vl,Hl,Wl'),
            p66=op(stem + 'pd', 'Vl,Hl,Wl'),
        )
    return entries


def _map2_entries():
    """
    Collect the VEX entries of the 0F 38 map.

    Returns:
        dict: The entries keyed by the third opcode byte.
    """
    entries = {}
    for opcode, name in SHUFFLE_NAMES.items():
        entries[opcode] = _vpacked('v' + name)
    for opcode, name in ABSOLUTE_NAMES.items():
        entries[opcode] = _vpacked('v' + name, 'Vl,Wl')
    for opcode, name in THREE_OPERAND_38.items():
        entries[opcode] = _vpacked('v' + name)
    for opcode, name in TWO_OPERAND_38.items():
        entries[opcode] = _vpacked('v' + name, 'Vl,Wl')
    for opcode, (name, specs) in WIDENING.items():
        entries[opcode] = _vpacked('v' + name, specs)
    entries[0x18] = _vpacked('vbroadcastss', 'Vx,Wd')
    entries[0x19] = _vpacked('vbroadcastsd', 'Vl,Wq')
    entries[0x1A] = _vpacked('vbroadcastf128', 'Vl,Mx')
    entries[0x58] = _vpacked('vpbroadcastd', 'Vx,Wd')
    entries[0x59] = _vpacked('vpbroadcastq', 'Vx,Wq')
    entries[0x78] = _vpacked('vpbroadcastb', 'Vx,Wx')
    entries[0x79] = _vpacked('vpbroadcastw', 'Vx,Wx')
    return entries


def _map3_entries():
    """
    Collect the VEX entries of the 0F 3A map.

    Returns:
        dict: The entries keyed by the third opcode byte.
    """
    entries = {}
    for opcode, (name, specs) in THREE_BYTE_3A_NAMES.items():
        entries[opcode] = _vpacked(name, specs)
    entries[0x14] = _vpacked('vpextrb', 'Ed,Vx,Ib')
    entries[0x15] = _vpacked('vpextrw', 'Ed,Vx,Ib')
    entries[0x16] = _vpacked(('vpextrd', 'vpextrq'), 'Ey,Vx,Ib')
    entries[0x17] = _vpacked('vextractps', 'Ed,Vx,Ib')
    entries[0x20] = _vpacked('vpinsrb', 'Vx,Hx,Ed,Ib')
    entries[0x22] = _vpacked(('vpinsrd', 'vpinsrq'), 'Vx,Hx,Ey,Ib')
    return entries


def _build_map1():
    """
    Merge the VEX entries of the 0F map.

    Returns:
        dict: The entries keyed by the second opcode byte.
    """
    entries = _map1_moves()
    entries.update(_map1_integer())
    entries.update(_map1_arithmetic())
    return entries


MAP_VEX_0F = _build_map1()
MAP_VEX_0F38 = _map2_entries()
MAP_VEX_0F3A = _map3_entries()
