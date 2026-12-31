"""
Object layouts, shapes, fields and classes of a Bun ahead-of-time image.

The compiler gives each object layout a shape number. An object keeps the
negated shape in its header, and compiled code reads a field at the fixed
offset that its layout gives. `ObjectTable` maps a shape and an offset back
to the property name, lists the classes with their members, and resolves the
allocation rows that allocation stubs use. Records are decoded on first use,
as `object/AOTProgramTables.h` and `image/AOTLayoutTables.cpp` lay them out.
"""

import collections

from .errors import ImageError
from .layout import SUPPORTED_FORMAT_VERSIONS
from .number_tables import AscendingNumberTable, SparseNumberTable, popcount
from .objects_layouts import ClassMember, Field, Layout, LayoutReader
from .objects_records import (
    class_row_number,
    decode_accessor,
    decode_allocation_form,
    decode_allocation_row,
    decode_constructed_allocation,
    decode_layout_header,
    decode_table_field,
    name_of,
    number24,
)
from .objects_schema import (
    CLASS_ROW_FORMS,
    FIELD_ACCESSOR,
    FIELD_OUT_OF_LINE,
    FIELD_TABLE_FORM_SHIFT,
    KIND_INSTANCE,
    LAYOUT_RECORD_SIZES,
    NO_CLASS_ROW,
)
from .objects_tables import ClassIndex, FieldMatrix, ShapeSets, TableView

__all__ = [
    'Allocation',
    'ClassInfo',
    'ClassMember',
    'ClassRowMember',
    'Field',
    'Layout',
    'ObjectTable',
]

ClassInfo = collections.namedtuple('ClassInfo', [
    'index',
    'name',
    'constructor_function',
    'prototype_shape',
    'instance_shapes',
    'members',
    'parent',
])
Allocation = collections.namedtuple('Allocation', [
    'row',
    'shape',
    'size',
    'order_word',
    'is_born_unfinished',
    'is_constructed',
    'constructor',
])
ClassRowMember = collections.namedtuple('ClassRowMember', ['name', 'identifier', 'form', 'number', 'getter', 'setter'])


