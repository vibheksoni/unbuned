"""
Fixed layout of the function tables of a Bun ahead-of-time compiled image.

Every constant here mirrors `image/AOTImageFormat.h`, `object/AOTClosureWord.h`
and `object/AOTFunctionData.h` of oven-sh/WebKit at the commit that writes
image format version 6 (d5aeaf8c9da331994dff962d76f65a3e219e725b). Bit fields
are listed from the least significant bit, as the engine's bit-field structs
lay them out on little-endian hosts.
"""

FUNCTIONS_IN_GROUP = 32
WIDE_GROUP_FLAG = 1 << 31
WHOLE_PLACES = 0xFFFFFFFF
LISTED_PLACE_FLAG = 1 << 15
FUNCTIONS_HEAD_WORDS = 3
FUNCTIONS_GROUP_WORDS = 3
NUMBER24_SIZE = 3

UNSHARED_FUNCTION_RECORD = 0xFF
CLOSURE_COUNTS_LISTED = 0xFF
LENGTH_LISTED = 0xFF

FUNCTION_RECORD_FORMAT = '<HH'
UNSHARED_RECORD_FORMAT = '<IHH'
CLOSURE_FACTS_FORMAT = '<HBB'
LARGE_COUNTS_FORMAT = '<3sBBH'
PAIR_FORMAT = '<II'

FUNCTION_KIND_FIELDS = (
    ('closures_get_only_listed_names', 0, 1),
    ('prototype_stays_as_made', 1, 1),
    ('is_of_runtime_function', 2, 1),
    ('is_slim', 3, 1),
    ('is_async', 4, 1),
    ('is_generator', 5, 1),
    ('takes_new_target', 6, 1),
    ('is_commonjs_module', 7, 1),
    ('is_in_runtime_module', 8, 1),
    ('accessor', 9, 2),
    ('is_constructor', 11, 1),
    ('callable', 12, 2),
    ('is_derived_constructor', 14, 1),
    ('has_inferred_name', 15, 1),
)

FUNCTION_TRACE_FIELDS = (
    ('visibility', 0, 2),
    ('builtin_kind', 2, 2),
    ('code_type', 4, 2),
    ('rejects_on_throw', 6, 1),
    ('is_strict', 7, 1),
    ('is_constructor', 8, 1),
    ('is_async', 9, 1),
    ('is_named_by_owner', 10, 1),
    ('is_naked_constructor', 11, 1),
    ('implements_builtin', 12, 1),
    ('is_named_by_computed_key', 13, 1),
    ('makes_promise_of_call', 14, 1),
    ('closures_are_said_never_to_reach_unseen_code', 15, 1),
)

ACCESSOR_KIND_NAMES = ('method', 'getter', 'setter')
CALLABLE_KIND_NAMES = ('plain', 'arrow', 'method')
TRACE_VISIBILITY_NAMES = ('visible', 'visible_only_on_top', 'hidden')
BUILTIN_KIND_NAMES = ('none', 'js_builtin', 'js_builtin_constructor', 'host_function')
BUILTIN_KIND_INSIDE_HELPER = 2
CODE_TYPE_NAMES = ('global', 'eval', 'function', 'module')

CLOSURE_NUMBER_SHIFT = 32
CLOSURE_NUMBER_MASK = (1 << 22) - 1
OFFSET_MASK = (1 << 32) - 1
BORROWED_ARGUMENTS_SHIFT = 54
BORROWED_ARGUMENTS_MASK = 3
RETURNS_CAPTURE_BIT = 55
ENDS_TAIL_CALLS_BIT = 56
TAKES_NEW_TARGET_BIT = 57
PARAMETERS_SHIFT = 58
PARAMETERS_MASK = 15
IS_CLOSURE_WORD_BIT = 62
IS_NOT_CALLABLE_BIT = 63
CLOSURE_WORD_SIZE = 8
CLOSURE_OFFSET_UNITS = (1, 4)

CONSTRUCT_ALLOCATES_THIS = 1 << 31
CONSTRUCT_ONLY_RETURNS = 0xFFFFFFFF
