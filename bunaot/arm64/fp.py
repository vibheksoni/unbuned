"""
Scalar floating point: conversions to and from integers and fixed point, moves to and
from general registers, one-, two- and three-source arithmetic, compares, the
conditional forms, and the immediate moves.

The precision comes from the type field: half, single or double. The register of each
operand follows from it, and the general register width from the sf bit.
"""

import struct

from .errors import DecodeError
from .names import CONDITIONS
from .operands import Condition, FloatImmediate, Immediate
from .registers import gpr, scalar, vector

TYPE_SIZES = {0: 4, 1: 8, 3: 2}
ONE_SOURCE_NAMES = {
    1: 'fabs',
    2: 'fneg',
    3: 'fsqrt',
    8: 'frintn',
    9: 'frintp',
    10: 'frintm',
    11: 'frintz',
    12: 'frinta',
    14: 'frintx',
    15: 'frinti',
}
TWO_SOURCE_NAMES = {
    0: 'fmul',
    1: 'fdiv',
    2: 'fadd',
    3: 'fsub',
    4: 'fmax',
    5: 'fmin',
    6: 'fmaxnm',
    7: 'fminnm',
    8: 'fnmul',
}
INTEGER_CONVERSIONS = {
    (0, 0): 'fcvtns',
    (0, 1): 'fcvtnu',
    (0, 4): 'fcvtas',
    (0, 5): 'fcvtau',
    (1, 0): 'fcvtps',
    (1, 1): 'fcvtpu',
    (2, 0): 'fcvtms',
    (2, 1): 'fcvtmu',
    (3, 0): 'fcvtzs',
    (3, 1): 'fcvtzu',
}
FIXED_CONVERSIONS = {(0, 2): 'scvtf', (0, 3): 'ucvtf', (3, 0): 'fcvtzs', (3, 1): 'fcvtzu'}
INTEGER_FLOAT_CONVERSIONS = {(0, 2): 'scvtf', (0, 3): 'ucvtf'}


def decode_scalar_fp(word):
    """
    Decode one scalar floating point instruction.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the instruction is unallocated or uses an unsupported form.
    """
    if ((word >> 29) & 0x1):
        raise DecodeError('unallocated scalar floating point word {:08x}'.format(word))
    if ((word >> 21) & 0x1) == 0:
        return _fixed_conversion(word)
    low = ((word >> 10) & 0x3f)
    if low == 0:
        return _integer_conversion(word)
    if ((word >> 31) & 0x1):
        raise DecodeError('unallocated scalar floating point word {:08x}'.format(word))
    if ((word >> 10) & 0x1f) == 0b10000:
        return _one_source(word)
    if ((word >> 14) & 0x3) == 0 and ((word >> 10) & 0xf) == 0b1000:
        return _compare(word)
    if ((word >> 10) & 0x7) == 0b100:
        return _immediate(word)
    if ((word >> 10) & 0x3) == 0b01:
        return _conditional_compare(word)
    if ((word >> 10) & 0x3) == 0b10:
        return _two_source(word)
    if ((word >> 10) & 0x3) == 0b11:
        return _conditional_select(word)
    raise DecodeError('unallocated scalar floating point word {:08x}'.format(word))


def decode_three_source(word):
    """
    Decode one scalar floating point multiply-add form.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the four register operands.

    Raises:
        DecodeError: When the precision field is unallocated.
    """
    if ((word >> 31) & 0x1) or ((word >> 29) & 0x1):
        raise DecodeError('unallocated three-source floating point word {:08x}'.format(word))
    size = _size(word)
    names = {(0, 0): 'fmadd', (0, 1): 'fmsub', (1, 0): 'fnmadd', (1, 1): 'fnmsub'}
    name = names[(((word >> 21) & 0x1), ((word >> 15) & 0x1))]
    return name, (
        scalar((word & 0x1f), size),
        scalar(((word >> 5) & 0x1f), size),
        scalar(((word >> 16) & 0x1f), size),
        scalar(((word >> 10) & 0x1f), size),
    )


def _size(word):
    """
    Read the precision of a scalar floating point word.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        int: The register size in bytes: 2, 4 or 8.

    Raises:
        DecodeError: When the type field is reserved.
    """
    code = ((word >> 22) & 0x3)
    if code not in TYPE_SIZES:
        raise DecodeError('reserved floating point type in {:08x}'.format(word))
    return TYPE_SIZES[code]


