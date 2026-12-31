"""
Decoders for the records of the object program tables.

Each record is read from the bytes that the engine writes, following the
structs of `object/AOTLayoutData.h`, `object/AOTClassMemberTable.h`,
`object/AOTFieldTable.h`, `object/AOTRecordTypes.h` and
`object/AOTProgramTables.h` of formats 6 and 8. A `Number24` is three
little-endian bytes, and bit fields are packed from the least significant bit
upwards. Only `LayoutData` differs between the formats: format 8 keeps its size
and its count of key orders as `u16`s next to each other, in front of the
counts of fields and field operands.
"""

import collections
import struct

from .objects_schema import (
    CLASS_HAS_COMPUTED_MEMBER_NAMES,
    FIELD_FORMS,
    FIELD_NAME_MASK,
    FIELD_RECORD_INDEX_MASK,
    FIELD_RECORD_UPPER_SHIFT,
    FIELD_TABLE_FORM_SHIFT,
    FIELD_TABLE_NAME_SHIFT,
    FIELD_TABLE_OPERAND_MASK,
    LAYOUT_KINDS,
    METHOD_KINDS,
    NO_NUMBER,
    SLOT_OFFSET_MASK,
    SLOT_REPRESENTATION_SHIFT,
    SLOT_REPRESENTATIONS,
    VARIABLE_MODULE_FLAG,
)

LAYOUT_FORMATS = {
    6: ('<IIIIHHIiI', ('word', 'index', 'shape', 'size', 'fields', 'operands', 'orders', 'references', 'orders_offset')),
    8: ('<IIIHHHHiI', ('word', 'index', 'shape', 'size', 'orders', 'fields', 'operands', 'references', 'orders_offset')),
}
CLASS_FORMAT = '<14I'
ENVIRONMENT_FORMAT = '<B3sIIIIIi'
FIELD_FORMAT = '<IHHI'
METHOD_FORMAT = '<II'
VARIABLE_FORMAT = '<II'
ACCESSOR_FORMAT = '<II'
ALLOCATION_ROW_FORMAT = '<3s3s'
ALLOCATION_FORM_FORMAT = '<HH3sBH'
CONSTRUCTED_ALLOCATION_FORMAT = '<3s3s'
SHAPE_TEST_FORMAT = '<IIII'

LayoutHeader = collections.namedtuple('LayoutHeader', [
    'kind',
    'is_derived',
    'is_untyped',
    'has_symbol_keys',
    'has_extra_properties',
    'has_extension',
    'index',
    'shape',
    'size',
    'number_of_fields',
    'number_of_field_operands',
    'number_of_orders',
    'orders_offset',
])
ClassHeader = collections.namedtuple('ClassHeader', [
    'base',
    'expected_base',
    'constructor',
    'environment',
    'number_of_methods',
    'number_of_static_methods',
    'number_of_static_fields',
    'has_computed_member_names',
])
FieldRecord = collections.namedtuple('FieldRecord', ['identifier', 'flags', 'type_number', 'offset', 'representation'])
MethodRecord = collections.namedtuple('MethodRecord', ['identifier', 'kind', 'flags', 'function'])
EnvironmentHeader = collections.namedtuple('EnvironmentHeader', [
    'kind',
    'index',
    'shape',
    'name',
    'size',
    'number_of_variables',
])
VariableRecord = collections.namedtuple('VariableRecord', [
    'name',
    'is_module_variable',
    'offset',
    'representation',
])
AllocationRow = collections.namedtuple('AllocationRow', ['shape', 'form'])
AllocationForm = collections.namedtuple('AllocationForm', [
    'order_word',
    'shape',
    'is_born_unfinished',
    'is_constructed',
    'size',
])
ConstructedAllocation = collections.namedtuple('ConstructedAllocation', ['allocation', 'constructor'])
ShapeTest = collections.namedtuple('ShapeTest', ['last', 'count', 'bit_set_location'])
ClassRowAccessor = collections.namedtuple('ClassRowAccessor', ['getter', 'setter'])
TableField = collections.namedtuple('TableField', ['identifier', 'form', 'operand', 'index', 'flags'])


def number24(raw):
    """
    Read one `Number24`, three little-endian bytes.

    Args:
        raw (bytes): The three bytes.

    Returns:
        int: The number.
    """
    return int.from_bytes(raw, 'little')


def name_of(names, number):
    """
    Look up the name of an enumerator, keeping an unknown number visible.

    Args:
        names (tuple): Names in enumerator order.
        number (int): The enumerator's number.

    Returns:
        str: The name, or `Unknown<number>` past the end of the names.
    """
    if number < len(names):
        return names[number]
    return 'Unknown{}'.format(number)


