"""
Advanced SIMD vector instructions: the modified immediates, the element copies, and the
shifts by an immediate. The arithmetic, permute and table forms are decoded by the
simd_arith and simd_permute modules and routed from here.

Each function returns the name capstone prints, including its aliases, and the
operands in ARM order.
"""

from .errors import DecodeError
from .fp import expand_constant
from .operands import FloatImmediate, Immediate, Name, Shift
from .registers import gpr, scalar, vector
from .simd_arith import decode_across_lanes, decode_indexed_element, decode_three_same, decode_two_register_misc
from .simd_permute import decode_extract, decode_permute, decode_table
from .simd_tables import (
    ARRANGEMENTS,
    ELEMENT_LETTERS,
    SHIFT_LEFT,
    SHIFT_LEFT_UNSIGNED,
    SHIFT_RIGHT_SIGNED,
    SHIFT_RIGHT_UNSIGNED,
)


def decode_vector(word):
    """
    Decode one Advanced SIMD vector instruction, selecting its form from the fixed bits.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the form is unallocated or not supported.
    """
    if ((word >> 24) & 0x1f) == 0b01111:
        if ((word >> 19) & 0x1f) == 0 and ((word >> 10) & 0x1):
            return _modified_immediate(word)
        if ((word >> 10) & 0x1):
            if ((word >> 23) & 0x1):
                raise DecodeError('unallocated shift word {:08x}'.format(word))
            return _shift_immediate(word)
        return decode_indexed_element(word)
    if ((word >> 21) & 0x1) == 0:
        return _no_bit21(word)
    if ((word >> 10) & 0x1):
        return decode_three_same(word)
    if ((word >> 11) & 0x1) and ((word >> 17) & 0x1f) == 0b10000:
        return decode_two_register_misc(word)
    if ((word >> 11) & 0x1) and ((word >> 17) & 0x1f) == 0b11000:
        return decode_across_lanes(word)
    raise DecodeError('unsupported vector word {:08x}'.format(word))


def _no_bit21(word):
    """
    Dispatch the vector forms whose bit 21 is clear: copy, permute, TBL, TBX and EXT.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the form is unallocated.
    """
    if ((word >> 10) & 0x1):
        if ((word >> 21) & 0x7) or ((word >> 15) & 0x1):
            raise DecodeError('unallocated copy word {:08x}'.format(word))
        return _copy(word)
    if ((word >> 15) & 0x1) or ((word >> 22) & 0x3):
        raise DecodeError('unallocated vector word {:08x}'.format(word))
    if ((word >> 29) & 0x1):
        return decode_extract(word)
    if ((word >> 11) & 0x1):
        return decode_permute(word)
    return decode_table(word)


def arrangement_of(quad, size):
    """
    Name the arrangement of a vector from its Q bit and element size field.

    Args:
        quad (int): The Q bit: 0 for the 64-bit form, 1 for the 128-bit form.
        size (int): The size field: 0 for bytes, 1 for halves, 2 for words, 3 for doublewords.

    Returns:
        str: The arrangement, such as `16b` or `2s`.
    """
    return ARRANGEMENTS[quad][size]


def _copy(word):
    """
    Decode DUP, SMOV, UMOV and INS, which move elements between vectors and general registers.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the element index or the register width is out of range.
    """
    quad = ((word >> 30) & 0x1)
    op = ((word >> 29) & 0x1)
    imm5 = ((word >> 16) & 0x1f)
    imm4 = ((word >> 11) & 0xf)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    if imm5 == 0:
        raise DecodeError('copy without an element size in {:08x}'.format(word))
    size = (imm5 & -imm5).bit_length() - 1
    if size > 3:
        raise DecodeError('copy without an element size in {:08x}'.format(word))
    letter = ELEMENT_LETTERS[size]
    index = imm5 >> (size + 1)
    if op:
        if not quad:
            raise DecodeError('element insert on a 64-bit vector in {:08x}'.format(word))
        return 'mov', (vector(rd, letter, index), vector(rn, letter, imm4 >> size))
    if imm4 == 0:
        return 'dup', (vector(rd, arrangement_of(quad, size)), vector(rn, letter, index))
    if imm4 == 1:
        return 'dup', (vector(rd, arrangement_of(quad, size)), gpr(rn, size == 3))
    if imm4 == 3:
        return 'mov', (vector(rd, letter, index), gpr(rn, size == 3))
    if imm4 == 5 and size < 3:
        return 'smov', (gpr(rd, bool(quad)), vector(rn, letter, index))
    if imm4 == 7 and (size == 2 and not quad or size == 3 and quad):
        return 'mov', (gpr(rd, size == 3), vector(rn, letter, index))
    if imm4 == 7:
        return 'umov', (gpr(rd, size == 3), vector(rn, letter, index))
    raise DecodeError('unallocated copy word {:08x}'.format(word))


