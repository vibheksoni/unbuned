"""
Register files of x86-64 and the register operand that names each of them.

Names follow the Intel spelling that capstone prints, so an encoding reads the
same way in both disassemblers.
"""

GPR64_NAMES = ('rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi') + tuple(
    'r{}'.format(number) for number in range(8, 16)
)
GPR32_NAMES = ('eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi') + tuple(
    'r{}d'.format(number) for number in range(8, 16)
)
GPR16_NAMES = ('ax', 'cx', 'dx', 'bx', 'sp', 'bp', 'si', 'di') + tuple(
    'r{}w'.format(number) for number in range(8, 16)
)
GPR8_NAMES = ('al', 'cl', 'dl', 'bl', 'spl', 'bpl', 'sil', 'dil') + tuple(
    'r{}b'.format(number) for number in range(8, 16)
)
GPR8_LEGACY_NAMES = ('al', 'cl', 'dl', 'bl', 'ah', 'ch', 'dh', 'bh') + GPR8_NAMES[8:]
SEGMENT_NAMES = ('es', 'cs', 'ss', 'ds', 'fs', 'gs', '?', '?')


class Register(object):
    """
    One named register of a register file.
    """

    __slots__ = ('name', 'size')

    def __init__(self, name, size):
        """
        Name a register.

        Args:
            name (str): Register name in lowercase, as capstone spells it.
            size (int): Size of the register in bytes.
        """
        self.name = name
        self.size = size

    def text(self):
        """
        Spell the register as an operand.

        Returns:
            str: The register name.
        """
        return self.name

    def __eq__(self, other):
        """
        Compare two registers by name and size.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a register with the same name and size.
        """
        return isinstance(other, Register) and self.name == other.name and self.size == other.size

    def __hash__(self):
        """
        Hash a register by its name and size.

        Returns:
            int: Hash of the (name, size) pair.
        """
        return hash((self.name, self.size))

    def __repr__(self):
        """
        Show the register as a constructor call.

        Returns:
            str: `Register(name, size)` spelled out.
        """
        return 'Register({!r}, {})'.format(self.name, self.size)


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


GPR_BY_SIZE = {
    1: _registers(GPR8_NAMES, 1),
    2: _registers(GPR16_NAMES, 2),
    4: _registers(GPR32_NAMES, 4),
    8: _registers(GPR64_NAMES, 8),
}
GPR8_LEGACY = _registers(GPR8_LEGACY_NAMES, 1)
XMM = _registers(tuple('xmm{}'.format(number) for number in range(16)), 16)
YMM = _registers(tuple('ymm{}'.format(number) for number in range(16)), 32)
MMX = _registers(tuple('mm{}'.format(number) for number in range(8)), 8)
ST = _registers(tuple('st({})'.format(number) for number in range(8)), 10)
SEGMENTS = _registers(SEGMENT_NAMES, 2)
DX = Register('dx', 2)


def gpr(index, size, rex_present):
    """
    Pick the general purpose register that an encoding names.

    Byte registers 4 to 7 are ah to bh without a REX prefix and spl to dil with one.

    Args:
        index (int): Register number from 0 to 15.
        size (int): Size of the register in bytes: 1, 2, 4 or 8.
        rex_present (bool): Whether the instruction carries a REX prefix.

    Returns:
        Register: The register operand.
    """
    if size == 1 and not rex_present:
        return GPR8_LEGACY[index]
    return GPR_BY_SIZE[size][index]
