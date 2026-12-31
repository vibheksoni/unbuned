"""
Immediate and memory operands, and the Intel text that each one prints as.

Numbers print the way capstone prints them: values up to nine in decimal,
larger magnitudes in hex, a negative value with a leading minus.
"""

MASK64 = (1 << 64) - 1
SIZE_NAMES = {1: 'byte', 2: 'word', 4: 'dword', 8: 'qword', 10: 'xword', 16: 'xmmword', 32: 'ymmword'}
DECIMAL_LIMIT = 9


def format_number(value):
    """
    Spell an integer as an immediate or a displacement.

    Args:
        value (int): The number to spell.

    Returns:
        str: Decimal for magnitudes up to nine, `0x` hex above, with `-` for a negative value.
    """
    if value < 0:
        return '-' + format_number(-value)
    if value > DECIMAL_LIMIT:
        return '0x{:x}'.format(value)
    return str(value)


class Immediate(object):
    """
    A constant operand, or the absolute target of a relative branch.
    """

    __slots__ = ('value', 'size', 'masked')

    def __init__(self, value, size, masked=False):
        """
        Hold a constant operand.

        Args:
            value (int): The value, sign-extended where the encoding sign-extends it.
            size (int): Size of the operand in bytes.
            masked (bool): Whether the text shows the value modulo the operand size.
        """
        self.value = value
        self.size = size
        self.masked = masked

    def text(self):
        """
        Spell the constant as an operand.

        Returns:
            str: The number, masked to the operand size when `masked` is set.
        """
        value = self.value
        if self.masked:
            value &= (1 << (8 * self.size)) - 1
        return format_number(value)

    def __eq__(self, other):
        """
        Compare two immediates by value, size and masking.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is an immediate with the same fields.
        """
        return (
            isinstance(other, Immediate)
            and self.value == other.value
            and self.size == other.size
            and self.masked == other.masked
        )

    def __hash__(self):
        """
        Hash an immediate by its fields.

        Returns:
            int: Hash of the (value, size, masked) triple.
        """
        return hash((self.value, self.size, self.masked))

    def __repr__(self):
        """
        Show the immediate as a constructor call.

        Returns:
            str: `Immediate(value, size)` spelled out.
        """
        return 'Immediate({}, {}, masked={})'.format(self.value, self.size, self.masked)


class Memory(object):
    """
    A memory operand: `[base + index*scale + displacement]` with an optional segment.
    """

    __slots__ = ('base', 'index', 'scale', 'displacement', 'size', 'segment', 'absolute')

    def __init__(self, base, index, scale, displacement, size, segment=None, absolute=None):
        """
        Describe a memory operand.

        Args:
            base (str|None): Base register name, `rip` for RIP-relative, None for no base.
            index (str|None): Index register name, `riz` for an encoded but empty index.
            scale (int): Multiplier of the index: 1, 2, 4 or 8.
            displacement (int): Signed displacement.
            size (int): Size of the operand in bytes, 0 when the operand has no size.
            segment (str|None): Segment override name such as `fs`, or None.
            absolute (int|None): Target address of a RIP-relative operand, else None.
        """
        self.base = base
        self.index = index
        self.scale = scale
        self.displacement = displacement
        self.size = size
        self.segment = segment
        self.absolute = absolute

    def text(self):
        """
        Spell the memory reference as an operand.

        Returns:
            str: Size keyword, segment and bracketed address, as capstone prints them.
        """
        prefix = ''
        name = SIZE_NAMES.get(self.size)
        if name is not None:
            prefix = name + ' ptr '
        if self.segment is not None:
            prefix += self.segment + ':'
        return prefix + '[' + self._address() + ']'

    def _address(self):
        """
        Spell the address inside the brackets.

        Returns:
            str: Terms joined by ` + ` and ` - `, the displacement last.
        """
        terms = []
        if self.base is not None:
            terms.append(self.base)
        if self.index is not None:
            terms.append(self.index if self.scale == 1 else '{}*{}'.format(self.index, self.scale))
        displacement = self.displacement
        if not terms:
            if displacement < 0:
                return '0x{:x}'.format(displacement & MASK64)
            return format_number(displacement)
        text = ' + '.join(terms)
        if displacement > 0:
            text += ' + ' + format_number(displacement)
        elif displacement < 0:
            text += ' - ' + format_number(-displacement)
        return text

    def __eq__(self, other):
        """
        Compare two memory operands by every field.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a memory operand with the same fields.
        """
        return isinstance(other, Memory) and all(
            getattr(self, field) == getattr(other, field) for field in self.__slots__
        )

    def __hash__(self):
        """
        Hash a memory operand by its address fields.

        Returns:
            int: Hash of the base, index, scale, displacement, size and segment.
        """
        return hash((self.base, self.index, self.scale, self.displacement, self.size, self.segment))

    def __repr__(self):
        """
        Show the memory operand as a constructor call.

        Returns:
            str: `Memory(...)` spelled out with every field.
        """
        return 'Memory({!r}, {!r}, {}, {}, {}, {!r}, {!r})'.format(
            self.base,
            self.index,
            self.scale,
            self.displacement,
            self.size,
            self.segment,
            self.absolute,
        )
