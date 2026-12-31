import collections
import struct
import time
import unittest
from pathlib import Path

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.errors import ImageError
from unbuned.bunaot.objects import ObjectTable
from unbuned.bunaot.objects_records import decode_layout_header
from unbuned.bunaot.objects_schema import (
    FIELD_ACCESSOR,
    FIELD_OUT_OF_LINE,
    KIND_INSTANCE,
    LAYOUT_KINDS,
    LAYOUT_RECORD_SIZES,
    NO_NUMBER,
)
from unbuned.bunaot.program_tables import ProgramTables, TableRange
from unbuned.bunaot.text import IdentifierEntry

CLAUDE_EXECUTABLE = Path.home() / '.local' / 'bin' / 'claude.exe'
TABLE_NAMES = (
    'allocationForms',
    'allocationRows',
    'classAccessors',
    'classMemberRows',
    'classes',
    'constructedAllocations',
    'fieldRecordIndices',
    'fieldTable',
    'functionNameGroups',
    'functionNames',
    'layoutSets',
    'layouts',
    'parsedRecordNames',
    'parsedRecordShapes',
    'parsedRecordStarts',
    'propertyRuns',
    'shapeSetBits',
    'sourceFunctions',
)
Fixed = collections.namedtuple('Fixed', [
    'number_of_shapes',
    'first_environment_shape',
    'number_of_layout_indices',
    'number_of_field_table_rows',
    'number_of_field_table_columns',
    'closure_functions_first',
])
NO_LISTED = 1 << 31


def pack_layout(kind, index, shape, size, fields=0, operands=0, orders=0, orders_offset=0, format_version=6):
    """
    Pack the `LayoutData` record of an object layout.

    Args:
        kind (int): Layout kind number.
        index (int): Layout index.
        shape (int): Shape number.
        size (int): Object size in bytes.
        fields (int): Number of fields that follow.
        operands (int): Number of field operand words that follow the fields.
        orders (int): Number of key orders.
        orders_offset (int): Table offset of the list of key order offsets.
        format_version (int): Image format version, which picks the record's layout.

    Returns:
        bytes: The 32 bytes of a format 6 record, or the 28 bytes of a format 8 record.
    """
    if format_version == 8:
        return struct.pack('<IIIHHHHiI', kind, index, shape, size, orders, fields, operands, 0, orders_offset)
    return struct.pack('<IIIIHHIiI', kind, index, shape, size, fields, operands, orders, 0, orders_offset)


def pack_field(identifier, offset, representation, flags=0):
    """
    Pack one `FieldData` record.

    Args:
        identifier (int): Identifier number of the field's name.
        offset (int): Slot offset from the start of the object.
        representation (int): Slot representation number.
        flags (int): The `u16` flags of the field.

    Returns:
        bytes: The 12 bytes of the record.
    """
    return struct.pack('<IHHI', identifier, flags, 0, offset | representation << 24)


def pack_class(constructor, methods, static_methods, static_fields):
    """
    Pack the `ClassData` record that lies in front of a class layout.

    Args:
        constructor (int): Entrypoint function number of the constructor.
        methods (int): Number of prototype methods.
        static_methods (int): Number of static methods.
        static_fields (int): Number of static fields.

    Returns:
        bytes: The 56 bytes of the record.
    """
    words = [NO_NUMBER, NO_NUMBER, constructor, NO_NUMBER, methods, static_methods, static_fields, 0, 0, NO_NUMBER, NO_NUMBER, 0, 0, 0]
    return struct.pack('<14I', *words)


def pack_method(identifier, kind, function):
    """
    Pack one `MethodData` record of a class.

    Args:
        identifier (int): Identifier number of the method's name.
        kind (int): Method kind: 0 for a method, 1 for a getter, 2 for a setter.
        function (int): Entrypoint function number.

    Returns:
        bytes: The 8 bytes of the record.
    """
    return struct.pack('<II', identifier | kind << 24, function)


