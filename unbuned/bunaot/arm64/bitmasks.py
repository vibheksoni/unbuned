"""
Logical immediates of AArch64, which pack a repeating run of ones into twelve bits.

A logical immediate is an element of `esize` bits, made of consecutive ones that
are rotated right and then replicated across the whole register. The encoding
gives the element size, the run length and the rotation, and `expand` turns them
into the value the instruction operates on.
"""

from .errors import DecodeError

ELEMENT_BITS = 6
ELEMENT_MASK = (1 << ELEMENT_BITS) - 1


def expand(n_bit, imms, immr, is_64):
    """
    Expand the three fields of a logical immediate into its value.

    Args:
        n_bit (int): The N bit, 1 for a 64-bit element and 0 for a smaller one.
        imms (int): The imms field, 6 bits.
        immr (int): The immr field, 6 bits.
        is_64 (bool): True for a 64-bit register, False for a 32-bit one.

    Returns:
        int: The unsigned value of the immediate, within the register width.

    Raises:
        DecodeError: When the fields do not name an element, or name an all-ones run.
    """
    if n_bit and not is_64:
        raise DecodeError('N bit set in a 32-bit logical immediate')
    combined = (n_bit << ELEMENT_BITS) | (~imms & ELEMENT_MASK)
    length = combined.bit_length() - 1
    if length < 1:
        raise DecodeError('logical immediate has no element size')
    element = 1 << length
    levels = element - 1
    run = imms & levels
    if run == levels:
        raise DecodeError('logical immediate is all ones')
    rotation = immr & levels
    ones = (1 << (run + 1)) - 1
    if rotation:
        ones = ((ones >> rotation) | (ones << (element - rotation))) & ((1 << element) - 1)
    width = 64 if is_64 else 32
    value = ones
    size = element
    while size < width:
        value |= value << size
        size <<= 1
    return value
