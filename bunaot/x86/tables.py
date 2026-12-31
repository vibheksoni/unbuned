"""
Vocabulary of the opcode tables: operand specs, entry flags and entry kinds.

A table entry is one of three things. An `Op` names an instruction and lists
its operand specs in Intel order. A `Group` picks an entry by the reg field of
the ModRM byte, and optionally by the whole byte. A `Prefixed` picks an entry
by the mandatory prefix of an SSE instruction.

A spec string such as `Ev` has a kind letter and a size letter. The kind says
where the operand lives: E is a ModRM register or memory operand, G a ModRM
register, M memory only, I an immediate, J a relative branch target, Z a
register in the low bits of the opcode, V a vector register from the reg
field, W a vector register or memory from the rm field. The size letter says
how wide it is: b, w, d, q, x, t are fixed byte counts, v is the operand size,
s is the stack size, y is 4 or 8 by REX.W, l is 16 or 32 by VEX.L.
"""

FLAG_STRING = 1
FLAG_COMPARE = 2
FLAG_BRANCH = 4
FLAG_RETURN = 8
FLAG_NOTRACK = 16
FLAG_STACK = 32
FLAG_ADDRESS = 64
FLAG_NOP90 = 128
FLAG_PREDICATE = 256

MODRM_KINDS = frozenset(['E', 'G', 'M', 'W', 'U', 'V', 'H', 'P', 'Q', 'N', 'S', 'R'])
IMMEDIATE_KINDS = frozenset(['I', 'J', 'O', 'L'])

SPECS = {
    'Eb': ('E', 'b'),
    'Ew': ('E', 'w'),
    'Ed': ('E', 'd'),
    'Eq': ('E', 'q'),
    'Ev': ('E', 'v'),
    'Ee': ('E', 'e'),
    'Ey': ('E', 'y'),
    'Es': ('E', 's'),
    'Gb': ('G', 'b'),
    'Gw': ('G', 'w'),
    'Gd': ('G', 'd'),
    'Gq': ('G', 'q'),
    'Gv': ('G', 'v'),
    'Gy': ('G', 'y'),
    'M': ('M', ''),
    'Mb': ('M', 'b'),
    'Mw': ('M', 'w'),
    'Md': ('M', 'd'),
    'Mq': ('M', 'q'),
    'Mt': ('M', 't'),
    'Mx': ('M', 'x'),
    'Mv': ('M', 'v'),
    'My': ('M', 'y'),
    'Mc': ('M', 'c'),
    'Ib': ('I', 'b'),
    'Ibs': ('I', 'sb'),
    'Iw': ('I', 'w'),
    'Iz': ('I', 'z'),
    'Im': ('I', 'mz'),
    'Iv': ('I', 'v'),
    'Iws': ('I', 'sw'),
    'Izs': ('I', 'zs'),
    'Is': ('I', 'sb'),
    'Ism': ('I', 'sbm'),
    'I1': ('K', '1'),
    'I1m': ('K', 'm'),
    'Jb': ('J', 'jb'),
    'Jz': ('J', 'jz'),
    'Ob': ('O', 'b'),
    'Ov': ('O', 'v'),
    'Zb': ('Z', 'b'),
    'Zv': ('Z', 'v'),
    'Zs': ('Z', 's'),
    'Zy': ('Z', 'y'),
    'AL': ('A', 'b'),
    'Av': ('A', 'v'),
    'Ah': ('A', 'h'),
    'CL': ('C', 'b'),
    'DX': ('D', 'w'),
    'FS': ('F', 'fs'),
    'GS': ('F', 'gs'),
    'Xb': ('X', 'b'),
    'Xv': ('X', 'v'),
    'Xh': ('X', 'h'),
    'Yb': ('Y', 'b'),
    'Yv': ('Y', 'v'),
    'Yh': ('Y', 'h'),
    'Sw': ('S', 'w'),
    'Vx': ('V', 'x'),
    'Vl': ('V', 'l'),
    'Wx': ('W', 'x'),
    'Wl': ('W', 'l'),
    'Wd': ('W', 'd'),
    'Wq': ('W', 'q'),
    'Ux': ('U', 'x'),
    'Ul': ('U', 'l'),
    'Hx': ('H', 'x'),
    'Hl': ('H', 'l'),
    'Pq': ('P', 'q'),
    'Qq': ('Q', 'q'),
    'Nq': ('N', 'q'),
    'Lx': ('L', 'x'),
    'ST': ('R', 'x'),
    'ST0': ('T', 'x'),
}