def pack_number24(number):
    """
    Pack one `Number24`.

    Args:
        number (int): The number, at most 24 bits.

    Returns:
        bytes: Three little-endian bytes.
    """
    return number.to_bytes(3, 'little')


class SectionBuilder(object):
    """
    Lay out the bytes of a program tables section and remember where each table lies.
    """

    def __init__(self):
        """
        Start an empty section.
        """
        self.data = bytearray()
        self.ranges = {}

    def place(self, raw):
        """
        Append bytes to the section.

        Args:
            raw (bytes): The bytes to append.

        Returns:
            int: Offset of the bytes from the start of the section.
        """
        offset = len(self.data)
        self.data += raw
        return offset

    def table(self, name, raw, count):
        """
        Append the elements of one table and record its range.

        Args:
            name (str): Table name as the engine spells it.
            raw (bytes): The table's bytes.
            count (int): Number of elements.
        """
        self.ranges[name] = TableRange(self.place(raw), count)


class FakeTables(object):
    """
    The part of `ProgramTables` that the object reader uses, over a section built in memory.
    """

    def __init__(self, builder, fixed):
        """
        Wrap a built section.

        Args:
            builder (SectionBuilder): The section, with its tables placed.
            fixed (Fixed): The fixed part of the program tables.
        """
        self.fixed = fixed
        self.section = bytes(builder.data)
        self.ranges = dict(builder.ranges)
        for name in TABLE_NAMES:
            self.ranges.setdefault(name, TableRange(0, 0))

    def count(self, name):
        """
        Number of elements of a table.

        Args:
            name (str): Table name as the engine spells it.

        Returns:
            int: The element count.
        """
        return self.ranges[name].count

    def at(self, table_offset, size):
        """
        Copy bytes at a table offset.

        Args:
            table_offset (int): Offset from the start of the section.
            size (int): Number of bytes.

        Returns:
            bytes: The bytes.
        """
        return self.section[table_offset:table_offset + size]


class FakeText(object):
    """
    The part of `ImageText` that the object reader uses.
    """

    def __init__(self, identifiers, strings):
        """
        Hold the identifier and string texts of a synthetic image.

        Args:
            identifiers (dict): Identifier number to text.
            strings (dict): String number to text.
        """
        self.identifiers_by_number = identifiers
        self.strings = strings

    def identifier_entries(self):
        """
        Every identifier, as a list.

        Returns:
            list: IdentifierEntry per identifier number.
        """
        return list(self.identifiers())

    def identifiers(self):
        """
        Read every identifier, as `ImageText.identifiers` does.

        Returns:
            generator: IdentifierEntry per identifier number, in order.
        """
        for number in sorted(self.identifiers_by_number):
            yield IdentifierEntry(number, 'Text', 0, self.identifiers_by_number[number])

    def string(self, number):
        """
        Read the text of a string number.

        Args:
            number (int): String number.

        Returns:
            str|None: The text.
        """
        return self.strings.get(number)


class FakeImage(object):
    """
    The part of `Image` that the object reader uses.
    """

    def __init__(self, format_version=6):
        """
        Name the format version of a synthetic image.

        Args:
            format_version (int): Format version number.
        """
        self.format_version = format_version