class ObjectTable(object):
    """
    The object layouts, shapes, fields, classes and allocation rows of one image.
    """

    def __init__(self, image, program_tables, image_text):
        """
        Open the object tables of an image.

        Args:
            image (Image): The image whose tables to read.
            program_tables (ProgramTables): The program tables of the image.
            image_text (ImageText): The string tables of the image, which name the identifiers and strings.

        Raises:
            ImageError: When the format version has no object reader, or the layouts table lacks an entry per shape.
        """
        if image.format_version not in SUPPORTED_FORMAT_VERSIONS:
            raise ImageError('objects of format {} are not read'.format(image.format_version))
        fixed = program_tables.fixed
        self.tables = program_tables
        self.text = image_text
        self.number_of_shapes = fixed.number_of_shapes
        self.first_environment_shape = fixed.first_environment_shape
        self.layouts = TableView(program_tables, 'layouts', '<I')
        if len(self.layouts) != self.number_of_shapes + 1:
            raise ImageError('the layouts table has {} entries for {} shapes'.format(len(self.layouts), self.number_of_shapes))
        self.format_version = image.format_version
        self.reader = LayoutReader(
            program_tables, self.first_environment_shape, self.identifier_text, self.string_text, image.format_version,
        )
        self.class_index = ClassIndex(program_tables, fixed.number_of_layout_indices)
        self.field_matrix = FieldMatrix(program_tables, fixed.number_of_field_table_rows, fixed.number_of_field_table_columns)
        self.shape_sets = ShapeSets(program_tables)
        self.allocation_rows = TableView(program_tables, 'allocationRows', '<3s3s')
        self.allocation_forms = TableView(program_tables, 'allocationForms', '<HH3sBH')
        self.constructed_allocations = TableView(program_tables, 'constructedAllocations', '<3s3s')
        self.class_member_rows = TableView(program_tables, 'classMemberRows', '<I')
        self.class_accessors = TableView(program_tables, 'classAccessors', '<II')
        self.parsed_record_names = TableView(program_tables, 'parsedRecordNames', '<I')
        self.parsed_record_starts = TableView(program_tables, 'parsedRecordStarts', '<I')
        self.parsed_shape_words = TableView(program_tables, 'parsedRecordShapes', '<3s')
        self.run_words = TableView(program_tables, 'propertyRuns', '<I')
        self.function_names = TableView(program_tables, 'functionNames', '<3s')
        self.function_name_groups = TableView(program_tables, 'functionNameGroups', '<I')
        self.source_functions = TableView(program_tables, 'sourceFunctions', '<I')
        self.closure_functions_first = fixed.closure_functions_first
        self.layout_cache = {}
        self.field_name_cache = {}
        self.identifier_cache = None
        self.identifier_numbers_cache = None
        self.class_cache = None
        self.instance_shape_cache = None

    def identifier_text(self, identifier):
        """
        Read the text of an identifier number.

        Args:
            identifier (int): Identifier number, as a field or a method names it.

        Returns:
            str|None: The text, or None for an identifier without text, such as a symbol.
        """
        return self.identifier_texts().get(identifier)

    def identifier_texts(self):
        """
        Read the texts of every identifier, keyed by identifier number.

        Returns:
            dict: Identifier number to text, None for an identifier without text.
        """
        if self.identifier_cache is None:
            self.identifier_cache = {entry.number: entry.text for entry in self.text.identifier_entries()}
        return self.identifier_cache

    def identifier_numbers(self, text):
        """
        List the identifier numbers that spell a text.

        Args:
            text (str): The name to find.

        Returns:
            list: Identifier numbers in ascending order, usually one.
        """
        if self.identifier_numbers_cache is None:
            numbers = collections.defaultdict(list)
            for number, value in sorted(self.identifier_texts().items()):
                if value is not None:
                    numbers[value].append(number)
            self.identifier_numbers_cache = numbers
        return list(self.identifier_numbers_cache.get(text, []))

    def string_text(self, number):
        """
        Read the text of a string number.

        Args:
            number (int): String number, 0 for no text.

        Returns:
            str|None: The text, or None when the number names no text.
        """
        if not number:
            return None
        return self.text.string(number)

    def layout(self, shape):
        """
        Find the layout of a shape.

        Args:
            shape (int): Shape number.

        Returns:
            Layout|None: The object layout or environment of the shape, or None for a shape without one.
        """
        if shape not in self.layout_cache:
            offset = self.layouts[shape] if 0 < shape <= self.number_of_shapes else 0
            self.layout_cache[shape] = self.reader.decode_record(offset, shape) if offset else None
        return self.layout_cache[shape]

    def is_environment(self, shape):
        """
        Test whether a shape is a closure environment, whose fields are captured variables.

        Args:
            shape (int): Shape number.

        Returns:
            bool: True for a shape from `firstEnvironmentShape` on that has a record.
        """
        return self.first_environment_shape <= shape <= self.number_of_shapes and self.layout(shape) is not None

    def field_name(self, shape, offset, out_of_line=False):
        """
        Find the property name stored at an offset of an object of a shape.

        Args:
            shape (int): Shape number of the object, from its negated shape word.
            offset (int): Offset of the field from the start of the object.
            out_of_line (bool): True for an offset into the extension of the object.

        Returns:
            str|None: The name, or None when no named data field lies at the offset.
        """
        if shape not in self.field_name_cache:
            names = {}
            layout = self.layout(shape)
            for field in (layout.fields if layout is not None else ()):
                if field.name is None or field.flags & FIELD_ACCESSOR:
                    continue
                names.setdefault((field.offset, bool(field.flags & FIELD_OUT_OF_LINE)), field.name)
            self.field_name_cache[shape] = names
        return self.field_name_cache[shape].get((offset, bool(out_of_line)))

    def field_entry(self, shape, identifier):
        """
        Look up a field of a shape in the field table, the way compiled code finds it.

        Args:
            shape (int): Shape number.
            identifier (int): Identifier number of the field's name.

        Returns:
            TableField|None: The form, operand and layout index of the field, or None when the shape has no such field.
        """
        found = self.field_matrix.entry(self.field_matrix.row_of_shape(shape), identifier)
        if found is None:
            return None
        return decode_table_field(*found)

    def class_row_member(self, class_index, identifier):
        """
        Look up a member of a class in its row of the field table.

        Args:
            class_index (int): Layout index of the class.
            identifier (int): Identifier number of the member's name.

        Returns:
            ClassRowMember|None: The member with its form, its number and, for an accessor, its getter and setter cells.
        """
        rank = self.class_index.rank(class_index)
        if rank is None:
            return None
        row = self.class_member_rows[rank]
        if row == NO_CLASS_ROW:
            return None
        found = self.field_matrix.entry(row, identifier)
        if found is None:
            return None
        entry, upper = found
        number = class_row_number(entry, upper)
        name = self.identifier_text(identifier)
        form = name_of(CLASS_ROW_FORMS, entry >> FIELD_TABLE_FORM_SHIFT & 0x7)
        if form == 'Accessor':
            accessor = decode_accessor(self.class_accessors.raw(number))
            return ClassRowMember(name, identifier, form, number, accessor.getter, accessor.setter)
        return ClassRowMember(name, identifier, form, number, None, None)

    def allocation_record(self, row):
        """
        Read an allocation row, which an allocation stub names by number.

        Args:
            row (int): Row number of `allocationRows`.

        Returns:
            Allocation|None: The shape, size and bits of the allocation, or None past the table.
        """
        if not 0 <= row < len(self.allocation_rows):
            return None
        allocation_row = decode_allocation_row(self.allocation_rows.raw(row))
        form = decode_allocation_form(self.allocation_forms.raw(allocation_row.form))
        return Allocation(
            row=row,
            shape=allocation_row.shape,
            size=form.size,
            order_word=form.order_word,
            is_born_unfinished=form.is_born_unfinished,
            is_constructed=form.is_constructed,
            constructor=self.constructor_of_allocation(row) if form.is_constructed else None,
        )

    def constructor_of_allocation(self, row):
        """
        Find the constructor that an allocation row is built for.

        Args:
            row (int): Row number of `allocationRows`.

        Returns:
            int|None: The entrypoint function of the constructor, or None.
        """
        low = 0
        high = len(self.constructed_allocations)
        while low < high:
            middle = (low + high) // 2
            if decode_constructed_allocation(self.constructed_allocations.raw(middle)).allocation < row:
                low = middle + 1
            else:
                high = middle
        if low < len(self.constructed_allocations):
            entry = decode_constructed_allocation(self.constructed_allocations.raw(low))
            if entry.allocation == row:
                return entry.constructor
        return None

    def allocation(self, row):
        """
        Find the layout of the object that an allocation row creates.

        Args:
            row (int): Row number of `allocationRows`.

        Returns:
            Layout|None: The layout of the row's shape, or None for a row without a shape.
        """
        record = self.allocation_record(row)
        if record is None or not record.shape:
            return None
        return self.layout(record.shape)

    def shape_set(self, index):
        """
        Read a layout set, which names the shapes that a type test accepts.

        Args:
            index (int): Row of `layoutSets`.

        Returns:
            ShapeTest: The last shape, the count of shapes in its range and the bit set location.
        """
        return self.shape_sets.test(index)

    def shape_set_contains(self, index, shape):
        """
        Test whether a shape passes a layout set.

        Args:
            index (int): Row of `layoutSets`.
            shape (int): Shape number.

        Returns:
            bool: True when the layout set accepts the shape.
        """
        return self.shape_sets.contains(index, shape)

    def shape_set_members(self, index):
        """
        List the shapes that a layout set accepts.

        Args:
            index (int): Row of `layoutSets`.

        Returns:
            list: Shape numbers in ascending order.
        """
        return self.shape_sets.members(index)

    def parsed_record_shapes(self, identifier):
        """
        List the shapes that `JSON.parse` can build for a record with a field of a name.

        Args:
            identifier (int): Identifier number of the field's name.

        Returns:
            list: Shape numbers, ordered by field count, then shape number.
        """
        names = SparseNumberTable(self.parsed_record_names)
        if not 0 <= identifier < len(names):
            return []
        place = names.at(identifier)
        if not place:
            return []
        starts = AscendingNumberTable(self.parsed_record_starts)
        first = starts.at(place - 1)
        end = starts.at(place)
        return [number24(self.parsed_shape_words.raw(position)) for position in range(first, end)]

    def property_runs(self):
        """
        Read the runs of names that operations take together, such as the rest properties of a pattern.

        Returns:
            list: One tuple of names per run. Compiled code numbers the runs from 1, so run `n` is entry `n - 1`.
        """
        if not len(self.run_words):
            return []
        runs = []
        for run in range(self.run_words[0] - 1):
            start = self.run_words[run]
            count = self.run_words[start] & 0xFFFF
            runs.append(tuple(self.identifier_text(self.run_words[start + 1 + position]) for position in range(count)))
        return runs

    def function_name(self, function):
        """
        Find the name that the program recorded for a function.

        Args:
            function (int): Function number, such as a class's constructor entrypoint.

        Returns:
            str|None: The name, or None when the image records none.
        """
        source = function
        if len(self.source_functions) and function >= self.closure_functions_first:
            source = AscendingNumberTable(self.source_functions).at(function - self.closure_functions_first)
        group = source // 32 * 2
        if group + 1 >= len(self.function_name_groups):
            return None
        bits = self.function_name_groups[group]
        if not bits >> source % 32 & 1:
            return None
        place = self.function_name_groups[group + 1] + popcount(bits & ((1 << source % 32) - 1))
        return self.string_text(number24(self.function_names.raw(place)))

    def shape_of_record(self, offset):
        """
        Read the shape stored in the record at a table offset.

        Args:
            offset (int): Table offset of a `LayoutData` or `EnvironmentData` record.

        Returns:
            int: The shape number, 0 for a class without instances.
        """
        return int.from_bytes(self.tables.at(offset + 8, 4), 'little')

    def instance_shapes_of(self, class_index):
        """
        List the shapes whose instances belong to a class.

        Args:
            class_index (int): Layout index of the class.

        Returns:
            list: Shape numbers in ascending order.
        """
        if self.instance_shape_cache is None:
            self.instance_shape_cache = collections.defaultdict(list)
            for shape in range(1, min(self.first_environment_shape, self.number_of_shapes + 1)):
                offset = self.layouts[shape]
                if not offset:
                    continue
                record = self.tables.at(offset, LAYOUT_RECORD_SIZES[self.format_version])
                header = decode_layout_header(record, self.format_version)
                if header.kind == KIND_INSTANCE:
                    self.instance_shape_cache[header.index].append(shape)
        return list(self.instance_shape_cache.get(class_index, []))

    def class_info(self, index):
        """
        Read the class of a layout index.

        Args:
            index (int): Layout index that has a class record.

        Returns:
            ClassInfo|None: The class, or None when the layout is not a class.
        """
        offset = self.class_index.offset(index)
        if offset is None:
            return None
        layout = self.reader.decode_object(offset, self.shape_of_record(offset))
        constructor = layout.constructor
        return ClassInfo(
            index=index,
            name=self.function_name(constructor) if constructor is not None else None,
            constructor_function=constructor,
            prototype_shape=None,
            instance_shapes=tuple(self.instance_shapes_of(index)),
            members=layout.members,
            parent=layout.parent,
        )

    @property
    def classes(self):
        """
        Read every class of the image, in layout index order.

        Returns:
            list: One `ClassInfo` per class record.
        """
        if self.class_cache is None:
            self.class_cache = [self.class_info(index) for index in self.class_index.indices()]
        return self.class_cache
