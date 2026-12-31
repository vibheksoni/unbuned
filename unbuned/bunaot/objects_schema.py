"""
Names, sizes and bit positions of the object records of a Bun ahead-of-time image.

Each enumeration lists its enumerators in the order that the engine's schema
declares them, so an enumerator's number is its index in the tuple. The bit
positions follow `object/AOTLayoutData.h`, `object/AOTFieldTable.h`,
`object/AOTPagedBitSet.h` and `object/AOTCellFormat.h` of formats 6 and 8.
Format 8 narrows the size and the key order count of a `LayoutData` record to
`u16`, which shrinks the record from 32 to 28 bytes; every other record is the
same in both formats.
"""

LAYOUT_KINDS = (
    'Record',
    'Instance',
    'Container',
    'Environment',
    'Closure',
    'CoroutineFrame',
    'BuiltinResult',
    'ModuleNamespace',
)

KIND_INSTANCE = LAYOUT_KINDS.index('Instance')

SLOT_REPRESENTATIONS = (
    'JSValue',
    'Cell',
    'Cell32',
    'OptionalCell32',
    'Int32',
    'OptionalInt32',
    'Uint32',
    'Int64',
    'OptionalInt64',
    'Double',
    'OptionalDouble',
    'Float',
    'Boolean',
    'OptionalBoolean',
    'Uint8',
    'Int8',
    'Uint16',
    'Int16',
    'DeferredClosure',
)

METHOD_KINDS = (
    'Method',
    'Getter',
    'Setter',
)

CLASS_SIDES = (
    'Prototype',
    'Static',
)

FIELD_FORMS = (
    'InlineValue',
    'InlineInt32',
    'InlineNarrowCell',
    'OutOfLineValue',
    'Field',
)

CLASS_ROW_FORMS = (
    'Method',
    'Accessor',
)

FIELD_OUT_OF_LINE = 1 << 1
FIELD_ACCESSOR = 1 << 14

CLASS_HAS_COMPUTED_MEMBER_NAMES = 1 << 26

ENVIRONMENT_MODULE_VARIABLE = 1 << 0
VARIABLE_MODULE_FLAG = 1 << 31

NO_NUMBER = 0xFFFFFFFF
NO_BASE = NO_NUMBER
NO_FUNCTION = NO_NUMBER
NO_CLASS_ROW = NO_NUMBER

SLOT_OFFSET_MASK = (1 << 24) - 1
SLOT_REPRESENTATION_SHIFT = 24
FIELD_NAME_MASK = (1 << 24) - 1

FIELD_TABLE_NAME_SHIFT = 16
FIELD_TABLE_FORM_SHIFT = 13
FIELD_TABLE_OPERAND_MASK = (1 << 13) - 1
FIELD_RECORD_INDEX_MASK = (1 << 13) - 1
FIELD_RECORD_UPPER_SHIFT = 13

PAGED_BIT_SET_LOCATION_SHIFT = 3
PAGED_BIT_SET_LOCATION_ENTRIES_MASK = 3
PAGED_BIT_SET_NONE = 0
PAGED_BIT_SET_NARROW = 1
PAGED_BIT_SET_HASHED = 3
PAGED_BIT_SET_BITS_PER_PAGE = 64

LAYOUT_RECORD_SIZES = {6: 32, 8: 28}
ENVIRONMENT_RECORD_SIZE = 28
CLASS_RECORD_SIZE = 56
EXTENSION_RECORD_SIZE = 16
EXTRA_PROPERTIES_SLOT_SIZE = 4
FIELD_RECORD_SIZE = 12
METHOD_RECORD_SIZE = 8
VARIABLE_RECORD_SIZE = 8
WORD_SIZE = 4
