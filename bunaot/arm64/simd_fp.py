"""
Dispatch for the data processing space of floating point and Advanced SIMD.

Bits 28 to 24 and the top two bits pick the scalar floating point, the three-source
floating point, the scalar Advanced SIMD or the vector Advanced SIMD decoder.
"""

from .errors import DecodeError
from .fp import decode_scalar_fp, decode_three_source
from .simd_scalar import decode_scalar_simd
from .simd_vector import decode_vector


def decode_simd_fp(word, address):
    """
    Decode one instruction of the scalar floating point and Advanced SIMD space.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction, unused by this space.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the top bit is set or the form is not supported.
    """
    key = ((word >> 24) & 0x1f)
    scalar_bit = ((word >> 30) & 0x1)
    if key in (0b01110, 0b01111):
        if ((word >> 31) & 0x1):
            raise DecodeError('unallocated vector word {:08x}'.format(word))
        return decode_vector(word)
    if key in (0b11110, 0b11111) and scalar_bit:
        if ((word >> 31) & 0x1):
            raise DecodeError('unallocated scalar word {:08x}'.format(word))
        return decode_scalar_simd(word)
    if key == 0b11110:
        return decode_scalar_fp(word)
    if key == 0b11111:
        return decode_three_source(word)
    raise DecodeError('unsupported floating point or SIMD word {:08x}'.format(word))