def build_scenario(builder=None, shapes=3, format_version=6):
    """
    Build a small image with a class, a record, an environment and every object table.

    Args:
        builder (SectionBuilder|None): Section to fill, a new one by default.
        shapes (int): Number of shapes the layouts table holds; the environment is the last one.
        format_version (int): Image format version, which picks the layout of the `LayoutData` records.

    Returns:
        tuple: The `ObjectTable` and the `FakeTables` behind it.
    """
    builder = builder or SectionBuilder()
    builder.place(pack_class(7, 2, 1, 1))
    class_layout = builder.place(pack_layout(KIND_INSTANCE, 0, 1, 32, format_version=format_version))
    builder.place(pack_method(3, 0, 9) + pack_method(4, 1, 11) + pack_method(5, 0, 12))
    builder.place(pack_field(6, 0, 0))
    record_layout = builder.place(pack_layout(0, 1, 2, 48, fields=3, format_version=format_version))
    builder.place(pack_field(1, 16, 0) + pack_field(2, 24, 4) + pack_field(7, 24, 0, FIELD_OUT_OF_LINE))
    environment_layout = builder.place(struct.pack('<B3sIIIIIi', 3, b'\0\0\0', 1, 3, 6, 24, 2, 0))
    builder.place(struct.pack('<II', 7 | 1 << 31, 8) + struct.pack('<II', NO_NUMBER, 16 | 4 << 24))

    builder.table('layouts', struct.pack('<IIII', 0, class_layout, record_layout, environment_layout), shapes + 1)
    builder.table('classes', struct.pack('<3I', 1, 0, class_layout), 3)
    builder.table('classMemberRows', struct.pack('<I', 4), 1)
    builder.table('classAccessors', struct.pack('<II', 11, 0), 1)
    shape_rows = {2: 1, 1: 0}
    cells = {
        (1, 1): (1 << 16 | 0 << 13 | 2, 0),
        (1, 2): (2 << 16 | 1 << 13 | 6, 1),
        (4, 3): (3 << 16 | 0 << 13 | 5, 0),
        (4, 4): (4 << 16 | 1 << 13 | 0, 0),
    }
    entries_size = max(row + identifier for row, identifier in cells) + 1
    displacement = [0, 0]
    for shape, row in shape_rows.items():
        displacement[2 - shape] = row
    table_words = list(displacement) + [0] * entries_size
    record_words = [0] * entries_size
    for (row, identifier), (entry, record) in cells.items():
        table_words[2 + row + identifier] = entry
        record_words[row + identifier] = record
    builder.table('fieldTable', struct.pack('<{}I'.format(len(table_words)), *table_words), len(table_words))
    builder.table('fieldRecordIndices', struct.pack('<{}H'.format(len(record_words)), *record_words), len(record_words))
    builder.table('allocationRows', pack_number24_pair(2, 0) + pack_number24_pair(1, 1), 2)
    builder.table('allocationForms', struct.pack('<HH3sBH', 0, 0, b'\0\0\0', 0, 2) + struct.pack('<HH3sBH', 0, 0, b'\0\0\0', 2, 3), 2)
    builder.table('constructedAllocations', pack_number24_pair(1, 7), 1)
    builder.table('layoutSets', layout_sets_raw(), 3)
    builder.table('shapeSetBits', shape_set_bits_raw(), 8)
    builder.table('parsedRecordNames', struct.pack('<2I', 1 << 2, 1), 2)
    builder.table('parsedRecordStarts', struct.pack('<4I', 0, NO_LISTED | 2, 0, 2), 4)
    builder.table('parsedRecordShapes', pack_number24(1) + pack_number24(2), 2)
    builder.table('propertyRuns', struct.pack('<8I', 3, 6, 8, 2, 1, 2, 1, 3), 8)
    builder.table('functionNames', pack_number24(5), 1)
    builder.table('functionNameGroups', struct.pack('<2I', 1 << 7, 0), 2)
    fixed = Fixed(
        number_of_shapes=shapes,
        first_environment_shape=3,
        number_of_layout_indices=1,
        number_of_field_table_rows=2,
        number_of_field_table_columns=8,
        closure_functions_first=100,
    )
    tables = FakeTables(builder, fixed)
    text = FakeText(
        {1: 'alpha', 2: 'beta', 3: 'greet', 4: 'size', 5: 'make', 6: 'registry', 7: 'gamma'},
        {5: 'Greeter', 6: 'Frame', 7: 'count'},
    )
    return ObjectTable(FakeImage(format_version), tables, text), tables


def pack_number24_pair(first, second):
    """
    Pack one row of two `Number24` values, as `allocationRows` and `constructedAllocations` do.

    Args:
        first (int): The first number.
        second (int): The second number.

    Returns:
        bytes: Six bytes.
    """
    return pack_number24(first) + pack_number24(second)