def layout_kind_name(kind):
    """
    Name the kind of a layout.

    Args:
        kind (int): The kind number of a layout record.

    Returns:
        str: The kind name, or `Unknown<number>`.
    """
    return name_of(LAYOUT_KINDS, kind)


def representation_name(representation):
    """
    Name the representation of a slot.

    Args:
        representation (int): The representation number of a slot.

    Returns:
        str: The representation name, or `Unknown<number>`.
    """
    return name_of(SLOT_REPRESENTATIONS, representation)


def method_kind_name(kind):
    """
    Name the kind of a method.

    Args:
        kind (int): The two kind bits of a `MethodData`.

    Returns:
        str: `Method`, `Getter`, `Setter` or `Unknown<kind>`.
    """
    return name_of(METHOD_KINDS, kind)


def decode_layout_header(raw, format_version):
    """
    Read the head of a `LayoutData` record.

    Args:
        raw (bytes): The bytes of the record, `LAYOUT_RECORD_SIZES[format_version]` of them.
        format_version (int): Image format version, which picks the record's layout.

    Returns:
        LayoutHeader: The kind, flags, numbers and table offsets of the layout.
    """
    layout, names = LAYOUT_FORMATS[format_version]
    values = dict(zip(names, struct.unpack(layout, raw)))
    word = values['word']
    return LayoutHeader(
        kind=word & 0xF,
        is_derived=bool(word >> 4 & 1),
        is_untyped=bool(word >> 23 & 1),
        has_symbol_keys=bool(word >> 21 & 1),
        has_extra_properties=bool(word >> 28 & 1),
        has_extension=bool(word >> 29 & 1),
        index=values['index'],
        shape=values['shape'],
        size=values['size'],
        number_of_fields=values['fields'],
        number_of_field_operands=values['operands'],
        number_of_orders=values['orders'],
        orders_offset=values['orders_offset'],
    )


def decode_class_header(raw):
    """
    Read the `ClassData` record that lies in front of a class layout.

    Args:
        raw (bytes): The 56 bytes of the record.

    Returns:
        ClassHeader: The base class, the constructor, the environment and the member counts.
    """
    words = struct.unpack(CLASS_FORMAT, raw)
    return ClassHeader(
        base=words[0],
        expected_base=words[1],
        constructor=words[2],
        environment=words[3],
        number_of_methods=words[4],
        number_of_static_methods=words[5],
        number_of_static_fields=words[6],
        has_computed_member_names=bool(words[13] & CLASS_HAS_COMPUTED_MEMBER_NAMES),
    )


def decode_field(raw):
    """
    Read one `FieldData` record of a layout or of a class's statics.

    Args:
        raw (bytes): The 12 bytes of the record.

    Returns:
        FieldRecord: The identifier of the name, the flags, the type number, the slot offset and the representation.
    """
    name_word, flags, type_number, slot = struct.unpack(FIELD_FORMAT, raw)
    return FieldRecord(
        identifier=name_word & FIELD_NAME_MASK,
        flags=flags,
        type_number=type_number,
        offset=slot & SLOT_OFFSET_MASK,
        representation=slot >> SLOT_REPRESENTATION_SHIFT,
    )


def decode_method(raw):
    """
    Read one `MethodData` record of a class.

    Args:
        raw (bytes): The 8 bytes of the record.

    Returns:
        MethodRecord: The identifier (0 for a computed name), the kind bits, the flag bits and the entrypoint function.
    """
    word, function = struct.unpack(METHOD_FORMAT, raw)
    return MethodRecord(
        identifier=word & FIELD_NAME_MASK,
        kind=word >> 24 & 0x3,
        flags=word >> 26 & 0x3F,
        function=function,
    )


def decode_environment_header(raw):
    """
    Read the `EnvironmentData` record of a closure environment.

    Args:
        raw (bytes): The 28 bytes of the record.

    Returns:
        EnvironmentHeader: The kind, layout index, shape, shown name number, size and variable count.
    """
    kind, _module, index, shape, name, size, variables, _references = struct.unpack(ENVIRONMENT_FORMAT, raw)
    return EnvironmentHeader(
        kind=kind,
        index=index,
        shape=shape,
        name=name,
        size=size,
        number_of_variables=variables,
    )


