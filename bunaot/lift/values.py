"""
JavaScript meaning of the 64-bit words compiled code moves around.

Values are boxed in one word: null, false, true and undefined are small
constants, an int32 carries the tag 0xfffe in its top 16 bits and a double is
stored as its bits plus 2^49. Anything else is a cell reference or a raw
integer whose meaning depends on how it is used.
"""

import struct

from .ir import Literal, Node

BOXED_NULL = 2
BOXED_FALSE = 6
BOXED_TRUE = 7
BOXED_UNDEFINED = 10
INT32_TAG = 0xFFFE
DOUBLE_OFFSET = 1 << 49
NUMBER_TAG = 0xFFFE000000000000
MASK64 = (1 << 64) - 1

SMALL_CONSTANTS = {
    BOXED_NULL: Literal(None),
    BOXED_FALSE: Literal(False),
    BOXED_TRUE: Literal(True),
    BOXED_UNDEFINED: Literal(Literal.UNDEFINED),
}


def boxed_constant(word):
    """
    The JavaScript constant a boxed word stands for.

    Args:
        word (int): A 64-bit word.

    Returns:
        Literal: The constant, or None when the word is no boxed constant.
    """
    word &= MASK64
    if word in SMALL_CONSTANTS:
        return SMALL_CONSTANTS[word]
    if word >> 48 == INT32_TAG:
        value = word & 0xFFFFFFFF
        return Literal(value - (1 << 32) if value & 0x80000000 else value)
    if DOUBLE_OFFSET <= word < NUMBER_TAG:
        number = struct.unpack('<d', struct.pack('<Q', (word - DOUBLE_OFFSET) & MASK64))[0]
        return Literal(float(number))
    return None


def as_value(value):
    """
    Turn a tracked register value into an expression usable as a JavaScript value.

    Args:
        value (object): An int bit pattern or a node.

    Returns:
        Node: The expression.
    """
    if isinstance(value, Node):
        return value
    constant = boxed_constant(value)
    if constant is not None:
        return constant
    return Literal(value - (1 << 64) if value >> 63 else value)


def as_number(value):
    """
    Turn a tracked value into an expression for an unboxed machine integer.

    Args:
        value (object): An int bit pattern or a node.

    Returns:
        Node: The expression.
    """
    if isinstance(value, Node):
        return value
    return Literal(value - (1 << 64) if value >> 63 else value)