def layout_sets_raw():
    """
    Pack the rows of `layoutSets` for the scenario: a plain range, a narrow paged set and a hashed set.

    Returns:
        bytes: Three rows of sixteen bytes each.
    """
    plain = struct.pack('<IIII', 10, 5, NO_NUMBER, 0)
    narrow = struct.pack('<IIII', 70, 70, 1, 0)
    hashed = struct.pack('<IIII', 20, 16, 3 << 3 | 3, 0)
    return plain + narrow + hashed


def shape_set_bits_raw():
    """
    Pack the `shapeSetBits` words for the scenario.

    The narrow set starts at word 0: its page table bytes name words 1 and 2.
    The hashed set starts at word 3: a head with multiplier 2**28 and shift 28,
    then sixteen `u16` slots holding 3 and 9.

    Returns:
        bytes: Eight `u64` words.
    """
    head = (1 << 28) | (28 << 32)
    slots = [slot + 0xFFF0 for slot in range(16)]
    slots[3] = 3
    slots[9] = 9
    return struct.pack('<3Q', 0x0201, 0x21, 0x2) + struct.pack('<Q', head) + struct.pack('<16H', *slots)


class ObjectTableSyntheticTest(unittest.TestCase):
    """
    Object reading over a small synthetic image, which runs on any machine.
    """

    def setUp(self):
        """
        Build the scenario for one test.
        """
        self.objects, self.tables = build_scenario()

    def test_layout_names_kinds_and_field_offsets(self):
        """
        A record layout yields its fields in layout order with their offsets and representations.
        """
        layout = self.objects.layout(2)
        self.assertEqual(layout.kind, 'Record')
        self.assertEqual(layout.size, 48)
        self.assertEqual([(field.name, field.offset, field.representation) for field in layout.fields], [
            ('alpha', 16, 'JSValue'),
            ('beta', 24, 'Int32'),
            ('gamma', 24, 'JSValue'),
        ])
        self.assertIsNone(self.objects.layout(0))
        self.assertIsNone(self.objects.layout(4))

    def test_field_name_skips_out_of_line_fields_unless_asked(self):
        """
        An inline offset names the inline field, and an out-of-line offset names only out-of-line fields.
        """
        self.assertEqual(self.objects.field_name(2, 16), 'alpha')
        self.assertEqual(self.objects.field_name(2, 24), 'beta')
        self.assertEqual(self.objects.field_name(2, 24, out_of_line=True), 'gamma')
        self.assertIsNone(self.objects.field_name(2, 32))
        self.assertIsNone(self.objects.field_name(1, 16))

    def test_field_table_finds_a_field_by_shape_and_identifier(self):
        """
        The field matrix returns the form, operand and layout index that the row and column name.
        """
        alpha = self.objects.field_entry(2, 1)
        beta = self.objects.field_entry(2, 2)
        self.assertEqual((alpha.form, alpha.operand, alpha.index), ('InlineValue', 2, 0))
        self.assertEqual((beta.form, beta.operand, beta.index), ('InlineInt32', 6, 1))
        self.assertIsNone(self.objects.field_entry(2, 3))
        self.assertIsNone(self.objects.field_entry(1, 1))

    def test_environment_shapes_name_their_captured_variables(self):
        """
        An environment shape holds captured variables, named by their string numbers when those are recorded.
        """
        self.assertTrue(self.objects.is_environment(3))
        self.assertFalse(self.objects.is_environment(2))
        environment = self.objects.layout(3)
        self.assertEqual(environment.kind, 'Environment')
        self.assertEqual(environment.name, 'Frame')
        self.assertEqual([(field.name, field.offset, field.representation, field.flags) for field in environment.fields], [
            ('count', 8, 'JSValue', 1),
            (None, 16, 'Int32', 0),
        ])
        self.assertEqual(self.objects.field_name(3, 8), 'count')
        self.assertIsNone(self.objects.field_name(3, 16))

    def test_class_records_give_name_members_and_instances(self):
        """
        A class reads its name from its constructor, its members from its method records and its instance shapes from the layouts.
        """
        classes = self.objects.classes
        self.assertEqual(len(classes), 1)
        greeter = classes[0]
        self.assertEqual(greeter.index, 0)
        self.assertEqual(greeter.name, 'Greeter')
        self.assertEqual(greeter.constructor_function, 7)
        self.assertIsNone(greeter.prototype_shape)
        self.assertEqual(greeter.instance_shapes, (1,))
        self.assertIsNone(greeter.parent)
        self.assertEqual([(member.name, member.side, member.kind, member.function) for member in greeter.members], [
            ('greet', 'Prototype', 'Method', 9),
            ('size', 'Prototype', 'Getter', 11),
            ('make', 'Static', 'Method', 12),
            ('registry', 'Static', 'Field', None),
        ])
        self.assertEqual(greeter.members[3].offset, 0)

    def test_class_rows_give_methods_and_accessors(self):
        """
        A class row in the field table yields a method's closure cell and an accessor's getter cell.
        """
        method = self.objects.class_row_member(0, 3)
        accessor = self.objects.class_row_member(0, 4)
        self.assertEqual((method.name, method.form, method.number), ('greet', 'Method', 5))
        self.assertEqual((accessor.name, accessor.form, accessor.number), ('size', 'Accessor', 0))
        self.assertEqual((accessor.getter, accessor.setter), (11, None))
        self.assertIsNone(self.objects.class_row_member(0, 5))

    def test_allocation_rows_resolve_to_layouts_and_constructors(self):
        """
        An allocation row gives its shape, its size and, for a constructed row, its constructor.
        """
        plain = self.objects.allocation_record(0)
        constructed = self.objects.allocation_record(1)
        self.assertEqual((plain.shape, plain.size, plain.is_constructed, plain.constructor), (2, 16, False, None))
        self.assertEqual((constructed.shape, constructed.size, constructed.is_constructed, constructed.constructor), (1, 24, True, 7))
        self.assertEqual(self.objects.allocation(0).kind, 'Record')
        self.assertEqual(self.objects.allocation(1).kind, 'Instance')
        self.assertIsNone(self.objects.allocation_record(2))
        self.assertIsNone(self.objects.allocation(2))

    def test_layout_sets_test_plain_narrow_and_hashed_bit_sets(self):
        """
        A plain range, a narrow paged set and a hashed set each accept the shapes their bits name.
        """
        self.assertEqual(self.objects.shape_set_members(0), [6, 7, 8, 9, 10])
        self.assertEqual(self.objects.shape_set_members(1), [5, 65, 70])
        self.assertTrue(self.objects.shape_set_contains(2, 11))
        self.assertTrue(self.objects.shape_set_contains(2, 17))
        self.assertFalse(self.objects.shape_set_contains(2, 16))
        self.assertFalse(self.objects.shape_set_contains(2, 25))
        self.assertEqual(self.objects.shape_set_members(2), [11, 17])

    def test_parsed_records_and_property_runs(self):
        """
        Parsed record shapes are listed under their field's identifier, and property runs name their keys.
        """
        self.assertEqual(self.objects.parsed_record_shapes(2), [1, 2])
        self.assertEqual(self.objects.parsed_record_shapes(1), [])
        self.assertEqual(self.objects.property_runs(), [('alpha', 'beta'), ('greet',)])

    def test_function_names_and_identifier_lookups(self):
        """
        A function's recorded name and the identifiers that spell a text are both found.
        """
        self.assertEqual(self.objects.function_name(7), 'Greeter')
        self.assertIsNone(self.objects.function_name(8))
        self.assertEqual(self.objects.identifier_text(3), 'greet')
        self.assertEqual(self.objects.identifier_numbers('beta'), [2])
        self.assertEqual(self.objects.identifier_numbers('nothing'), [])

    def test_instance_shapes_of_a_class_are_its_layouts(self):
        """
        Instance shapes of a class are the instance layouts with its index.
        """
        self.assertEqual(self.objects.instance_shapes_of(0), [1])
        self.assertEqual(self.objects.instance_shapes_of(5), [])

    def test_a_layouts_table_without_an_entry_per_shape_is_refused(self):
        """
        Opening object tables for an image whose layouts table is short raises an error.
        """
        builder = SectionBuilder()
        builder.table('layouts', struct.pack('<I', 0), 1)
        fixed = Fixed(2, 3, 1, 2, 8, 100)
        tables = FakeTables(builder, fixed)
        text = FakeText({}, {})
        with self.assertRaises(ImageError):
            ObjectTable(FakeImage(), tables, text)

    def test_an_unknown_format_version_is_refused(self):
        """
        Object tables of a format without a reader are refused before any table is read.
        """
        builder = SectionBuilder()
        fixed = Fixed(0, 1, 0, 0, 0, 0)
        tables = FakeTables(builder, fixed)
        with self.assertRaises(ImageError):
            ObjectTable(FakeImage(format_version=5), tables, FakeText({}, {}))

    def test_reading_past_the_end_of_a_table_raises_an_index_error(self):
        """
        Reading an element past the count of its table raises an index error instead of inventing one.
        """
        with self.assertRaises(IndexError):
            self.objects.allocation_rows.raw(9)



