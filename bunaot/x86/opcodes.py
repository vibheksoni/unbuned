"""
The one-byte opcode map of x86-64, as entries of the `tables` vocabulary.

Opcodes 06, 07, 0E, 16, 17, 1E, 1F, 27, 2F, 37, 3F, 60, 61, 82, 9A, CE, D4,
D5, D6 and EA have no 64-bit meaning and stay None. The 0F escape, the VEX
and EVEX prefixes, the x87 escapes D8 to DF and the legacy prefixes are
handled by the decoder, not by this map.
"""

from .instruction import CONDITIONS
from .tables import (
    FLAG_ADDRESS,
    FLAG_BRANCH,
    FLAG_COMPARE,
    FLAG_NOP90,
    FLAG_NOTRACK,
    FLAG_RETURN,
    FLAG_STACK,
    FLAG_STRING,
    build_map,
    group,
    op,
    prefixed,
)

ALU_NAMES = ('add', 'or', 'adc', 'sbb', 'and', 'sub', 'xor', 'cmp')
LOGICAL_NAMES = frozenset(['or', 'and', 'xor'])
SHIFT_NAMES = ('rol', 'ror', 'rcl', 'rcr', 'shl', 'shr', 'sal', 'sar')
BRANCH = FLAG_BRANCH


def _alu_block(index, name):
    """
    Build the six encodings of one ALU operation.

    Args:
        index (int): Position of the operation in `ALU_NAMES`.
        name (str): Mnemonic of the operation.

    Returns:
        dict: The six entries keyed by opcode.
    """
    base = index * 8
    accumulator = 'Av,Im' if name in LOGICAL_NAMES else 'Av,Iz'
    return {
        base: op(name, 'Eb,Gb'),
        base + 1: op(name, 'Ev,Gv'),
        base + 2: op(name, 'Gb,Eb'),
        base + 3: op(name, 'Gv,Ev'),
        base + 4: op(name, 'AL,Ib'),
        base + 5: op(name, accumulator),
    }


def _string_op(name, specs, flags):
    """
    Build a string instruction whose name depends on the operand size.

    Args:
        name (str): Mnemonic stem, such as `movs`.
        specs (str): Operand specs in Intel order.
        flags (int): Flags of the form.

    Returns:
        Op: The form, named `<stem>b` for bytes and `<stem>w/d/q` otherwise.
    """
    return op(('{}w'.format(name), '{}d'.format(name), '{}q'.format(name)), specs, flags)


def _conditional_jumps(base, specs, prefix, kind):
    """
    Build the sixteen condition-code variants of one opcode row.

    Args:
        base (int): Opcode of the first variant.
        specs (str): Operand specs of every variant.
        prefix (str): Mnemonic stem before the condition, such as `j`.
        kind (int): Flags of every variant.

    Returns:
        dict: The sixteen entries keyed by opcode.
    """
    return {base + index: op(prefix + condition, specs, kind) for index, condition in enumerate(CONDITIONS)}


_MAP = {}
for _index, _name in enumerate(ALU_NAMES):
    _MAP.update(_alu_block(_index, _name))

