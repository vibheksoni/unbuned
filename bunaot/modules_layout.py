"""
Fixed layout of the module tables of a Bun ahead-of-time compiled image.

Every constant here mirrors `runtime/AOTModuleData.h`, `object/AOTRecordTypes.h`
and `ir/schema/program-records.def` of oven-sh/WebKit at the commits that write
image format version 6 (d5aeaf8c9da331994dff962d76f65a3e219e725b) and version 8
(98ba5155977261a0fdb17431816ab17b7fff031b). The records are the same in both;
format 8 only adds two start step operations. Records are little-endian and
packed; a `Number24` is three bytes, a `SlotData` is one `u32` with a 24-bit
offset and an 8-bit representation.
"""

import struct

NUMBER24_NONE = 0xFFFFFF
NUMBER24_STARTED_BY_COMPILED_CODE = 0xFFFFFE
UINT32_NONE = 0xFFFFFFFF

HAS_NO_DISPLAY_PATH = 254
DISPLAY_PATH_IS_LISTED = 255
HIDDEN_EXPORT_KIND_BITS = 4

MODULE_RECORD_FORMAT = '<I3sBIHB' + '3s' * 8 + 'B'
MODULE_RECORD_SIZE = struct.calcsize(MODULE_RECORD_FORMAT)
MODULE_RECORD_FIELDS = (
    'public_path_or_name',
    'directory',
    'characters_in_front_of_display_path',
    'value',
    'flags',
    'kind_bits',
    'body',
    'referrer',
    'first_request',
    'first_export',
    'first_synthetic_export',
    'first_required_name',
    'first_link_request',
    'first_evaluation_request',
    'byte_flags',
)
MODULE_RECORD_NUMBER24_FIELDS = (
    'directory',
    'body',
    'referrer',
    'first_request',
    'first_export',
    'first_synthetic_export',
    'first_required_name',
    'first_link_request',
    'first_evaluation_request',
)
DIRECTORY_RECORD_FORMAT = '<3s3s'
DIRECTORY_RECORD_SIZE = struct.calcsize(DIRECTORY_RECORD_FORMAT)
DISPLAY_PATH_RECORD_FORMAT = '<3s3s'
DISPLAY_PATH_RECORD_SIZE = struct.calcsize(DISPLAY_PATH_RECORD_FORMAT)
REQUEST_RECORD_SIZE = 3
EXPORT_RECORD_FORMAT = '<II'
EXPORT_RECORD_SIZE = struct.calcsize(EXPORT_RECORD_FORMAT)
SYNTHETIC_EXPORT_RECORD_FORMAT = '<II'
SYNTHETIC_EXPORT_RECORD_SIZE = struct.calcsize(SYNTHETIC_EXPORT_RECORD_FORMAT)
REQUIRED_NAME_RECORD_FORMAT = '<II'
REQUIRED_NAME_RECORD_SIZE = struct.calcsize(REQUIRED_NAME_RECORD_FORMAT)
EXPORT_STATEMENT_RECORD_FORMAT = '<III'
EXPORT_STATEMENT_RECORD_SIZE = struct.calcsize(EXPORT_STATEMENT_RECORD_FORMAT)
INDIRECT_EXPORT_RECORD_FORMAT = '<II'
INDIRECT_EXPORT_RECORD_SIZE = struct.calcsize(INDIRECT_EXPORT_RECORD_FORMAT)
UNCOMPILED_MODULE_RECORD_FORMAT = '<II'
UNCOMPILED_MODULE_RECORD_SIZE = struct.calcsize(UNCOMPILED_MODULE_RECORD_FORMAT)
START_STEP_FORMAT = '<I'
START_STEP_SIZE = struct.calcsize(START_STEP_FORMAT)

