"""
The 64-bit key that names a shared stub of a Bun ahead-of-time compiled image.

The fields follow `stubs/AOTStubKey.h` of oven-sh/WebKit at the commit that
writes image format 6. An immediate occupies bits 0 to 31, a flag tells
whether it is present in bit 32, the operand register plus one takes bits 33
to 38, the caller frame bits 39 to 41, the count bits 42 to 47, the form bits
48 to 54, and the family plus one bits 55 to 63.
"""

IMMEDIATE_SHIFT = 0
IMMEDIATE_WIDTH = 32
HAS_IMMEDIATE_SHIFT = 32
OPERAND_REGISTER_SHIFT = 33
OPERAND_REGISTER_WIDTH = 6
CALLER_FRAME_SHIFT = 39
CALLER_FRAME_WIDTH = 3
COUNT_SHIFT = 42
COUNT_WIDTH = 6
FORM_SHIFT = 48
FORM_WIDTH = 7
FAMILY_SHIFT = 55
FAMILY_WIDTH = 9

KEY_BITS = 64
MAXIMUM_KEY = (1 << KEY_BITS) - 1
DEFAULT_FORMAT_VERSION = 6

CALLER_FRAMES = ('HasFrame', 'Frameless', 'StubFrame', 'KeepsNoFPRs')
GENERAL_PURPOSE_REGISTERS = (
    'rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi',
    'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15',
)


def default_tables():
    """
    Give the engine tables that a key is read with when no tables are passed.

    Returns:
        EngineTables: The tables of `DEFAULT_FORMAT_VERSION`.
    """
    from . import tables_for

    return tables_for(DEFAULT_FORMAT_VERSION)


def field_of(bits, shift, width):
    """
    Read one field out of the bits of a key.

    Args:
        bits (int): The key's 64 bits.
        shift (int): Position of the field's lowest bit.
        width (int): Number of bits in the field.

    Returns:
        int: The field's value.
    """
    return (bits >> shift) & ((1 << width) - 1)


class StubKey(object):
    """
    One stub key, decoded against the stub families of an engine.
    """

    def __init__(self, bits, tables=None):
        """
        Hold the bits of a key and the engine tables that name its parts.

        Args:
            bits (int): The key as one 64-bit integer.
            tables (EngineTables|None): Tables of the image's format version, default the tables of format 6.

        Raises:
            ValueError: When the bits do not fit in 64 bits.
        """
        if not 0 <= bits <= MAXIMUM_KEY:
            raise ValueError('a stub key is 64 bits, not {!r}'.format(bits))
        self.bits = bits
        self.tables = default_tables() if tables is None else tables

    def __eq__(self, other):
        """
        Compare two keys by their bits.

        Args:
            other (object): The value to compare with.

        Returns:
            bool: True for a key with the same bits.
        """
        return isinstance(other, StubKey) and other.bits == self.bits

    def __hash__(self):
        """
        Hash a key by its bits.

        Returns:
            int: Hash of the bits.
        """
        return hash(self.bits)

    def __repr__(self):
        """
        Show the key as its bits in hexadecimal.

        Returns:
            str: The representation.
        """
        return 'StubKey({:#018x})'.format(self.bits)

    @property
    def family_field(self):
        """
        The family field as stored, which is the family index plus one.

        Returns:
            int: Zero for a key without a family.
        """
        return field_of(self.bits, FAMILY_SHIFT, FAMILY_WIDTH)

    @property
    def family_index(self):
        """
        The index of the stub family in the engine's enum order.

        Returns:
            int|None: The index, or None for a key without a family or with a family the engine does not have.
        """
        index = self.family_field - 1
        if 0 <= index < len(self.tables.stub_families):
            return index
        return None

    @property
    def family(self):
        """
        The stub family that the key names.

        Returns:
            StubFamily|None: The family, or None when `family_index` is None.
        """
        index = self.family_index
        return None if index is None else self.tables.stub_families[index]

    @property
    def form(self):
        """
        The form field of the key, an index into the forms of its family.

        Returns:
            int: The form's index.
        """
        return field_of(self.bits, FORM_SHIFT, FORM_WIDTH)

    @property
    def form_name(self):
        """
        The name of the form, when the family lists one at that index.

        Returns:
            str|None: The name of the form, or None when the family lists none at the index.
        """
        family = self.family
        if family is None or self.form >= len(family.forms):
            return None
        return family.forms[self.form]

    @property
    def count(self):
        """
        The count field, such as the number of arguments.

        Returns:
            int: The count.
        """
        return field_of(self.bits, COUNT_SHIFT, COUNT_WIDTH)

    @property
    def caller_frame(self):
        """
        The frame of the caller that the stub expects.

        Returns:
            str|None: One of `CALLER_FRAMES`, or None for a value the engine does not define.
        """
        value = field_of(self.bits, CALLER_FRAME_SHIFT, CALLER_FRAME_WIDTH)
        return CALLER_FRAMES[value] if value < len(CALLER_FRAMES) else None

    @property
    def operand_register(self):
        """
        The general-purpose register that the key names, in the engine's register numbering.

        Returns:
            str|None: The register's name, or None when the key names none or a register past the general-purpose ones.
        """
        field = field_of(self.bits, OPERAND_REGISTER_SHIFT, OPERAND_REGISTER_WIDTH)
        if field == 0 or field - 1 >= len(GENERAL_PURPOSE_REGISTERS):
            return None
        return GENERAL_PURPOSE_REGISTERS[field - 1]

    @property
    def immediate(self):
        """
        The immediate of the key, which the family gives its meaning.

        Returns:
            int|None: The immediate, or None when the key has none.
        """
        if not field_of(self.bits, HAS_IMMEDIATE_SHIFT, 1):
            return None
        return field_of(self.bits, IMMEDIATE_SHIFT, IMMEDIATE_WIDTH)

    def name(self):
        """
        Build a readable name from the family, form, count and register of the key.

        Returns:
            str: Family, form, count and register joined by underscores, such as `CallMethodOfTable_MapDeleteString_n3`.
        """
        family = self.family
        label = 'UnknownFamily{}'.format(self.family_field) if family is None else family.name
        parts = [label]
        if family is not None and family.forms and self.form_name is not None:
            parts.append(self.form_name)
        if self.count:
            parts.append('n{}'.format(self.count))
        if self.operand_register is not None:
            parts.append(self.operand_register)
        return '_'.join(parts)