class ObjectTableFormatEightTest(ObjectTableSyntheticTest):
    """
    The synthetic scenario again, with the 28 byte `LayoutData` records of format 8.
    """

    def setUp(self):
        """
        Build the scenario of format 8 for one test.
        """
        self.objects, self.tables = build_scenario(format_version=8)


class LayoutRecordTests(unittest.TestCase):
    """
    The head of a `LayoutData` record in each format.
    """

    def test_each_format_reads_its_own_layout_of_the_record(self):
        """
        Format 8 keeps size and key order count as u16s in front of the field counts.
        """
        self.assertEqual(LAYOUT_RECORD_SIZES, {6: 32, 8: 28})
        for version in (6, 8):
            raw = pack_layout(
                KIND_INSTANCE | 1 << 4, 5, 9, 40, fields=3, operands=2, orders=4, orders_offset=0x1234,
                format_version=version,
            )
            self.assertEqual(len(raw), LAYOUT_RECORD_SIZES[version])
            header = decode_layout_header(raw, version)
            self.assertEqual(header.kind, KIND_INSTANCE)
            self.assertTrue(header.is_derived)
            self.assertEqual((header.index, header.shape, header.size), (5, 9, 40))
            self.assertEqual((header.number_of_fields, header.number_of_field_operands), (3, 2))
            self.assertEqual((header.number_of_orders, header.orders_offset), (4, 0x1234))

    def test_a_record_of_format_8_read_as_format_6_goes_wrong(self):
        """
        The two layouts differ, so the reader must pick the one of the image's format.
        """
        raw = pack_layout(0, 1, 2, 48, fields=3, orders=1, format_version=8) + bytes(4)
        header = decode_layout_header(raw, 6)
        self.assertNotEqual((header.size, header.number_of_fields), (48, 3))

