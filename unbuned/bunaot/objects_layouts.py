"""
Object layouts and closure environments of a Bun ahead-of-time image.

A `LayoutData` record holds the kind, the fields and the key orders of one
object shape, followed in front of it by the class data of a class. An
`EnvironmentData` record holds the captured variables of a closure
environment, which the image names only when it is not obfuscated. Both are
read from the program tables as `object/AOTLayoutData.h` lays them out.
"""

import collections

from .objects_records import (
    decode_class_header,
    decode_environment_header,
    decode_field,
    decode_key_order,
    decode_layout_header,
    decode_method,
    decode_variable,
    layout_kind_name,
    method_kind_name,
    representation_name,
)
from .objects_schema import (
    CLASS_RECORD_SIZE,
    CLASS_SIDES,
    ENVIRONMENT_MODULE_VARIABLE,
    ENVIRONMENT_RECORD_SIZE,
    EXTENSION_RECORD_SIZE,
    EXTRA_PROPERTIES_SLOT_SIZE,
    FIELD_RECORD_SIZE,
    KIND_INSTANCE,
    LAYOUT_RECORD_SIZES,
    METHOD_RECORD_SIZE,
    NO_BASE,
    NO_FUNCTION,
    VARIABLE_RECORD_SIZE,
    WORD_SIZE,
)

Layout = collections.namedtuple('Layout', [
    'shape',
    'kind',
    'index',
    'class_index',
    'prototype',
    'parent',
    'expected_parent',
    'constructor',
    'size',
    'name',
    'fields',
    'key_orders',
    'members',
])
Field = collections.namedtuple('Field', ['name', 'offset', 'representation', 'flags', 'identifier', 'index'])
ClassMember = collections.namedtuple('ClassMember', ['name', 'identifier', 'side', 'kind', 'function', 'offset', 'flags'])