class Op(object):
    """
    One instruction form: its name, operand specs and the flags its prefixes obey.
    """

    __slots__ = ('name', 'specs', 'flags', 'modrm', 'immediates')

    def __init__(self, name, specs, flags):
        """
        Build an instruction form from its spec strings.

        Args:
            name (str|tuple): Mnemonic, or a tuple of two names keyed by REX.W or
                three names keyed by operand size 2, 4 and 8.
            specs (tuple): Spec tuples `(kind, size)` in Intel order.
            flags (int): Bitwise OR of the FLAG constants.
        """
        self.name = name
        self.specs = specs
        self.flags = flags
        self.modrm = any(kind in MODRM_KINDS for kind, _ in specs)
        self.immediates = tuple((kind, size) for kind, size in specs if kind in IMMEDIATE_KINDS)


class Group(object):
    """
    A table entry chosen by the reg field of the ModRM byte.
    """

    __slots__ = ('entries', 'exact')

    def __init__(self, entries, exact=None):
        """
        Hold the eight entries of a group.

        Args:
            entries (list): Eight entries indexed by the reg field, None where invalid.
            exact (dict|None): Entries keyed by the whole ModRM byte, tried first.
        """
        self.entries = entries
        self.exact = exact or {}


class Prefixed(object):
    """
    A table entry chosen by the mandatory prefix of an SSE or VEX instruction.
    """

    __slots__ = ('variants',)

    def __init__(self, variants):
        """
        Hold the variants of an entry by prefix.

        Args:
            variants (dict): Entries keyed by None, '66', 'f3' or 'f2'.
        """
        self.variants = variants


def spec_list(text):
    """
    Turn a comma-separated list of spec names into spec tuples.

    Args:
        text (str): Spec names such as `Ev,Gv`, or an empty string for no operands.

    Returns:
        tuple: One `(kind, size)` tuple per spec name, in order.
    """
    return tuple(SPECS[name] for name in text.split(',') if name)


def op(name, specs='', flags=0):
    """
    Describe one instruction form.

    Args:
        name (str|tuple): Mnemonic, or a tuple of names keyed by REX.W or operand size.
        specs (str): Comma-separated spec names in Intel order.
        flags (int): Bitwise OR of the FLAG constants.

    Returns:
        Op: The instruction form.
    """
    return Op(name, spec_list(specs), flags)


def group(entries, exact=None):
    """
    Describe a group selected by the reg field.

    Args:
        entries (list): Eight entries for reg 0 to 7.
        exact (dict|None): Entries keyed by the whole ModRM byte.

    Returns:
        Group: The group.
    """
    return Group(list(entries), exact)


def prefixed(none=None, p66=None, f3=None, f2=None):
    """
    Describe an entry selected by its mandatory prefix.

    Args:
        none (object|None): Entry without a mandatory prefix.
        p66 (object|None): Entry for the 66 prefix.
        f3 (object|None): Entry for the F3 prefix.
        f2 (object|None): Entry for the F2 prefix.

    Returns:
        Prefixed: The entry, holding only the variants that were given.
    """
    variants = {}
    for key, entry in ((None, none), ('66', p66), ('f3', f3), ('f2', f2)):
        if entry is not None:
            variants[key] = entry
    return Prefixed(variants)


def build_map(entries, size=256):
    """
    Lay a sparse dict of entries out as a list indexed by opcode byte.

    Args:
        entries (dict): Entries keyed by opcode.
        size (int): Length of the list.

    Returns:
        list: The entry for each opcode, None where the opcode has none.
    """
    table = [None] * size
    for opcode, entry in entries.items():
        table[opcode] = entry
    return table