MODULE_KIND_NAMES = (
    'esm',
    'commonjs',
    'data',
    'runtime_source',
    'runtime',
    'external',
)
EXTERNAL_KIND_NAMES = (
    'uncompiled_code',
    'host_value',
)
SYNTHETIC_EXPORT_RULE_NAMES = (
    'none',
    'commonjs',
    'commonjs_ignoring_annotation',
    'runtime_module',
)
REQUIRE_RESULT_NAMES = (
    'namespace',
    'module_exports',
    'default_export',
    'namespace_if_imported',
)
EXPORT_KIND_NAMES = (
    'variable',
    'namespace',
    'indirect',
    'field',
)
START_OPERATION_NAMES_V6 = (
    'trap',
    'call_start',
    'call_body',
    'begin',
    'begin_or_return',
    'finish',
    'return_if_loading_stops',
    'abandon_on_throw',
    'return',
    'finish_and_return',
    'call_start_unless_stopped',
    'resume_load_on_throw',
)
START_OPERATION_NAMES_V8 = START_OPERATION_NAMES_V6 + (
    'call_starts_of_requests',
    'up_to_request',
)
START_OPERATION_NAMES = {6: START_OPERATION_NAMES_V6, 8: START_OPERATION_NAMES_V8}
START_OPERATION_BITS = 4
START_OPERATION_MASK = (1 << START_OPERATION_BITS) - 1
START_FLAG_BIT = 1 << START_OPERATION_BITS
START_OPERAND_SHIFT = START_OPERATION_BITS + 1
START_ROW_ENDS = frozenset(('trap', 'return', 'finish_and_return'))
SLOT_REPRESENTATION_NAMES = (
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

GENERIC_FLAG_NAMES = {
    1: 'IsSynchronous',
    2: 'IsSimple',
    3: 'NeedsLink',
    4: 'ReachesUncompiledCode',
    6: 'IsEntryPoint',
    9: 'HasValue',
    10: 'NeedsEvaluation',
    11: 'IsLinkedWithEntryPoint',
    12: 'EvaluatesItself',
    14: 'IsOfLibrary',
}
COMMONJS_FLAG_NAMES = {
    0: 'RunsAgainAfterThrow',
    5: 'HasUnescapedExports',
    7: 'CachesEvaluationError',
    8: 'IsImportedAsESModule',
    13: 'MayRunAsOriginal',
    15: 'CapturesOnDemand',
}
OTHER_FLAG_NAMES = {
    0: 'HasTopLevelAwait',
    5: 'HasDynamicStarExport',
    8: 'HasDeferredRequest',
    15: 'OnlyPassesLinkOn',
}
SOURCE_TEXT_FLAG_NAMES = {
    7: 'BodyMayRunAgain',
    13: 'HasTypeInPath',
}
DATA_FLAG_NAMES = {
    7: 'IsDataFoundByName',
}
LIBRARY_FILE_FLAG_NAMES = {
    13: 'IsLibraryCodeWithFilePath',
}
BYTE_FLAG_NAMES = (
    'HasInstalledPositions',
    'IsLoadedByLoader',
    'WrapsCommonJsOrReadsExportsOffModuleObject',
    'IsImportedByModule',
    'IsImportableDuringEvaluation',
    'IsWrappedByFacade',
    'MayBeEvictedOrRejectsOverride',
    'ThrowsAtLoadOrIsReloadable',
)


def unpack_number24(data, offset):
    """
    Read a `Number24` at an offset.

    Args:
        data (bytes): Buffer that holds the number.
        offset (int): Offset of the first of its three bytes.

    Returns:
        int: The little-endian number.
    """
    return data[offset] | data[offset + 1] << 8 | data[offset + 2] << 16


def decode_slot(word):
    """
    Split a `SlotData` word into its offset and representation.

    Args:
        word (int): The `u32` that holds the slot.

    Returns:
        tuple: (offset in the statics, representation name or number as text).
    """
    representation = word >> 24
    if representation < len(SLOT_REPRESENTATION_NAMES):
        name = SLOT_REPRESENTATION_NAMES[representation]
    else:
        name = str(representation)
    return word & 0xFFFFFF, name


def name_of_kind(names, number):
    """
    Name an enumerator of a module table, keeping unknown numbers as text.

    Args:
        names (tuple): Enumerator names in the engine's order.
        number (int): Enumerator value.

    Returns:
        str: The name, or the number as text when no name is known.
    """
    if number < len(names):
        return names[number]
    return 'value-{}'.format(number)


def decode_module_record(data, offset):
    """
    Read one `ModuleData` record and split its bit fields.

    Args:
        data (bytes): Buffer that holds the record.
        offset (int): Offset of the record in the buffer.

    Returns:
        dict: The record's fields by name, with `kind_bits` as the raw byte,
            `flags` as the 16-bit `ModuleData::Flag` word and `byte_flags` as
            the eight one-bit flags.
    """
    record = dict(zip(MODULE_RECORD_FIELDS, struct.unpack_from(MODULE_RECORD_FORMAT, data, offset)))
    for name in MODULE_RECORD_NUMBER24_FIELDS:
        record[name] = unpack_number24(record[name], 0)
    return record


def decode_request_record(data, offset):
    """
    Read one `ModuleRequestData` record.

    Args:
        data (bytes): Buffer that holds the record.
        offset (int): Offset of the record in the buffer.

    Returns:
        tuple: (target module index, is_hoisted, is_deferred, is_dynamic_star_export, is_require).
    """
    low, high, bits = data[offset], data[offset + 1], data[offset + 2]
    target = low | high << 8 | (bits & 0xF) << 16
    return (
        target,
        bool(bits >> 4 & 1),
        bool(bits >> 5 & 1),
        bool(bits >> 6 & 1),
        bool(bits >> 7 & 1),
    )


def decode_start_step(word, format_version):
    """
    Split one `ModuleStartStepData` word.

    Format 8 adds `CallStartsOfRequests` and `UpToRequest`, a pair that calls
    the starts of the modules that a run of request rows names. Their operands
    are request rows, not modules.

    Args:
        word (int): The `u32` of the step.
        format_version (int): Image format version, which picks the operation names.

    Returns:
        tuple: (operation name, operand, has_flag).
    """
    operation = name_of_kind(START_OPERATION_NAMES[format_version], word & START_OPERATION_MASK)
    return operation, word >> START_OPERAND_SHIFT, bool(word & START_FLAG_BIT)


def module_kind_name(bits):
    """
    Name the `ModuleKind` of a module record.

    Args:
        bits (int): The record's kind byte, whose low three bits are the kind.

    Returns:
        str: The kind name, such as `esm` or `external`.
    """
    return name_of_kind(MODULE_KIND_NAMES, bits & 7)


def module_flag_names(kind, flags, byte_flags):
    """
    Name the flags of a module record the way the engine's accessors read them.

    Bits 0, 5, 7, 8, 13 and 15 of `ModuleData::Flag` mean different things for
    different kinds, so the name depends on the kind.

    Args:
        kind (str): The kind name from `module_kind_name`.
        flags (int): The record's 16-bit flag word.
        byte_flags (int): The record's byte of one-bit flags.

    Returns:
        frozenset: The names of the flags that are set.
    """
    names = set()
    for bit, name in GENERIC_FLAG_NAMES.items():
        if flags >> bit & 1:
            names.add(name)
    if kind == 'commonjs':
        table = COMMONJS_FLAG_NAMES
    else:
        table = dict(OTHER_FLAG_NAMES)
        if kind == 'esm':
            table.update(SOURCE_TEXT_FLAG_NAMES)
        elif kind == 'data':
            table.update(DATA_FLAG_NAMES)
        if kind in ('runtime_source', 'runtime', 'external'):
            table.update(LIBRARY_FILE_FLAG_NAMES)
    for bit, name in table.items():
        if flags >> bit & 1:
            names.add(name)
    for bit, name in enumerate(BYTE_FLAG_NAMES):
        if byte_flags >> bit & 1:
            names.add(name)
    return frozenset(names)
