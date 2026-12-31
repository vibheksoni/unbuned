"""
Decoders for the packed records of the function tables.

`FunctionKindData`, `FunctionTraceData`, `ClosureWord` and the capture counts
are read here from their packed forms, following `object/AOTFunctionData.h`
and `object/AOTClosureWord.h`.
"""

import collections

from .errors import ImageError
from .functions_layout import (
    ACCESSOR_KIND_NAMES,
    BORROWED_ARGUMENTS_MASK,
    BORROWED_ARGUMENTS_SHIFT,
    BUILTIN_KIND_INSIDE_HELPER,
    BUILTIN_KIND_NAMES,
    CALLABLE_KIND_NAMES,
    CLOSURE_NUMBER_MASK,
    CLOSURE_NUMBER_SHIFT,
    CODE_TYPE_NAMES,
    ENDS_TAIL_CALLS_BIT,
    FUNCTION_KIND_FIELDS,
    FUNCTION_TRACE_FIELDS,
    IS_CLOSURE_WORD_BIT,
    IS_NOT_CALLABLE_BIT,
    OFFSET_MASK,
    PARAMETERS_MASK,
    PARAMETERS_SHIFT,
    RETURNS_CAPTURE_BIT,
    TAKES_NEW_TARGET_BIT,
    TRACE_VISIBILITY_NAMES,
)

ClosureEntry = collections.namedtuple(
    'ClosureEntry',
    [
        'closure_number',
        'code_offset',
        'number_of_parameters',
        'takes_new_target',
        'ends_its_tail_calls',
        'borrowed_arguments',
        'returns_capture',
        'is_not_callable',
        'raw',
    ],
)
CaptureCounts = collections.namedtuple('CaptureCounts', ['references', 'captures'])
KIND_FIELD_NAMES = tuple(name for name, _shift, _width in FUNCTION_KIND_FIELDS) + ('raw',)
TRACE_FIELD_NAMES = tuple(name for name, _shift, _width in FUNCTION_TRACE_FIELDS) + ('raw',)


def split_fields(value, fields):
    """
    Cut the named fields out of a packed integer.

    Args:
        value (int): The packed bits.
        fields (tuple): (name, shift, width) for each field.

    Returns:
        dict: Field name to its unsigned value.
    """
    return {name: (value >> shift) & ((1 << width) - 1) for name, shift, width in fields}


def name_of(names, number):
    """
    Name an enumerator, keeping a value the engine does not name visible.

    Args:
        names (tuple): Names of the enumerators in value order.
        number (int): The enumerator's value.

    Returns:
        str: The name, or `unknown-<number>` past the last name.
    """
    return names[number] if number < len(names) else 'unknown-{}'.format(number)


class FunctionKind(collections.namedtuple('FunctionKind', KIND_FIELD_NAMES)):
    """
    The decoded `FunctionKindData` of a function, with the packed value in `raw`.
    """

    __slots__ = ()

    @property
    def callable_name(self):
        """
        Name the callable kind of the function.

        Returns:
            str: `plain`, `arrow` or `method`.
        """
        return name_of(CALLABLE_KIND_NAMES, self.callable)

    @property
    def accessor_name(self):
        """
        Name the accessor kind of the function.

        Returns:
            str: `method`, `getter` or `setter`.
        """
        return name_of(ACCESSOR_KIND_NAMES, self.accessor)


