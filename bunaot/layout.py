"""
Fixed layout of a Bun ahead-of-time compiled image.

Every constant here mirrors `Source/JavaScriptCore/aot/image/AOTImageFormat.h`
and `AOTImageText.h` of oven-sh/WebKit at the commits that write image format
version 6 (d5aeaf8c9da331994dff962d76f65a3e219e725b) and version 8
(98ba5155977261a0fdb17431816ab17b7fff031b, the engine that Bun 1.5.0 pins).
The two headers differ only in `imageFormatVersion`, so every constant here
holds for both versions. Offsets in front of `ImageHeader::options` are
asserted stable by that header, so they hold for every format version.
"""

IMAGE_MAGIC = b'BUNAOT01'
SUPPORTED_FORMAT_VERSIONS = (6, 8)

HEADER_FIXED_FORMAT = '<8sQ16sQQQQQII'
OPTIONS_OFFSET = 80
OPTIONS_SIZE = 16
HEAP_OFFSET = OPTIONS_OFFSET + OPTIONS_SIZE
HEAP_FORMAT = '<dII'
SECTIONS_OFFSET = 112
SECTION_RANGE_SIZE = 8

SECTION_NAMES = (
    'Functions',
    'FunctionStarts',
    'CodeGranules',
    'InnerEntries',
    'Frames',
    'FrameMaps',
    'ClosureWords',
    'Positions',
    'FaultSites',
    'SideTables',
    'SharedCodeCopies',
    'Strings',
    'LongStrings',
    'Text',
    'Identifiers',
    'StringConstants',
    'NamesOfSites',
    'StringHeaders',
    'RegExps',
    'RegExpHashes',
    'RegExpDetails',
    'WebAssemblyDirectory',
    'ProgramTables',
    'StubAddresses',
    'StubReturnSites',
    'MethodTable',
    'SlotHandlers',
    'InlinedStrings',
)

COUNTS_OFFSET = SECTIONS_OFFSET + SECTION_RANGE_SIZE * len(SECTION_NAMES)
COUNTS_FORMAT = '<II'
CODE_RANGES_OFFSET = COUNTS_OFFSET + 8
CODE_RANGES_FIELDS = (
    'functions_end',
    'code_granule_shift',
    'shared_code_size',
    'web_assembly_code_offset',
    'web_assembly_code_size',
    'ffi_code_offset',
    'ffi_code_size',
    'regexp_code_offset',
    'constants_offset',
    'constants_size',
)
FLAGS_OFFSET = CODE_RANGES_OFFSET + 4 * len(CODE_RANGES_FIELDS)

NUMBER_RANGES_FIELDS = (
    'last_shape',
    'end_of_closure_numbers',
    'end_of_identifiers',
    'end_of_string_headers',
    'number_of_string_words',
    'number_of_coded_texts',
    'number_of_placed_constants',
)
NUMBER_RANGES_SIZE = 4 * len(NUMBER_RANGES_FIELDS)
NUMBER_RANGES_OFFSETS = {6: 556, 8: 556}

IMAGE_FLAG_NAMES = (
    'IsObfuscated',
    'AdmitsUnknownJavaScript',
    'LoadsModulesByName',
    'AllowsLibrarySource',
    'ShowsWaysBetweenModuleObjects',
    'LoadsCodeOutsideImage',
    'IsBuiltWithLibrary',
    'ShowsEntriesOfRequireCache',
    'RunsEntryPointsAgain',
    'LetsGlobalObjectGo',
    'SetsMainModulePath',
    'HasReloadableModules',
    'RefusesOriginalsBesideMocks',
    'RecordsOrder',
    'TakesNamesFromTables',
)

STRING_RECORD_SIZE = 8
STRING_HEADER_SIZE = 24

STRING_LENGTH_BITS = 8
STRING_LENGTH_MASK = (1 << STRING_LENGTH_BITS) - 1
STRING_NUMBER_MASK = (1 << 24) - 1
STRING_IS_16BIT = 1 << 24
STRING_IS_ATOM = 1 << 25
STRING_HAS_IDENTIFIER_NUMBER = 1 << 26
STRING_HAS_NO_HEADER = 1 << 27
STRING_HAS_TEXT = 1 << 28
STRING_HAS_LISTED_HASH = 1 << 29
STRING_IS_CODED = 1 << 31

PLACED_STRING_LENGTH_BITS = 7
PLACED_STRING_LENGTH_MASK = (1 << PLACED_STRING_LENGTH_BITS) - 1

STATIC_STRING_IS_8BIT = 1 << 2

IDENTIFIER_KIND_BITS = 3
IDENTIFIER_KIND_MASK = (1 << IDENTIFIER_KIND_BITS) - 1
OTHER_IDENTIFIER_SIZE = 8

PROPERTY_KEY_KINDS = (
    'Text',
    'EnginePrivateName',
    'PrivateName',
    'WellKnownSymbol',
    'CreatedSymbol',
    'ModulePrivateName',
    'RegisteredSymbol',
)

WELL_KNOWN_SYMBOLS = (
    'asyncDispose',
    'asyncIterator',
    'dispose',
    'hasInstance',
    'isConcatSpreadable',
    'iterator',
    'match',
    'matchAll',
    'replace',
    'search',
    'species',
    'split',
    'toPrimitive',
    'toStringTag',
    'unscopables',
)
