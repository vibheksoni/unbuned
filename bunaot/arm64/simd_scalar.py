"""
Advanced SIMD scalar instructions: the scalar three-same and two-register forms, the
pairwise ADDP, the shifts by an immediate, and the element copies that name one lane.

The operand registers are the scalar b, h, s or d views of the vector registers.
"""

from .errors import DecodeError
from .operands import Immediate
from .registers import scalar, vector
from .simd_tables import (
    ELEMENT_LETTERS,
    NON_SATURATING_SHIFTS,
    SHIFT_LEFT,
    SHIFT_LEFT_UNSIGNED,
    SHIFT_RIGHT_SIGNED,
    SHIFT_RIGHT_UNSIGNED,
    SCALAR_ANY_SIZE,
    SCALAR_DOUBLE_ONLY,
    THREE_SAME_SIGNED,
    THREE_SAME_UNSIGNED,
)

SCALAR_TWO_MISC_SIGNED = {
    0b00011: 'suqadd',
    0b00111: 'sqabs',
    0b01000: 'cmgt',
    0b01001: 'cmeq',
    0b01010: 'cmlt',
    0b01011: 'abs',
}
SCALAR_TWO_MISC_UNSIGNED = {
    0b00011: 'usqadd',
    0b00111: 'sqneg',
    0b01000: 'cmge',
    0b01001: 'cmle',
    0b01011: 'neg',
}


def decode_scalar_simd(word):
    """
    Decode one Advanced SIMD scalar instruction.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the form is unallocated or not supported.
    """
    if ((word >> 24) & 0x1f) == 0b11110:
        if ((word >> 21) & 0x1):
            if ((word >> 10) & 0x1):
                return _three_same(word)
            if ((word >> 11) & 0x1):
                return _two_register_misc(word)
            raise DecodeError('unsupported scalar word {:08x}'.format(word))
        if ((word >> 10) & 0x1):
            return _copy(word)
        raise DecodeError('unsupported scalar word {:08x}'.format(word))
    if ((word >> 23) & 0x1) == 0 and ((word >> 10) & 0x1):
        return _shift(word)
    raise DecodeError('unsupported scalar word {:08x}'.format(word))


def _three_same(word):
    """
    Decode the scalar three-register integer forms.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the scalar operands.

    Raises:
        DecodeError: When the opcode is unallocated.
    """
    unsigned = ((word >> 29) & 0x1)
    opcode = ((word >> 11) & 0x1f)
    if opcode >= 0b11000:
        raise DecodeError('unsupported scalar floating point word {:08x}'.format(word))
    table = THREE_SAME_UNSIGNED if unsigned else THREE_SAME_SIGNED
    name = table.get(opcode)
    size = ((word >> 22) & 0x3)
    allowed = name in SCALAR_ANY_SIZE or name in SCALAR_DOUBLE_ONLY and size == 3
    if name is None or not allowed:
        raise DecodeError('unallocated scalar three-same word {:08x}'.format(word))
    width = 1 << size
    return name, (
        scalar((word & 0x1f), width),
        scalar(((word >> 5) & 0x1f), width),
        scalar(((word >> 16) & 0x1f), width),
    )


def _two_register_misc(word):
    """
    Decode the scalar two-register forms and the pairwise ADDP.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is unallocated.
    """
    unsigned = ((word >> 29) & 0x1)
    opcode = ((word >> 12) & 0x1f)
    size = ((word >> 22) & 0x3)
    rd = (word & 0x1f)
    rn = ((word >> 5) & 0x1f)
    if ((word >> 17) & 0x1f) == 0b11000:
        if opcode != 0b11011 or unsigned or size != 3:
            raise DecodeError('unallocated scalar pairwise word {:08x}'.format(word))
        return 'addp', (scalar(rd, 8), vector(rn, '2d'))
    if ((word >> 17) & 0x1f) != 0b10000:
        raise DecodeError('unallocated scalar word {:08x}'.format(word))
    table = SCALAR_TWO_MISC_UNSIGNED if unsigned else SCALAR_TWO_MISC_SIGNED
    name = table.get(opcode)
    if name is None:
        raise DecodeError('unallocated scalar two-register word {:08x}'.format(word))
    width = 1 << size
    if name in ('cmge', 'cmgt', 'cmeq', 'cmle', 'cmlt'):
        return name, (scalar(rd, width), scalar(rn, width), Immediate(0))
    return name, (scalar(rd, width), scalar(rn, width))


def _copy(word):
    """
    Decode the scalar element copy, which moves one lane into a scalar register.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the scalar destination and lane operands.

    Raises:
        DecodeError: When the copy is not the DUP form or the element size is unallocated.
    """
    if ((word >> 29) & 0x1) == 0 and ((word >> 11) & 0xf) == 0 and ((word >> 16) & 0x1f):
        imm5 = ((word >> 16) & 0x1f)
        size = (imm5 & -imm5).bit_length() - 1
        index = imm5 >> (size + 1)
        return 'mov', (scalar((word & 0x1f), 1 << size), vector(((word >> 5) & 0x1f), ELEMENT_LETTERS[size], index))
    raise DecodeError('unallocated scalar copy word {:08x}'.format(word))


def _shift(word):
    """
    Decode the scalar shifts by an immediate.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the scalar operands with the shift amount.

    Raises:
        DecodeError: When the shift is unallocated or the element size is missing.
    """
    unsigned = ((word >> 29) & 0x1)
    immh = ((word >> 19) & 0xf)
    if immh == 0:
        raise DecodeError('scalar shift without an element size in {:08x}'.format(word))
    value = (immh << 3) | ((word >> 16) & 0x7)
    opcode = ((word >> 11) & 0x1f)
    size = immh.bit_length() - 1
    esize = 8 << size
    if opcode in SHIFT_LEFT:
        name = (SHIFT_LEFT_UNSIGNED if unsigned else SHIFT_LEFT).get(opcode)
        amount = value - esize
    else:
        name = (SHIFT_RIGHT_UNSIGNED if unsigned else SHIFT_RIGHT_SIGNED).get(opcode)
        amount = 2 * esize - value
    if name is None or name in NON_SATURATING_SHIFTS and size != 3:
        raise DecodeError('unallocated scalar shift word {:08x}'.format(word))
    width = 1 << size
    return name, (scalar((word & 0x1f), width), scalar(((word >> 5) & 0x1f), width), Immediate(amount))
