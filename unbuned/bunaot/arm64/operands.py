"""
Immediate, shift, condition, list and memory operands, and the text that each prints as.

Immediates print the way capstone prints them: values up to nine in decimal and
larger magnitudes in hex, with a leading minus for a negative value. Shift
amounts always print in decimal.
"""

DECIMAL_LIMIT = 9
FLOAT_DIGITS = 8
MEMORY_MODES = (None, 'pre', 'post')
MASK64 = (1 << 64) - 1


def format_number(value):
    """
    Spell an integer as an immediate, offset or branch target.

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


def extend_text(kind, amount):
    """
    Spell a shift or extension of a register operand.

    Args:
        kind (str): Shift or extend name such as `lsl`, `uxtw` or `sxtx`.
        amount (int|None): Amount in bits, or None for an unamounted extension.

    Returns:
        str: The name, followed by ` #amount` when an amount is given.
    """
    if amount is None:
        return kind
    return '{} #{}'.format(kind, amount)


class Immediate(object):
    """
    A constant operand, or the absolute target of a PC-relative instruction.
    """

    __slots__ = ('value', 'size')

    def __init__(self, value, size=8):
        """
        Hold a constant operand.

        Args:
            value (int): The value as capstone prints it, negative where capstone prints a minus.
            size (int): Size of the operand in bytes.
        """
        self.value = value
        self.size = size

    def text(self):
        """
        Spell the constant as an operand.

        Returns:
            str: `#` followed by the number.
        """
        return '#' + format_number(self.value)

    def __eq__(self, other):
        """
        Compare two immediates by value and size.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is an immediate with the same value and size.
        """
        return isinstance(other, Immediate) and self.value == other.value and self.size == other.size

    def __hash__(self):
        """
        Hash an immediate by its fields.

        Returns:
            int: Hash of the (value, size) pair.
        """
        return hash((self.value, self.size))

    def __repr__(self):
        """
        Show the immediate as a constructor call.

        Returns:
            str: `Immediate(value, size)` spelled out.
        """
        return 'Immediate({}, {})'.format(self.value, self.size)


class FloatImmediate(object):
    """
    A floating point constant of an fmov or fcmp encoding.
    """

    __slots__ = ('value', 'size')

    def __init__(self, value, size):
        """
        Hold a floating point constant.

        Args:
            value (float): The constant's value.
            size (int): Size of the scalar register it loads, 2, 4 or 8 bytes.
        """
        self.value = value
        self.size = size

    def text(self):
        """
        Spell the constant with eight decimals, or `0.0` for zero.

        Returns:
            str: `#` followed by the constant.
        """
        if self.value == 0:
            return '#0.0'
        return '#{:.{}f}'.format(self.value, FLOAT_DIGITS)

    def __eq__(self, other):
        """
        Compare two floating point constants by value and size.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a float constant with the same value and size.
        """
        return isinstance(other, FloatImmediate) and self.value == other.value and self.size == other.size

    def __hash__(self):
        """
        Hash a floating point constant by its fields.

        Returns:
            int: Hash of the (value, size) pair.
        """
        return hash((self.value, self.size))

    def __repr__(self):
        """
        Show the constant as a constructor call.

        Returns:
            str: `FloatImmediate(value, size)` spelled out.
        """
        return 'FloatImmediate({!r}, {})'.format(self.value, self.size)


class Shift(object):
    """
    A shift or extension applied to a register operand, such as `lsl #3`.
    """

    __slots__ = ('kind', 'amount')

    def __init__(self, kind, amount):
        """
        Hold a shift.

        Args:
            kind (str): Shift name: lsl, lsr, asr or ror, or an extend such as uxtw.
            amount (int|None): Amount in bits, or None when the operand prints no amount.
        """
        self.kind = kind
        self.amount = amount

    def text(self):
        """
        Spell the shift as an operand.

        Returns:
            str: The kind, then ` #amount` when an amount is given.
        """
        return extend_text(self.kind, self.amount)

    def __eq__(self, other):
        """
        Compare two shifts by kind and amount.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a shift with the same kind and amount.
        """
        return isinstance(other, Shift) and self.kind == other.kind and self.amount == other.amount

    def __hash__(self):
        """
        Hash a shift by its fields.

        Returns:
            int: Hash of the (kind, amount) pair.
        """
        return hash((self.kind, self.amount))

    def __repr__(self):
        """
        Show the shift as a constructor call.

        Returns:
            str: `Shift(kind, amount)` spelled out.
        """
        return 'Shift({!r}, {!r})'.format(self.kind, self.amount)


class Condition(object):
    """
    A condition code operand, such as the `eq` of a conditional select.
    """

    __slots__ = ('name',)

    def __init__(self, name):
        """
        Name a condition.

        Args:
            name (str): Lowercase condition name, such as `eq`, `hs` or `al`.
        """
        self.name = name

    def text(self):
        """
        Spell the condition as an operand.

        Returns:
            str: The condition name.
        """
        return self.name

    def __eq__(self, other):
        """
        Compare two conditions by name.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a condition with the same name.
        """
        return isinstance(other, Condition) and self.name == other.name

    def __hash__(self):
        """
        Hash a condition by its name.

        Returns:
            int: Hash of the name.
        """
        return hash(self.name)

    def __repr__(self):
        """
        Show the condition as a constructor call.

        Returns:
            str: `Condition(name)` spelled out.
        """
        return 'Condition({!r})'.format(self.name)


class Name(object):
    """
    A named option operand, such as the barrier domain of dmb or the prefetch operation of prfm.
    """

    __slots__ = ('name',)

    def __init__(self, name):
        """
        Hold a named option.

        Args:
            name (str): The option spelled as capstone spells it.
        """
        self.name = name

    def text(self):
        """
        Spell the option as an operand.

        Returns:
            str: The option name.
        """
        return self.name

    def __eq__(self, other):
        """
        Compare two named options by name.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a named option with the same name.
        """
        return isinstance(other, Name) and self.name == other.name

    def __hash__(self):
        """
        Hash a named option by its name.

        Returns:
            int: Hash of the name.
        """
        return hash(self.name)

    def __repr__(self):
        """
        Show the option as a constructor call.

        Returns:
            str: `Name(name)` spelled out.
        """
        return 'Name({!r})'.format(self.name)


class RegisterList(object):
    """
    A list of vector registers in braces, optionally with a lane after the closing brace.
    """

    __slots__ = ('registers', 'lane')

    def __init__(self, registers, lane=None):
        """
        Hold a register list.

        Args:
            registers (tuple): The Register operands, in order.
            lane (int|None): Lane index printed after the closing brace, or None.
        """
        self.registers = registers
        self.lane = lane

    def text(self):
        """
        Spell the list as an operand.

        Returns:
            str: The registers in braces, separated by `, `, then `[lane]` when set.
        """
        text = '{' + ', '.join(register.text() for register in self.registers) + '}'
        if self.lane is not None:
            text += '[{}]'.format(format_number(self.lane))
        return text

    def __eq__(self, other):
        """
        Compare two register lists by registers and lane.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: True when the other object is a register list with the same registers and lane.
        """
        return isinstance(other, RegisterList) and self.registers == other.registers and self.lane == other.lane

    def __hash__(self):
        """
        Hash a register list by its fields.

        Returns:
            int: Hash of the (registers, lane) pair.
        """
        return hash((self.registers, self.lane))

    def __repr__(self):
        """
        Show the register list as a constructor call.

        Returns:
            str: `RegisterList(registers, lane)` spelled out.
        """
        return 'RegisterList({!r}, {!r})'.format(self.registers, self.lane)


class Memory(object):
    """
    A memory operand: `[base, index{, extend #shift}, #displacement]` with an optional write-back.
    """

    __slots__ = ('base', 'index', 'extend', 'shift', 'displacement', 'size', 'mode', 'post_style')

    def __init__(
        self,
        base,
        index=None,
        extend=None,
        shift=None,
        displacement=0,
        size=0,
        mode=None,
        post_style=None,
    ):
        """
        Describe a memory operand.

        Args:
            base (str): Base register name, such as `x1` or `sp`.
            index (str|None): Index register name for a register offset, or None.
            extend (str|None): Index extension: lsl, uxtw, sxtw or sxtx, or None when there is no index.
            shift (int|None): Amount of the index shift when it prints, else None.
            displacement (int): Signed byte offset, or the post-index immediate in post mode.
            size (int): Size of the access in bytes, 0 when unknown.
            mode (str|None): None for a plain offset, `pre` for pre-index, `post` for post-index.
            post_style (str|None): How a post-index immediate prints: None for signed hex, `unsigned` for the 64-bit unsigned value of a negative offset, `decimal` for plain decimal.

        Raises:
            ValueError: When the mode is not one of None, pre and post.
        """
        if mode not in MEMORY_MODES:
            raise ValueError('unknown memory mode {!r}'.format(mode))
        self.base = base
        self.index = index
        self.extend = extend
        self.shift = shift
        self.displacement = displacement
        self.size = size
        self.mode = mode
        self.post_style = post_style

    def text(self):
        """
        Spell the memory reference as an operand.

        Returns:
            str: The bracketed address with its offset, index or write-back, as capstone prints it.
        """
        if self.mode == 'post':
            tail = self.index if self.index is not None else '#' + self._post_text()
            return '[{}], {}'.format(self.base, tail)
        inside = [self.base]
        if self.index is not None:
            inside.append(self._index_text())
        elif self.mode == 'pre' or self.displacement != 0:
            inside.append('#' + format_number(self.displacement))
        text = '[' + ', '.join(inside) + ']'
        if self.mode == 'pre':
            text += '!'
        return text

    def _post_text(self):
        """
        Spell the post-index immediate in the style of the access.

        Returns:
            str: The immediate without its `#`.
        """
        if self.post_style == 'decimal':
            return str(self.displacement)
        if self.post_style == 'unsigned' and self.displacement < 0:
            return '0x{:x}'.format(self.displacement & MASK64)
        return format_number(self.displacement)

    def _index_text(self):
        """
        Spell the index register with its extension and shift.

        Returns:
            str: The index register, then the extension when it prints, then the shift amount.
        """
        text = self.index
        if self.extend is not None and (self.extend != 'lsl' or self.shift is not None):
            text += ', ' + extend_text(self.extend, self.shift)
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
        Hash a memory operand by its fields.

        Returns:
            int: Hash of the tuple of its fields.
        """
        return hash(tuple(getattr(self, field) for field in self.__slots__))

    def __repr__(self):
        """
        Show the memory operand as a constructor call.

        Returns:
            str: `Memory(...)` spelled out with every field.
        """
        return 'Memory({!r}, {!r}, {!r}, {!r}, {}, {}, {!r}, {})'.format(
            self.base,
            self.index,
            self.extend,
            self.shift,
            self.displacement,
            self.size,
            self.mode,
            self.post_style,
        )