def _fixed_conversion(word):
    """
    Decode the conversions between floating point and fixed point, with the scale operand.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the rounding mode and opcode name no conversion.
    """
    is_64 = bool(((word >> 31) & 0x1))
    size = _size(word)
    key = (((word >> 19) & 0x3), ((word >> 16) & 0x7))
    name = FIXED_CONVERSIONS.get(key)
    if name is None:
        raise DecodeError('unallocated fixed conversion word {:08x}'.format(word))
    scale = ((word >> 10) & 0x3f)
    if not is_64 and scale < 32:
        raise DecodeError('fixed point scale out of range in {:08x}'.format(word))
    fraction = Immediate(64 - scale)
    if key[1] in (2, 3):
        return name, (scalar((word & 0x1f), size), gpr(((word >> 5) & 0x1f), is_64), fraction)
    return name, (gpr((word & 0x1f), is_64), scalar(((word >> 5) & 0x1f), size), fraction)


def _integer_conversion(word):
    """
    Decode the conversions between floating point and integer, and the FMOV moves to and from general registers.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the rounding mode and opcode name no operation.
    """
    is_64 = bool(((word >> 31) & 0x1))
    rmode = ((word >> 19) & 0x3)
    opcode = ((word >> 16) & 0x7)
    code = ((word >> 22) & 0x3)
    if opcode in (6, 7) and rmode == 0:
        return _move_general(word, is_64, code, opcode)
    if opcode in (6, 7) and rmode == 1 and code == 2 and is_64:
        return _move_top(word, opcode)
    if rmode == 3 and opcode == 6 and code == 1 and not is_64:
        return 'fjcvtzs', (gpr((word & 0x1f), False), scalar(((word >> 5) & 0x1f), 8))
    name = INTEGER_CONVERSIONS.get((rmode, opcode))
    if name is not None:
        size = _size(word)
        return name, (gpr((word & 0x1f), is_64), scalar(((word >> 5) & 0x1f), size))
    name = INTEGER_FLOAT_CONVERSIONS.get((rmode, opcode))
    if name is not None:
        size = _size(word)
        return name, (scalar((word & 0x1f), size), gpr(((word >> 5) & 0x1f), is_64))
    raise DecodeError('unallocated integer conversion word {:08x}'.format(word))


def _move_general(word, is_64, code, opcode):
    """
    Decode FMOV between a general register and a scalar floating point register of the same width.

    Args:
        word (int): The 32-bit instruction word.
        is_64 (bool): Whether the general register is the x view.
        code (int): The type field.
        opcode (int): The opcode field, 6 to move to a general register and 7 to move from it.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the width of the general register does not match the precision.
    """
    if code == 2:
        raise DecodeError('unallocated fmov word {:08x}'.format(word))
    size = TYPE_SIZES[code]
    if (size == 8) != is_64 and code != 3:
        raise DecodeError('fmov width mismatch in {:08x}'.format(word))
    if opcode == 6:
        return 'fmov', (gpr((word & 0x1f), is_64), scalar(((word >> 5) & 0x1f), size))
    return 'fmov', (scalar((word & 0x1f), size), gpr(((word >> 5) & 0x1f), is_64))