class LayoutReader(object):
    """
    Decodes the object layouts and environments that a shape names.
    """

    def __init__(self, tables, first_environment_shape, identifier_text, string_text, format_version):
        """
        Bind the reader to the program tables and the name lookups of an image.

        Args:
            tables (ProgramTables): The program tables that hold the layouts.
            first_environment_shape (int): The first shape that names an environment rather than an object layout.
            identifier_text (callable): Maps an identifier number to its text, or None.
            string_text (callable): Maps a string number to its text, or None.
            format_version (int): Image format version, which picks the layout of a `LayoutData` record.
        """
        self.tables = tables
        self.format_version = format_version
        self.layout_record_size = LAYOUT_RECORD_SIZES[format_version]
        self.first_environment_shape = first_environment_shape
        self.identifier_text = identifier_text
        self.string_text = string_text

    def decode_record(self, offset, shape):
        """
        Decode the record that a table offset names: an object layout or an environment.

        Args:
            offset (int): Table offset of the `LayoutData` or `EnvironmentData` record.
            shape (int): Shape number of the record, which picks between the two forms.

        Returns:
            Layout: The decoded record.
        """
        if shape >= self.first_environment_shape:
            return self.decode_environment(offset, shape)
        return self.decode_object(offset, shape)

    def decode_object(self, offset, shape):
        """
        Decode an object layout, with its fields, key orders and class members.

        Args:
            offset (int): Table offset of the `LayoutData` record.
            shape (int): Shape number of the record.

        Returns:
            Layout: The layout, with class data when its kind is an instance.
        """
        header = decode_layout_header(self.tables.at(offset, self.layout_record_size), self.format_version)
        is_class = header.kind == KIND_INSTANCE
        class_header = None
        if is_class:
            prefix = (EXTENSION_RECORD_SIZE if header.has_extension else 0) + (EXTRA_PROPERTIES_SLOT_SIZE if header.has_extra_properties else 0)
            class_header = decode_class_header(self.tables.at(offset - prefix - CLASS_RECORD_SIZE, CLASS_RECORD_SIZE))
        fields = self.decode_fields(offset + self.layout_record_size, header.number_of_fields)
        operands_size = WORD_SIZE * header.number_of_field_operands
        members_at = offset + self.layout_record_size + FIELD_RECORD_SIZE * header.number_of_fields + operands_size
        members = self.decode_members(members_at, class_header)
        key_orders = self.decode_key_orders(header.orders_offset, header.number_of_orders)
        parent = expected_parent = constructor = None
        if class_header is not None:
            parent = None if class_header.base == NO_BASE else class_header.base
            expected_parent = None if class_header.expected_base == NO_BASE else class_header.expected_base
            constructor = None if class_header.constructor == NO_FUNCTION else class_header.constructor
        return Layout(
            shape=shape,
            kind=layout_kind_name(header.kind),
            index=header.index,
            class_index=header.index if is_class else None,
            prototype=header.index if is_class else None,
            parent=parent,
            expected_parent=expected_parent,
            constructor=constructor,
            size=header.size,
            name=None,
            fields=fields,
            key_orders=key_orders,
            members=members,
        )

    def decode_fields(self, start, count):
        """
        Decode the fields of an object layout.

        Args:
            start (int): Table offset of the first `FieldData` record.
            count (int): Number of fields.

        Returns:
            tuple: `Field` per record, in layout order, so that a field's position is its index in the layout.
        """
        raw = self.tables.at(start, FIELD_RECORD_SIZE * count)
        fields = []
        for position in range(count):
            record = decode_field(raw[position * FIELD_RECORD_SIZE:(position + 1) * FIELD_RECORD_SIZE])
            fields.append(Field(
                name=self.identifier_text(record.identifier) if record.identifier else None,
                offset=record.offset,
                representation=representation_name(record.representation),
                flags=record.flags,
                identifier=record.identifier or None,
                index=position,
            ))
        return tuple(fields)

    def decode_members(self, start, class_header):
        """
        Decode the methods and static fields that follow the fields of a class layout.

        Args:
            start (int): Table offset of the first method record.
            class_header (ClassHeader|None): The class data, or None for an object that is not a class.

        Returns:
            tuple: `ClassMember` per method, prototype methods first, then static methods, then static fields.
        """
        if class_header is None:
            return ()
        methods = class_header.number_of_methods
        static_methods = class_header.number_of_static_methods
        static_fields = class_header.number_of_static_fields
        method_raw = self.tables.at(start, METHOD_RECORD_SIZE * (methods + static_methods))
        members = []
        for position in range(methods + static_methods):
            record = decode_method(method_raw[position * METHOD_RECORD_SIZE:(position + 1) * METHOD_RECORD_SIZE])
            members.append(ClassMember(
                name=self.identifier_text(record.identifier) if record.identifier else None,
                identifier=record.identifier or None,
                side=CLASS_SIDES[0] if position < methods else CLASS_SIDES[1],
                kind=method_kind_name(record.kind),
                function=None if record.function == NO_FUNCTION else record.function,
                offset=None,
                flags=record.flags,
            ))
        field_raw = self.tables.at(start + METHOD_RECORD_SIZE * (methods + static_methods), FIELD_RECORD_SIZE * static_fields)
        for position in range(static_fields):
            record = decode_field(field_raw[position * FIELD_RECORD_SIZE:(position + 1) * FIELD_RECORD_SIZE])
            members.append(ClassMember(
                name=self.identifier_text(record.identifier) if record.identifier else None,
                identifier=record.identifier or None,
                side=CLASS_SIDES[1],
                kind='Field',
                function=None,
                offset=record.offset,
                flags=record.flags,
            ))
        return tuple(members)

    def decode_key_orders(self, orders_offset, count):
        """
        Read the key orders of a layout: the field indices in the order that its keys enumerate.

        Args:
            orders_offset (int): Table offset of the list of offsets to the key orders.
            count (int): Number of key orders.

        Returns:
            tuple: One tuple of field indices per key order.
        """
        if not count:
            return ()
        offsets = self.tables.at(orders_offset, WORD_SIZE * count)
        orders = []
        for position in range(count):
            start = int.from_bytes(offsets[position * WORD_SIZE:(position + 1) * WORD_SIZE], 'little')
            length = int.from_bytes(self.tables.at(start, 2), 'little')
            orders.append(decode_key_order(self.tables.at(start, 2 + 2 * length)))
        return tuple(orders)

    def decode_environment(self, offset, shape):
        """
        Decode a closure environment: its captured variables are its fields.

        Args:
            offset (int): Table offset of the `EnvironmentData` record.
            shape (int): Shape number of the environment.

        Returns:
            Layout: The environment, with its shown name and its variables as fields.
        """
        header = decode_environment_header(self.tables.at(offset, ENVIRONMENT_RECORD_SIZE))
        raw = self.tables.at(offset + ENVIRONMENT_RECORD_SIZE, VARIABLE_RECORD_SIZE * header.number_of_variables)
        fields = []
        for position in range(header.number_of_variables):
            variable = decode_variable(raw[position * VARIABLE_RECORD_SIZE:(position + 1) * VARIABLE_RECORD_SIZE])
            fields.append(Field(
                name=self.string_text(variable.name),
                offset=variable.offset,
                representation=representation_name(variable.representation),
                flags=ENVIRONMENT_MODULE_VARIABLE if variable.is_module_variable else 0,
                identifier=None,
                index=position,
            ))
        return Layout(
            shape=shape,
            kind=layout_kind_name(header.kind),
            index=header.index,
            class_index=None,
            prototype=None,
            parent=None,
            expected_parent=None,
            constructor=None,
            size=header.size,
            name=self.string_text(header.name),
            fields=tuple(fields),
            key_orders=(),
            members=(),
        )
