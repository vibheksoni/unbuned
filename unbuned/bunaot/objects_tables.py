"""
Lazy access to the object tables of a program table section.

The tables are read from the image element by element, so an object table
is never copied whole. `ClassIndex` finds the class record of a layout index,
`FieldMatrix` is the compressed field table, and `ShapeSets` tests shapes
against the layout sets and their paged bit sets, as `object/AOTFieldTable.h`,
`object/AOTPagedBitSet.h` and `object/AOTProgramTables.h` read them.
"""

import struct

from .number_tables import popcount
from .objects_records import decode_shape_test
from .objects_schema import (
    FIELD_TABLE_NAME_SHIFT,
    NO_NUMBER,
    PAGED_BIT_SET_HASHED,
    PAGED_BIT_SET_LOCATION_ENTRIES_MASK,
    PAGED_BIT_SET_LOCATION_SHIFT,
    PAGED_BIT_SET_NARROW,
    PAGED_BIT_SET_NONE,
    PAGED_BIT_SET_BITS_PER_PAGE,
)


class TableView(object):
    """
    Random access to the elements of one program table, read on demand.
    """

    def __init__(self, tables, name, element_format):
        """
        Open one table of the program tables.

        Args:
            tables (ProgramTables): The program tables that hold the table.
            name (str): Table name as the engine spells it.
            element_format (str): `struct` format of one element, little-endian.
        """
        self.tables = tables
        self.name = name
        self.format = element_format
        self.size = struct.calcsize(element_format)
        self.count = tables.count(name)
        self.start = tables.ranges[name].offset

    def __len__(self):
        """
        Number of elements of the table.

        Returns:
            int: The element count from the directory.
        """
        return self.count

    def __getitem__(self, index):
        """
        Read the first value of one element.

        Args:
            index (int): Element index.

        Returns:
            int: The first value that the element's format unpacks to.
        """
        return struct.unpack(self.format, self.raw(index))[0]

    def raw(self, index):
        """
        Copy the bytes of one element.

        Args:
            index (int): Element index.

        Returns:
            bytes: The element's bytes.

        Raises:
            IndexError: When the index lies outside the table.
        """
        if not 0 <= index < self.count:
            raise IndexError('{} has {} elements, not element {}'.format(self.name, self.count, index))
        return self.tables.at(self.start + index * self.size, self.size)

    def bytes_at(self, byte_offset, size):
        """
        Copy bytes that lie inside the table, for tables read below element size.

        Args:
            byte_offset (int): Offset from the start of the table.
            size (int): Number of bytes.

        Returns:
            bytes: The bytes.

        Raises:
            IndexError: When the bytes reach past the end of the table.
        """
        if byte_offset < 0 or byte_offset + size > self.count * self.size:
            raise IndexError('{} has no bytes from {} to {}'.format(self.name, byte_offset, byte_offset + size))
        return self.tables.at(self.start + byte_offset, size)


class ClassIndex(object):
    """
    The `classes` table: which layout indices have a class record, and where it lies.
    """

    def __init__(self, tables, number_of_layout_indices):
        """
        Read the group words of the table.

        Args:
            tables (ProgramTables): The program tables that hold the table.
            number_of_layout_indices (int): Number of layout indices, one bit each.
        """
        self.number_of_layout_indices = number_of_layout_indices
        self.words = TableView(tables, 'classes', '<I')
        self.group_words = (number_of_layout_indices + 31) // 32 * 2
        self.number_of_classes = len(self.words) - self.group_words

    def rank(self, index):
        """
        Find the rank of a layout index among the classes.

        Args:
            index (int): Layout index.

        Returns:
            int|None: The rank, or None when the layout has no class record.
        """
        if not 0 <= index < self.number_of_layout_indices:
            return None
        group = index // 32 * 2
        bits = self.words[group]
        if not bits >> index % 32 & 1:
            return None
        return self.words[group + 1] + popcount(bits & ((1 << index % 32) - 1))

    def offset(self, index):
        """
        Find the table offset of the class record of a layout index.

        Args:
            index (int): Layout index.

        Returns:
            int|None: Offset of the `LayoutData` of the class, or None when the layout has no class record.
        """
        rank = self.rank(index)
        if rank is None:
            return None
        return self.words[self.group_words + rank]

    def indices(self):
        """
        List the layout indices that have a class record, in ascending order.

        Returns:
            list: Layout indices, one per class.
        """
        indices = []
        for group in range(0, self.group_words, 2):
            bits = self.words[group]
            for bit in range(32):
                index = group // 2 * 32 + bit
                if bits >> bit & 1 and index < self.number_of_layout_indices:
                    indices.append(index)
        return indices