_MAP.update({0x50 + index: op('push', 'Zs') for index in range(8)})
_MAP.update({0x58 + index: op('pop', 'Zs') for index in range(8)})
_MAP[0x63] = op('movsxd', 'Gv,Ed')
_MAP[0x68] = op('push', 'Izs')
_MAP[0x69] = op('imul', 'Gv,Ev,Iz')
_MAP[0x6A] = op('push', 'Is')
_MAP[0x6B] = op('imul', 'Gv,Ev,Is')
_MAP[0x6C] = op('insb', 'Yb,DX', FLAG_STRING)
_MAP[0x6D] = op(('insw', 'insd', 'insd'), 'Yh,DX', FLAG_STRING)
_MAP[0x6E] = op('outsb', 'DX,Xb', FLAG_STRING)
_MAP[0x6F] = op(('outsw', 'outsd', 'outsd'), 'DX,Xh', FLAG_STRING)
_MAP.update(_conditional_jumps(0x70, 'Jb', 'j', BRANCH))
_MAP[0x80] = group([op(name, 'Eb,Ib') for name in ALU_NAMES])
_MAP[0x81] = group([op(name, 'Ev,Im' if name in LOGICAL_NAMES else 'Ev,Iz') for name in ALU_NAMES])
_MAP[0x83] = group([op(name, 'Ev,Ism' if name in LOGICAL_NAMES else 'Ev,Is') for name in ALU_NAMES])
_MAP[0x84] = op('test', 'Eb,Gb')
_MAP[0x85] = op('test', 'Ev,Gv')
_MAP[0x86] = op('xchg', 'Eb,Gb')
_MAP[0x87] = op('xchg', 'Ev,Gv')
_MAP[0x88] = op('mov', 'Eb,Gb')
_MAP[0x89] = op('mov', 'Ev,Gv')
_MAP[0x8A] = op('mov', 'Gb,Eb')
_MAP[0x8B] = op('mov', 'Gv,Ev')
_MAP[0x8C] = op('mov', 'Ee,Sw')
_MAP[0x8D] = op('lea', 'Gv,M')
_MAP[0x8E] = op('mov', 'Sw,Ee')
_MAP[0x8F] = group([op('pop', 'Es')] + [None] * 7)
_MAP[0x90] = prefixed(
    none=op('xchg', 'Zv,Av', FLAG_NOP90),
    p66=op('xchg', 'Zv,Av', FLAG_NOP90),
    f3=op('pause'),
)
for _index in range(1, 8):
    _MAP[0x90 + _index] = op('xchg', 'Zv,Av')