def _modified_immediate(word):
    """
    Decode MOVI, MVNI, ORR and BIC with an immediate, and the floating point FMOV of a vector.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the combination of op and cmode is unallocated.
    """
    quad = ((word >> 30) & 0x1)
    op = ((word >> 29) & 0x1)
    cmode = ((word >> 12) & 0xf)
    imm8 = (((word >> 16) & 0x7) << 5) | ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    if (cmode & 1) == 0 and cmode < 8:
        return _shifted_immediate(quad, op, imm8, rd, 'movi', 'mvni', 2, 8 * ((cmode >> 1) & 3))
    if (cmode & 0b1101) == 0b1000:
        return _shifted_immediate(quad, op, imm8, rd, 'movi', 'mvni', 1, 8 * ((cmode >> 1) & 1))
    if cmode & 1 and cmode < 8:
        return _logical_immediate(quad, op, imm8, rd, 2, 8 * ((cmode >> 1) & 3))
    if (cmode & 0b1101) == 0b1001:
        return _logical_immediate(quad, op, imm8, rd, 1, 8 * ((cmode >> 1) & 1))
    if cmode in (12, 13):
        shift = 8 if cmode == 12 else 16
        arrangement = ARRANGEMENTS[quad][2]
        return ('mvni' if op else 'movi'), (vector(rd, arrangement), Immediate(imm8), Shift('msl', shift))
    if cmode == 14:
        return _byte_immediate(quad, op, imm8, rd)
    if cmode == 15:
        return _float_immediate(quad, op, imm8, rd)
    raise DecodeError('unallocated modified immediate {:08x}'.format(word))


def _shifted_immediate(quad, op, imm8, rd, direct, inverse, size, amount):
    """
    Build MOVI or MVNI with an optional shift of the byte, the halfword or the word.

    Args:
        quad (int): The Q bit.
        op (int): The op bit, 1 for the inverted form.
        imm8 (int): The eight-bit immediate.
        rd (int): Destination number.
        direct (str): Name for op 0.
        inverse (str): Name for op 1.
        size (int): 2 for the word arrangement, 1 for the halfword one.
        amount (int): Shift in bits, zero for none.

    Returns:
        tuple: The mnemonic and the operands.
    """
    arrangement = ARRANGEMENTS[quad][size]
    name = inverse if op else direct
    if amount:
        return name, (vector(rd, arrangement), Immediate(imm8), Shift('lsl', amount))
    return name, (vector(rd, arrangement), Immediate(imm8))


def _logical_immediate(quad, op, imm8, rd, size, amount):
    """
    Build ORR or BIC with an immediate and an optional shift.

    Args:
        quad (int): The Q bit.
        op (int): The op bit, 1 for BIC.
        imm8 (int): The eight-bit immediate.
        rd (int): Destination number.
        size (int): 2 for the word arrangement, 1 for the halfword one.
        amount (int): Shift in bits, zero for none.

    Returns:
        tuple: The mnemonic and the operands.
    """
    arrangement = ARRANGEMENTS[quad][size]
    name = 'bic' if op else 'orr'
    if amount:
        return name, (vector(rd, arrangement), Immediate(imm8), Shift('lsl', amount))
    return name, (vector(rd, arrangement), Immediate(imm8))


def _byte_immediate(quad, op, imm8, rd):
    """
    Build MOVI with a byte immediate, or with a 64-bit immediate of one bit per byte.

    Args:
        quad (int): The Q bit.
        op (int): The op bit, 1 for the 64-bit form.
        imm8 (int): The eight-bit immediate.
        rd (int): Destination number.

    Returns:
        tuple: The mnemonic and the operands.
    """
    if not op:
        return 'movi', (vector(rd, ARRANGEMENTS[quad][0]), Immediate(imm8))
    value = 0
    for bit in range(8):
        if imm8 >> bit & 1:
            value |= 0xFF << (8 * bit)
    if not quad:
        return 'movi', (scalar(rd, 8), Name(_wide_immediate_text(value)))
    return 'movi', (vector(rd, ARRANGEMENTS[1][3]), Name(_wide_immediate_text(value)))