class FieldMatrix(object):
    """
    The field table, a compressed matrix of shapes by identifier.

    A row lists the entries of the shapes that share a layout. The row of a
    shape is `fieldTable[rows - shape]`, and the entry of an identifier in a
    row is `fieldTable[rows + row + identifier]`.
    """

    def __init__(self, tables, rows, columns):
        """
        Open the field table and its record indices.

        Args:
            tables (ProgramTables): The program tables that hold the tables.
            rows (int): `numberOfFieldTableRows`, the number of shapes with a row.
            columns (int): `numberOfFieldTableColumns`, one column per identifier.
        """
        self.rows = rows
        self.columns = columns
        self.table = TableView(tables, 'fieldTable', '<I')
        self.records = TableView(tables, 'fieldRecordIndices', '<H')

    def row_of_shape(self, shape):
        """
        Find the row of a shape.

        Args:
            shape (int): Shape number.

        Returns:
            int|None: The first entry of the shape's row, or None for a shape without one.
        """
        if not 0 < shape <= self.rows:
            return None
        return self.table[self.rows - shape]

    def entry(self, row, identifier):
        """
        Read the entry of an identifier in a row.

        Args:
            row (int): First entry of the row.
            identifier (int): Identifier number, the column.

        Returns:
            tuple|None: The `FieldTableEntry` word and the `fieldRecordIndices` word, or None when the row has no entry for it.
        """
        if row is None or not 0 < identifier < self.columns:
            return None
        index = row + identifier
        if index >= len(self.records):
            return None
        entry = self.table[self.rows + index]
        if not entry or entry >> FIELD_TABLE_NAME_SHIFT != identifier:
            return None
        return entry, self.records[index]


class ShapeSets(object):
    """
    The layout sets: a shape test per row, and the paged bit sets that refine a test.
    """

    def __init__(self, tables):
        """
        Open the layout sets and the shape set bits.

        Args:
            tables (ProgramTables): The program tables that hold the tables.
        """
        self.tests = TableView(tables, 'layoutSets', '<IIII')
        self.bits = TableView(tables, 'shapeSetBits', '<Q')

    def __len__(self):
        """
        Number of layout sets.

        Returns:
            int: The number of rows of `layoutSets`.
        """
        return len(self.tests)

    def test(self, index):
        """
        Read the shape test of a layout set.

        Args:
            index (int): Row of `layoutSets`.

        Returns:
            ShapeTest: The last shape, the count and the bit set location.
        """
        return decode_shape_test(self.tests.raw(index))

    def contains(self, index, shape):
        """
        Test whether a shape passes a layout set.

        Args:
            index (int): Row of `layoutSets`.
            shape (int): Shape number.

        Returns:
            bool: True when the shape lies in the range of the test and its bit is set, or no bits refine the range.
        """
        test = self.test(index)
        from_last = test.last - shape
        if not 0 <= from_last < test.count:
            return False
        if test.bit_set_location == NO_NUMBER:
            return True
        return self.paged_contains(test.bit_set_location, from_last)

    def members(self, index):
        """
        List the shapes that pass a layout set.

        Args:
            index (int): Row of `layoutSets`.

        Returns:
            list: Shape numbers in ascending order.
        """
        test = self.test(index)
        first = max(0, test.last - test.count + 1)
        return [shape for shape in range(first, test.last + 1) if self.contains(index, shape)]

    def paged_contains(self, location, number):
        """
        Test one number against a paged bit set, as `PagedBitSet::contains` does.

        Args:
            location (int): The bit set location: its first `u64` word and the form of its page entries.
            number (int): Index of the shape in the range of its test.

        Returns:
            bool: True when the number is in the set.
        """
        first = location >> PAGED_BIT_SET_LOCATION_SHIFT
        form = location & PAGED_BIT_SET_LOCATION_ENTRIES_MASK
        if form == PAGED_BIT_SET_HASHED:
            head = self.bits[first]
            multiplier = head & 0xFFFFFFFF
            shift = head >> 32
            slot = ((number * multiplier) & 0xFFFFFFFF) >> shift
            value = struct.unpack('<H', self.bits.bytes_at((first + 1) * 8 + 2 * slot, 2))[0]
            return value == number
        page = number // PAGED_BIT_SET_BITS_PER_PAGE
        if form == PAGED_BIT_SET_NONE:
            word = page
        elif form == PAGED_BIT_SET_NARROW:
            word = self.bits.bytes_at(first * 8 + page, 1)[0]
        else:
            word = struct.unpack('<H', self.bits.bytes_at(first * 8 + 2 * page, 2))[0]
        return bool(self.bits[first + word] >> number % PAGED_BIT_SET_BITS_PER_PAGE & 1)