def decode_variable(raw):
    """
    Read one `VariableData` record, a variable that an environment captures.

    Args:
        raw (bytes): The 8 bytes of the record.

    Returns:
        VariableRecord: The string number of the name (None when absent), the module flag, the slot offset and the representation.
    """
    name_word, slot = struct.unpack(VARIABLE_FORMAT, raw)
    if name_word == NO_NUMBER:
        return VariableRecord(None, False, slot & SLOT_OFFSET_MASK, slot >> SLOT_REPRESENTATION_SHIFT)
    return VariableRecord(
        name=name_word & ~VARIABLE_MODULE_FLAG,
        is_module_variable=bool(name_word & VARIABLE_MODULE_FLAG),
        offset=slot & SLOT_OFFSET_MASK,
        representation=slot >> SLOT_REPRESENTATION_SHIFT,
    )


def decode_accessor(raw):
    """
    Read one accessor pair of `classAccessors`.

    Args:
        raw (bytes): The 8 bytes of the entry.

    Returns:
        ClassRowAccessor: The getter and setter closure cell numbers, None for a missing one.
    """
    getter, setter = struct.unpack(ACCESSOR_FORMAT, raw)
    return ClassRowAccessor(getter=getter or None, setter=setter or None)


def decode_allocation_row(raw):
    """
    Read one row of `allocationRows`.

    Args:
        raw (bytes): The 6 bytes of the row.

    Returns:
        AllocationRow: The shape and the number of the row's allocation form.
    """
    shape, form = struct.unpack(ALLOCATION_ROW_FORMAT, raw)
    return AllocationRow(shape=number24(shape), form=number24(form))


def decode_allocation_form(raw):
    """
    Read one form of `allocationForms`, the part of an allocation that rows share.

    Args:
        raw (bytes): The 10 bytes of the form.

    Returns:
        AllocationForm: The order word, the born-unfinished and constructed bits and the size in bytes.
    """
    low, high, shape, bits, low_words = struct.unpack(ALLOCATION_FORM_FORMAT, raw)
    return AllocationForm(
        order_word=low | high << 16,
        shape=number24(shape),
        is_born_unfinished=bool(bits & 1),
        is_constructed=bool(bits >> 1 & 1),
        size=((bits >> 2) << 16 | low_words) * 8,
    )


def decode_constructed_allocation(raw):
    """
    Read one row of `constructedAllocations`.

    Args:
        raw (bytes): The 6 bytes of the row.

    Returns:
        ConstructedAllocation: The allocation row and the entrypoint of its constructor.
    """
    allocation, constructor = struct.unpack(CONSTRUCTED_ALLOCATION_FORMAT, raw)
    return ConstructedAllocation(allocation=number24(allocation), constructor=number24(constructor))


def decode_shape_test(raw):
    """
    Read one row of `layoutSets`, the shape test that a type record checks.

    Args:
        raw (bytes): The 16 bytes of the row, the last shape, the count, the bit set location and the name.

    Returns:
        ShapeTest: The last accepted shape, the count of shapes in its range and the bit set location.
    """
    last, count, location, _name = struct.unpack(SHAPE_TEST_FORMAT, raw)
    return ShapeTest(last=last, count=count, bit_set_location=location)


def decode_key_order(raw):
    """
    Read the field indices of one key order of a layout.

    Args:
        raw (bytes): The `KeyOrderData` bytes: a `u16` length, then that many `u16` field indices.

    Returns:
        tuple: The field indices, in key order.
    """
    length = struct.unpack('<H', raw[:2])[0]
    return struct.unpack('<{}H'.format(length), raw[2:2 + 2 * length])


def decode_table_field(entry, record):
    """
    Describe a field table entry together with its `fieldRecordIndices` word.

    Args:
        entry (int): The `FieldTableEntry` word.
        record (int): The `u16` of `fieldRecordIndices` at the same index.

    Returns:
        TableField: The identifier, the form name, the operand, the field's index in its layout and the record flag bits.
    """
    return TableField(
        identifier=entry >> FIELD_TABLE_NAME_SHIFT,
        form=name_of(FIELD_FORMS, entry >> FIELD_TABLE_FORM_SHIFT & 0x7),
        operand=entry & FIELD_TABLE_OPERAND_MASK,
        index=record & FIELD_RECORD_INDEX_MASK,
        flags=record & ~FIELD_RECORD_INDEX_MASK,
    )


def class_row_number(entry, upper):
    """
    Join the operand of a class row entry with the upper bits that its record word holds.

    Args:
        entry (int): The `FieldTableEntry` word of a class row.
        upper (int): The `u16` of `fieldRecordIndices` at the same index, which holds the upper bits of the number.

    Returns:
        int: The member number: an accessor index, or a closure cell number.
    """
    return (entry & FIELD_TABLE_OPERAND_MASK) | upper << FIELD_RECORD_UPPER_SHIFT