class FunctionTrace(collections.namedtuple('FunctionTrace', TRACE_FIELD_NAMES)):
    """
    The decoded `FunctionTraceData` of a function, with the packed value in `raw`.
    """

    __slots__ = ()

    @property
    def visibility_name(self):
        """
        Name how stack traces show the function.

        Returns:
            str: `visible`, `visible_only_on_top` or `hidden`.
        """
        return name_of(TRACE_VISIBILITY_NAMES, self.visibility)

    @property
    def is_inside_helper_of_compiler(self):
        """
        Tell a function inside a compiler helper that implements no built-in.

        Returns:
            bool: True when the built-in kind marks a helper and nothing is implemented.
        """
        return not self.implements_builtin and self.builtin_kind == BUILTIN_KIND_INSIDE_HELPER

    @property
    def is_helper_of_compiler(self):
        """
        Tell a compiler helper, whether it implements a built-in or lies inside one.

        Returns:
            bool: True for a helper of the compiler.
        """
        if self.implements_builtin:
            return self.builtin_kind == 0
        return self.is_inside_helper_of_compiler

    @property
    def builtin_kind_name(self):
        """
        Name the built-in kind, which a function inside a compiler helper does not have.

        Returns:
            str: `none`, `js_builtin`, `js_builtin_constructor` or `host_function`.
        """
        if self.is_inside_helper_of_compiler:
            return BUILTIN_KIND_NAMES[0]
        return name_of(BUILTIN_KIND_NAMES, self.builtin_kind)

    @property
    def code_type_name(self):
        """
        Name the code type of the function's source.

        Returns:
            str: `global`, `eval`, `function` or `module`.
        """
        return name_of(CODE_TYPE_NAMES, self.code_type)


def decode_kind(raw):
    """
    Decode a packed `FunctionKindData`.

    Args:
        raw (int): The two bytes of the kind, as an unsigned integer.

    Returns:
        FunctionKind: The fields, one-bit fields as booleans.
    """
    fields = split_fields(raw, FUNCTION_KIND_FIELDS)
    values = [
        bool(fields[name]) if width == 1 else fields[name]
        for name, _shift, width in FUNCTION_KIND_FIELDS
    ]
    return FunctionKind(*values, raw=raw)


def decode_trace(raw):
    """
    Decode a packed `FunctionTraceData`.

    Args:
        raw (int): The two bytes of the trace, as an unsigned integer.

    Returns:
        FunctionTrace: The fields, one-bit fields as booleans.
    """
    fields = split_fields(raw, FUNCTION_TRACE_FIELDS)
    values = [
        bool(fields[name]) if width == 1 else fields[name]
        for name, _shift, width in FUNCTION_TRACE_FIELDS
    ]
    return FunctionTrace(*values, raw=raw)


def decode_closure_word(word, offset_unit):
    """
    Decode the `u64` closure word of a closure function.

    The writer sets `returnsCapture` only for a closure without parameters,
    and that bit is also the high bit of the borrowed arguments. Such a word
    therefore reports no borrowed arguments and a returned capture.

    Args:
        word (int): The closure word.
        offset_unit (int): Bytes per unit of the code offset, 1 on x86-64 and 4 on ARM64.

    Returns:
        ClosureEntry: The decoded word.

    Raises:
        ImageError: When bit 62 of the word is clear, which no closure word does.
    """
    if not word >> IS_CLOSURE_WORD_BIT & 1:
        raise ImageError('closure word {:#x} lacks its closure bit'.format(word))
    number_of_parameters = PARAMETERS_MASK - (word >> PARAMETERS_SHIFT & PARAMETERS_MASK)
    returns_capture = bool(word >> RETURNS_CAPTURE_BIT & 1) and not number_of_parameters
    borrowed = 0 if returns_capture else word >> BORROWED_ARGUMENTS_SHIFT & BORROWED_ARGUMENTS_MASK
    return ClosureEntry(
        closure_number=word >> CLOSURE_NUMBER_SHIFT & CLOSURE_NUMBER_MASK,
        code_offset=(word & OFFSET_MASK) * offset_unit,
        number_of_parameters=number_of_parameters,
        takes_new_target=bool(word >> TAKES_NEW_TARGET_BIT & 1),
        ends_its_tail_calls=bool(word >> ENDS_TAIL_CALLS_BIT & 1),
        borrowed_arguments=borrowed,
        returns_capture=returns_capture,
        is_not_callable=bool(word >> IS_NOT_CALLABLE_BIT & 1),
        raw=word,
    )


def decode_capture_counts(byte):
    """
    Decode the packed capture counts of a closure.

    Args:
        byte (int): References in bits 0 to 3, captures in bits 4 to 7.

    Returns:
        CaptureCounts: The two counts.
    """
    return CaptureCounts(references=byte & 15, captures=byte >> 4)