_MAP[0x98] = op(('cbw', 'cwde', 'cdqe'), '')
_MAP[0x99] = op(('cwd', 'cdq', 'cqo'), '')
_MAP[0x9B] = op('wait')
_MAP[0x9C] = op(('pushf', 'pushfd', 'pushfq'), '', FLAG_STACK)
_MAP[0x9D] = op(('popf', 'popfd', 'popfq'), '', FLAG_STACK)
_MAP[0x9E] = op('sahf')
_MAP[0x9F] = op('lahf')
_MAP[0xA0] = op('movabs', 'AL,Ob')
_MAP[0xA1] = op('movabs', 'Av,Ov')
_MAP[0xA2] = op('movabs', 'Ob,AL')
_MAP[0xA3] = op('movabs', 'Ov,Av')
_MAP[0xA4] = op('movsb', 'Yb,Xb', FLAG_STRING)
_MAP[0xA5] = _string_op('movs', 'Yv,Xv', FLAG_STRING)
_MAP[0xA6] = op('cmpsb', 'Xb,Yb', FLAG_COMPARE)
_MAP[0xA7] = _string_op('cmps', 'Xv,Yv', FLAG_COMPARE)
_MAP[0xA8] = op('test', 'AL,Ib')
_MAP[0xA9] = op('test', 'Av,Iz')
_MAP[0xAA] = op('stosb', 'Yb,AL', FLAG_STRING)
_MAP[0xAB] = _string_op('stos', 'Yv,Av', FLAG_STRING)
_MAP[0xAC] = op('lodsb', 'AL,Xb', FLAG_STRING)
_MAP[0xAD] = _string_op('lods', 'Av,Xv', FLAG_STRING)
_MAP[0xAE] = op('scasb', 'AL,Yb', FLAG_COMPARE)
_MAP[0xAF] = _string_op('scas', 'Av,Yv', FLAG_COMPARE)
_MAP.update({0xB0 + index: op('mov', 'Zb,Ib') for index in range(8)})
_MAP.update({0xB8 + index: op(('mov', 'movabs'), 'Zv,Iv') for index in range(8)})
_MAP[0xC0] = group([op(name, 'Eb,Ib') for name in SHIFT_NAMES])
_MAP[0xC1] = group([op(name, 'Ev,Ib') for name in SHIFT_NAMES])
_MAP[0xC2] = op('ret', 'Iw', BRANCH | FLAG_RETURN)
_MAP[0xC3] = op('ret', '', BRANCH | FLAG_RETURN)
_MAP[0xC6] = group([op('mov', 'Eb,Ib')] + [None] * 7, {0xF8: op('xabort', 'Ib')})
_MAP[0xC7] = group([op('mov', 'Ev,Im')] + [None] * 7, {0xF8: op('xbegin', 'Jz', BRANCH)})
_MAP[0xC8] = op('enter', 'Iws,Ibs')
_MAP[0xC9] = op('leave')
_MAP[0xCA] = op('retf', 'Iw', BRANCH | FLAG_RETURN)
_MAP[0xCB] = op(('retf', 'retfq'), '', BRANCH | FLAG_RETURN)
_MAP[0xCC] = op('int3')
_MAP[0xCD] = op('int', 'Ib')
_MAP[0xCF] = op(('iretw', 'iretd', 'iretq'), '', FLAG_RETURN)
_MAP[0xD0] = group([op(name, 'Eb,I1m' if name == 'rcl' else 'Eb,I1') for name in SHIFT_NAMES])
_MAP[0xD1] = group([op(name, 'Ev,I1m' if name == 'rcl' else 'Ev,I1') for name in SHIFT_NAMES])
_MAP[0xD2] = group([op(name, 'Eb,CL') for name in SHIFT_NAMES])
_MAP[0xD3] = group([op(name, 'Ev,CL') for name in SHIFT_NAMES])
_MAP[0xD7] = op('xlatb')
_MAP[0xE0] = op('loopne', 'Jb', BRANCH)
_MAP[0xE1] = op('loope', 'Jb', BRANCH)
_MAP[0xE2] = op('loop', 'Jb', BRANCH)
_MAP[0xE3] = op(('jrcxz', 'jecxz'), 'Jb', BRANCH | FLAG_ADDRESS)
_MAP[0xE4] = op('in', 'AL,Ib')
_MAP[0xE5] = op('in', 'Ah,Ib')
_MAP[0xE6] = op('out', 'Ib,AL')
_MAP[0xE7] = op('out', 'Ib,Ah')
_MAP[0xE8] = op('call', 'Jz', BRANCH)
_MAP[0xE9] = op('jmp', 'Jz', BRANCH)
_MAP[0xEB] = op('jmp', 'Jb', BRANCH)
_MAP[0xEC] = op('in', 'AL,DX')
_MAP[0xED] = op('in', 'Ah,DX')
_MAP[0xEE] = op('out', 'DX,AL')
_MAP[0xEF] = op('out', 'DX,Ah')
_MAP[0xF1] = op('int1')
_MAP[0xF4] = op('hlt')
_MAP[0xF5] = op('cmc')
_MAP[0xF6] = group(
    [
        op('test', 'Eb,Ib'),
        op('test', 'Eb,Ibs'),
        op('not', 'Eb'),
        op('neg', 'Eb'),
        op('mul', 'Eb'),
        op('imul', 'Eb'),
        op('div', 'Eb'),
        op('idiv', 'Eb'),
    ]
)
_MAP[0xF7] = group(
    [
        op('test', 'Ev,Iz'),
        op('test', 'Ev,Iz'),
        op('not', 'Ev'),
        op('neg', 'Ev'),
        op('mul', 'Ev'),
        op('imul', 'Ev'),
        op('div', 'Ev'),
        op('idiv', 'Ev'),
    ]
)
_MAP[0xF8] = op('clc')
_MAP[0xF9] = op('stc')
_MAP[0xFA] = op('cli')
_MAP[0xFB] = op('sti')
_MAP[0xFC] = op('cld')
_MAP[0xFD] = op('std')
_MAP[0xFE] = group([op('inc', 'Eb'), op('dec', 'Eb')] + [None] * 6)
_MAP[0xFF] = group(
    [
        op('inc', 'Ev'),
        op('dec', 'Ev'),
        op('call', 'Es', BRANCH | FLAG_NOTRACK),
        op('lcall', 'Mt', BRANCH),
        op('jmp', 'Es', BRANCH | FLAG_NOTRACK),
        op('ljmp', 'Mt', BRANCH),
        op('push', 'Es'),
        None,
    ]
)

MAP_ONE_BYTE = build_map(_MAP)