@unittest.skipUnless(CLAUDE_EXECUTABLE.exists(), 'claude.exe is not installed')
class ObjectTableRealBinaryTest(unittest.TestCase):
    """
    Object reading over the image of the user's Claude Code executable.
    """

    @classmethod
    def setUpClass(cls):
        """
        Open the image of the executable once for every test.
        """
        import mmap
        handle = open(CLAUDE_EXECUTABLE, 'rb')
        cls.handle = handle
        cls.data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        cls.image = bunaot.Image(cls.data, location.offset)
        cls.tables = ProgramTables(cls.image)
        cls.text = bunaot.ImageText(cls.image)
        cls.objects = ObjectTable(cls.image, cls.tables, cls.text)

    @classmethod
    def tearDownClass(cls):
        """
        Release the image of the executable.
        """
        cls.data.close()
        cls.handle.close()

    def test_the_shape_counts_match_the_build(self):
        """
        The layouts table holds one entry per shape, and the first environment shape is where the README says.
        """
        self.assertEqual(self.tables.fixed.number_of_shapes, 72906)
        self.assertEqual(self.tables.fixed.first_environment_shape, 67817)
        self.assertEqual(self.tables.count('layouts'), 72907)
        self.assertEqual(self.objects.number_of_shapes, 72906)

    def test_every_shape_decodes_into_a_known_kind(self):
        """
        Every shape with a record decodes, and each kind is one the engine defines.
        """
        kinds = collections.Counter()
        started = time.time()
        for shape in range(1, self.objects.number_of_shapes + 1):
            layout = self.objects.layout(shape)
            self.assertIsNotNone(layout, 'shape {} has no layout'.format(shape))
            kinds[layout.kind] += 1
        self.assertLess(time.time() - started, 20)
        self.assertEqual(sum(kinds.values()), 72906)
        self.assertLessEqual(set(kinds), set(LAYOUT_KINDS))
        self.assertEqual(kinds['Environment'] + kinds['Closure'] + kinds['CoroutineFrame'], 5090)

    def test_named_layouts_carry_real_property_names(self):
        """
        Object layouts name real properties, and a sample of names covers common keys.
        """
        names = set()
        for shape in range(1, self.objects.first_environment_shape):
            layout = self.objects.layout(shape)
            names.update(field.name for field in layout.fields if field.name)
        self.assertIn('type', names)
        self.assertIn('message', names)
        self.assertIn('content', names)
        self.assertIn('role', names)

    def test_field_names_round_trip_through_their_offsets(self):
        """
        Each inline data field of a sampled shape is found again at its offset.
        """
        checked = 0
        for shape in range(1, self.objects.first_environment_shape, 97):
            layout = self.objects.layout(shape)
            for field in layout.fields:
                if field.name is None or field.flags & (FIELD_OUT_OF_LINE | FIELD_ACCESSOR):
                    continue
                checked += 1
                self.assertEqual(self.objects.field_name(shape, field.offset), field.name)
        self.assertGreater(checked, 100)

    def test_the_field_table_agrees_with_the_layouts(self):
        """
        The field table gives the same layout index for every named field inside its columns.
        """
        columns = self.tables.fixed.number_of_field_table_columns
        for shape in range(1, self.objects.first_environment_shape, 53):
            layout = self.objects.layout(shape)
            for field in layout.fields:
                if field.identifier is None or field.identifier >= columns:
                    continue
                entry = self.objects.field_entry(shape, field.identifier)
                self.assertIsNotNone(entry)
                self.assertEqual(entry.index, field.index)

    def test_classes_are_named_and_their_members_are_rows(self):
        """
        The image has the class records the layout tables promise, several named, and their prototype methods appear in class rows.
        """
        classes = self.objects.classes
        self.assertEqual(len(classes), 3566)
        named = [cls for cls in classes if cls.name]
        self.assertGreater(len(named), 200)
        for cls in named[:30]:
            for member in cls.members:
                if member.identifier is None or member.side != 'Prototype':
                    continue
                row = self.objects.class_row_member(cls.index, member.identifier)
                if row is None:
                    continue
                expected = 'Accessor' if member.kind in ('Getter', 'Setter') else 'Method'
                self.assertEqual(row.form, expected)

    def test_allocation_rows_cover_every_row(self):
        """
        Every allocation row names a shape with a layout, and every constructed row has a constructor.
        """
        rows = len(self.objects.allocation_rows)
        self.assertEqual(rows, 77049)
        for row in range(rows):
            record = self.objects.allocation_record(row)
            self.assertIsNotNone(self.objects.layout(record.shape))
            if record.is_constructed:
                self.assertIsNotNone(record.constructor)


if __name__ == '__main__':
    unittest.main()