def _wide_immediate_text(value):
    """
    Spell the 64-bit byte mask of a MOVI as capstone does, zero-padded in hex.

    Args:
        value (int): The 64-bit value of the mask.

    Returns:
        str: `#` followed by the padded hex digits.
    """
    if value == 0:
        return '#' + '0' * 16
    return '#0x{:014x}'.format(value)


def _float_immediate(quad, op, imm8, rd):
    """
    Build the FMOV of a vector with a floating point constant.

    Args:
        quad (int): The Q bit.
        op (int): The op bit, 1 for the double form, which needs the full register.
        imm8 (int): The eight-bit immediate.
        rd (int): Destination number.

    Returns:
        tuple: The mnemonic and the operands.

    Raises:
        DecodeError: When the double form is used with the half register.
    """
    if op:
        if not quad:
            raise DecodeError('fmov of a 1d vector constant')
        return 'fmov', (vector(rd, '2d'), FloatImmediate(expand_constant(imm8, 8), 8))
    return 'fmov', (vector(rd, ARRANGEMENTS[quad][2]), FloatImmediate(expand_constant(imm8, 4), 4))


def _shift_immediate(word):
    """
    Decode the vector shifts by an immediate, including the widening and narrowing forms.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the element size or the shift amount is unallocated.
    """
    quad = ((word >> 30) & 0x1)
    unsigned = ((word >> 29) & 0x1)
    immh = ((word >> 19) & 0xf)
    if immh == 0:
        raise DecodeError('shift without an element size in {:08x}'.format(word))
    value = (immh << 3) | ((word >> 16) & 0x7)
    opcode = ((word >> 11) & 0x1f)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    size = immh.bit_length() - 1
    esize = 8 << size
    if opcode in (0b10100, 0b10000):
        return _long_or_narrow_shift(word, quad, unsigned, opcode, size, value - esize, rd, rn)
    if size == 3 and not quad:
        raise DecodeError('shift of a 1d vector in {:08x}'.format(word))
    if opcode in SHIFT_LEFT:
        name = (SHIFT_LEFT_UNSIGNED if unsigned else SHIFT_LEFT).get(opcode)
        amount = value - esize
    else:
        name = (SHIFT_RIGHT_UNSIGNED if unsigned else SHIFT_RIGHT_SIGNED).get(opcode)
        amount = 2 * esize - value
    if name is None:
        raise DecodeError('unallocated shift word {:08x}'.format(word))
    arrangement = ARRANGEMENTS[quad][size]
    return name, (vector(rd, arrangement), vector(rn, arrangement), Immediate(amount))


def _long_or_narrow_shift(word, quad, unsigned, opcode, size, left_amount, rd, rn):
    """
    Decode SSHLL, USHLL, SHRN and their second-half forms.

    Args:
        word (int): The 32-bit instruction word.
        quad (int): The Q bit, which selects the second half of the source.
        unsigned (int): The U bit.
        opcode (int): The opcode field, 0b10100 for the long and 0b10000 for the narrow form.
        size (int): The source element size field, before widening.
        left_amount (int): Shift for the long form, computed from the source element size.
        rd (int): Destination number.
        rn (int): Source number.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the form is unallocated for the element size.
    """
    suffix = '2' if quad else ''
    if opcode == 0b10100:
        if size == 3:
            raise DecodeError('unallocated long shift word {:08x}'.format(word))
        name = 'ushll' if unsigned else 'sshll'
        destination = vector(rd, ARRANGEMENTS[1][size + 1])
        source = vector(rn, ARRANGEMENTS[quad][size])
        return name + suffix, (destination, source, Immediate(left_amount))
    if unsigned:
        raise DecodeError('unallocated narrowing shift word {:08x}'.format(word))
    if size == 3:
        raise DecodeError('unallocated narrowing shift word {:08x}'.format(word))
    return 'shrn' + suffix, (
        vector(rd, ARRANGEMENTS[quad][size]),
        vector(rn, ARRANGEMENTS[1][size + 1]),
        Immediate((8 << size + 1) - ((((word >> 19) & 0xf) << 3) | ((word >> 16) & 0x7))),
    )
