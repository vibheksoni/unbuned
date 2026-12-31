"""
Register files of AArch64 and the operands that name them.

General purpose registers come in four views: x and w with xzr and wzr at
number 31, and sp and wsp at number 31 where the encoding reads the stack
pointer. The scalar floating point and SIMD views are b, h, s, d and q, and the
vector registers carry the arrangement or lane that capstone prints after them.
"""

from .operands import format_number

VECTOR_ARRANGEMENT_BYTES = {
    '8b': 8,
    '16b': 16,
    '4h': 8,
    '8h': 16,
    '2s': 8,
    '4s': 16,
    '1d': 8,
    '2d': 16,
}
ELEMENT_SIZES = {'b': 1, 'h': 2, 's': 4, 'd': 8}


class Register(object):
    """
    One named register, optionally with the vector arrangement or lane it is used with.
    """

    __slots__ = ('name', 'size', 'arrangement', 'lane')

    def __init__(self, name, size, arrangement=None, lane=None):
        """
        Name a register.

        Args:
            name (str): Register name in lowercase, as capstone spells it.
            size (int): Size of the register in bytes.
            arrangement (str|None): Vector arrangement such as `16b`, or element width such as `d`.
            lane (int|None): Element index printed in brackets after the arrangement.
        """
        self.name = name
        self.size = size
        self.arrangement = arrangement
        self.lane = lane

    def text(self):
        """
        Spell the register as an operand.

        Returns:
            str: The name, then `.arrangement` and `[lane]` when they are set.
        """
        text = self.name
        if self.arrangement is not None:
            text += '.' + self.arrangement
        if self.lane is not None:
            text += '[{}]'.format(format_number(self.lane))
        return text

    def __eq__(self, other):
        """
        Compare two registers by every field.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a register with the same fields.
        """
        return (
            isinstance(other, Register)
            and self.name == other.name
            and self.size == other.size
            and self.arrangement == other.arrangement
            and self.lane == other.lane
        )

    def __hash__(self):
        """
        Hash a register by its fields.

        Returns:
            int: Hash of the (name, size, arrangement, lane) tuple.
        """
        return hash((self.name, self.size, self.arrangement, self.lane))

    def __repr__(self):
        """
        Show the register as a constructor call.

        Returns:
            str: `Register(name, size, arrangement, lane)` spelled out.
        """
        return 'Register({!r}, {}, {!r}, {!r})'.format(self.name, self.size, self.arrangement, self.lane)


def _registers(names, size):
    """
    Build the registers of one file that share a size.

    Args:
        names (tuple): Register names, in encoding order.
        size (int): Size of each register in bytes.

    Returns:
        tuple: One Register per name.
    """
    return tuple(Register(name, size) for name in names)


X_ZR = _registers(tuple('x{}'.format(number) for number in range(31)) + ('xzr',), 8)
X_SP = X_ZR[:31] + (Register('sp', 8),)
W_ZR = _registers(tuple('w{}'.format(number) for number in range(31)) + ('wzr',), 4)
W_SP = W_ZR[:31] + (Register('wsp', 4),)
B_REGS = _registers(tuple('b{}'.format(number) for number in range(32)), 1)
H_REGS = _registers(tuple('h{}'.format(number) for number in range(32)), 2)
S_REGS = _registers(tuple('s{}'.format(number) for number in range(32)), 4)
D_REGS = _registers(tuple('d{}'.format(number) for number in range(32)), 8)
Q_REGS = _registers(tuple('q{}'.format(number) for number in range(32)), 16)
SCALAR_BY_SIZE = {1: B_REGS, 2: H_REGS, 4: S_REGS, 8: D_REGS, 16: Q_REGS}
VECTOR_CACHE = {}


def gpr(number, is_64, stack=False):
    """
    Pick the general purpose register that an encoding names.

    Args:
        number (int): Register number from 0 to 31.
        is_64 (bool): True for the x view, False for the w view.
        stack (bool): True when number 31 names sp or wsp rather than the zero register.

    Returns:
        Register: The register operand.
    """
    if is_64:
        return X_SP[number] if stack else X_ZR[number]
    return W_SP[number] if stack else W_ZR[number]


def scalar(number, size):
    """
    Pick the scalar floating point or SIMD register of one size.

    Args:
        number (int): Register number from 0 to 31.
        size (int): Size of the view in bytes: 1, 2, 4, 8 or 16.

    Returns:
        Register: The b, h, s, d or q register.
    """
    return SCALAR_BY_SIZE[size][number]


def vector(number, arrangement, lane=None):
    """
    Name a vector register with its arrangement or element width, and an optional lane.

    Args:
        number (int): Register number from 0 to 31.
        arrangement (str): Arrangement such as `16b` or `2d`, or a single element letter such as `s`.
        lane (int|None): Element index, or None for the whole register.

    Returns:
        Register: The vector register operand.
    """
    key = (number, arrangement, lane)
    register = VECTOR_CACHE.get(key)
    if register is None:
        size = VECTOR_ARRANGEMENT_BYTES.get(arrangement)
        if size is None:
            size = ELEMENT_SIZES[arrangement]
        register = Register('v{}'.format(number), size, arrangement, lane)
        VECTOR_CACHE[key] = register
    return register