def _move_top(word, opcode):
    """
    Decode FMOV between a general register and the top half of a 128-bit vector register.

    Args:
        word (int): The 32-bit instruction word.
        opcode (int): 6 for the move out of the top half, 7 for the move into it.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    top = vector(((word >> 5) & 0x1f) if opcode == 6 else (word & 0x1f), 'd', 1)
    if opcode == 6:
        return 'fmov', (gpr((word & 0x1f), True), top)
    return 'fmov', (vector((word & 0x1f), 'd', 1), gpr(((word >> 5) & 0x1f), True))


def _one_source(word):
    """
    Decode the one-source operations: FMOV, FABS, FNEG, FSQRT, FCVT and the FRINT family.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is unallocated or the FCVT destination equals the source.
    """
    size = _size(word)
    opcode = ((word >> 15) & 0x3f)
    rd = (word & 0x1f)
    rn = ((word >> 5) & 0x1f)
    if opcode == 0:
        return 'fmov', (scalar(rd, size), scalar(rn, size))
    if opcode >> 2 == 1:
        destination = TYPE_SIZES.get(opcode & 3)
        if destination is None or destination == size:
            raise DecodeError('unallocated fcvt word {:08x}'.format(word))
        return 'fcvt', (scalar(rd, destination), scalar(rn, size))
    name = ONE_SOURCE_NAMES.get(opcode)
    if name is None:
        raise DecodeError('unallocated one-source floating point word {:08x}'.format(word))
    return name, (scalar(rd, size), scalar(rn, size))


def _two_source(word):
    """
    Decode the two-source arithmetic operations.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is unallocated.
    """
    size = _size(word)
    name = TWO_SOURCE_NAMES.get(((word >> 12) & 0xf))
    if name is None:
        raise DecodeError('unallocated two-source floating point word {:08x}'.format(word))
    return name, (
        scalar((word & 0x1f), size),
        scalar(((word >> 5) & 0x1f), size),
        scalar(((word >> 16) & 0x1f), size),
    )


def _compare(word):
    """
    Decode FCMP and FCMPE, with a register or zero as the second operand.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the register field is set for the compare-with-zero form, or the low bits are reserved.
    """
    size = _size(word)
    if (word & 0x7):
        raise DecodeError('unallocated compare word {:08x}'.format(word))
    name = 'fcmpe' if ((word >> 4) & 0x1) else 'fcmp'
    first = scalar(((word >> 5) & 0x1f), size)
    if ((word >> 3) & 0x1):
        if ((word >> 16) & 0x1f):
            raise DecodeError('compare with zero has a register in {:08x}'.format(word))
        return name, (first, FloatImmediate(0.0, size))
    return name, (first, scalar(((word >> 16) & 0x1f), size))


def _conditional_compare(word):
    """
    Decode FCCMP and FCCMPE.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    size = _size(word)
    name = 'fccmpe' if ((word >> 4) & 0x1) else 'fccmp'
    return name, (
        scalar(((word >> 5) & 0x1f), size),
        scalar(((word >> 16) & 0x1f), size),
        Immediate((word & 0xf)),
        Condition(CONDITIONS[((word >> 12) & 0xf)]),
    )


def _conditional_select(word):
    """
    Decode FCSEL.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    size = _size(word)
    return 'fcsel', (
        scalar((word & 0x1f), size),
        scalar(((word >> 5) & 0x1f), size),
        scalar(((word >> 16) & 0x1f), size),
        Condition(CONDITIONS[((word >> 12) & 0xf)]),
    )


def _immediate(word):
    """
    Decode FMOV with an eight-bit floating point constant.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the destination and constant operands.

    Raises:
        DecodeError: When the reserved bits of the form are set.
    """
    if ((word >> 5) & 0x1f):
        raise DecodeError('unallocated fmov immediate word {:08x}'.format(word))
    size = _size(word)
    value = expand_constant(((word >> 13) & 0xff), size)
    return 'fmov', (scalar((word & 0x1f), size), FloatImmediate(value, size))


def expand_constant(imm8, size):
    """
    Expand the eight-bit floating point constant of FMOV into its value.

    Args:
        imm8 (int): The eight-bit encoded constant.
        size (int): Size of the scalar register in bytes: 2, 4 or 8.

    Returns:
        float: The constant's value.
    """
    sign = (imm8 >> 7) & 1
    top = (imm8 >> 6) & 1
    low = imm8 & 0x3F
    if size == 8:
        exponent = ((1 - top) << 10) | ((0xFF if top else 0) << 2) | (low >> 4) & 3
        bits = (sign << 63) | (exponent << 52) | ((low & 0xF) << 48)
        return struct.unpack('<d', bits.to_bytes(8, 'little'))[0]
    if size == 4:
        exponent = ((1 - top) << 7) | ((0x1F if top else 0) << 2) | (low >> 4) & 3
        bits = (sign << 31) | (exponent << 23) | ((low & 0xF) << 19)
        return struct.unpack('<f', bits.to_bytes(4, 'little'))[0]
    exponent = ((1 - top) << 4) | ((0x3 if top else 0) << 2) | (low >> 4) & 3
    bits = (sign << 15) | (exponent << 10) | ((low & 0xF) << 6)
    return struct.unpack('<e', bits.to_bytes(2, 'little'))[0]
