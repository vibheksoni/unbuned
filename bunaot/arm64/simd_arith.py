"""
Advanced SIMD vector arithmetic: the three-register, two-register miscellaneous, across-lanes and by-element forms.

Each function returns the name capstone prints, including its aliases, and the operands in ARM order.
"""

from .errors import DecodeError
from .operands import Immediate
from .registers import scalar, vector
from .simd_tables import (
    ACROSS_LANES,
    ARRANGEMENTS,
    ELEMENT_FLOAT,
    ELEMENT_INTEGER,
    ELEMENT_LETTERS,
    FLOAT_THREE_SAME,
    LOGICAL_SIGNED,
    LOGICAL_UNSIGNED,
    LONG_ARRANGEMENTS,
    THREE_SAME_SIGNED,
    THREE_SAME_UNSIGNED,
    TWO_MISC_LONG,
    TWO_MISC_SIGNED,
    TWO_MISC_UNSIGNED,
    TWO_MISC_UNSIGNED_ZERO,
    HALF_OR_WORD_ONLY,
    WIDE_ONLY_MULTIPLY,
)

def decode_three_same(word):
    """
    Decode the vector three-register forms: integer, logical and floating point.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the three register operands.

    Raises:
        DecodeError: When the opcode is unallocated.
    """
    quad = ((word >> 30) & 0x1)
    unsigned = ((word >> 29) & 0x1)
    size = ((word >> 22) & 0x3)
    opcode = ((word >> 11) & 0x1f)
    rm = ((word >> 16) & 0x1f)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    if opcode >= 0b11000:
        name = FLOAT_THREE_SAME.get((unsigned, opcode, ((word >> 23) & 0x1)))
        if name is None or (size & 1 and not quad):
            raise DecodeError('unallocated floating point vector word {:08x}'.format(word))
        arrangement = ARRANGEMENTS[quad][3 if size & 1 else 2]
        return name, (vector(rd, arrangement), vector(rn, arrangement), vector(rm, arrangement))
    if opcode == 0b00011:
        names = LOGICAL_UNSIGNED if unsigned else LOGICAL_SIGNED
        name = names[size]
        arrangement = ARRANGEMENTS[quad][0]
        if name == 'orr' and rn == rm:
            return 'mov', (vector(rd, arrangement), vector(rn, arrangement))
        return name, (vector(rd, arrangement), vector(rn, arrangement), vector(rm, arrangement))
    table = THREE_SAME_UNSIGNED if unsigned else THREE_SAME_SIGNED
    name = table.get(opcode)
    if name is None or name in WIDE_ONLY_MULTIPLY and size == 3 or name in HALF_OR_WORD_ONLY and size in (0, 3) or name == 'pmul' and size:
        raise DecodeError('unallocated vector three-same word {:08x}'.format(word))
    if size == 3 and not quad:
        raise DecodeError('integer three-same on a 1d vector in {:08x}'.format(word))
    arrangement = ARRANGEMENTS[quad][size]
    return name, (vector(rd, arrangement), vector(rn, arrangement), vector(rm, arrangement))


def decode_two_register_misc(word):
    """
    Decode the vector two-register miscellaneous forms, the widening pairwise adds and the narrowing moves.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is unallocated or a floating point form.
    """
    quad = ((word >> 30) & 0x1)
    unsigned = ((word >> 29) & 0x1)
    size = ((word >> 22) & 0x3)
    opcode = ((word >> 12) & 0x1f)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    if opcode >= 0b11000:
        raise DecodeError('unsupported vector floating point word {:08x}'.format(word))
    source = ARRANGEMENTS[quad][size]
    if opcode in TWO_MISC_LONG:
        name = TWO_MISC_UNSIGNED[opcode] if unsigned else TWO_MISC_SIGNED[opcode]
        return name, (vector(rd, LONG_ARRANGEMENTS[source]), vector(rn, source))
    if opcode in (0b10010, 0b10100):
        name = TWO_MISC_UNSIGNED[opcode] if unsigned else TWO_MISC_SIGNED[opcode]
        narrow = ARRANGEMENTS[quad][size]
        wide = ARRANGEMENTS[1][size + 1]
        return name + ('2' if quad else ''), (vector(rd, narrow), vector(rn, wide))
    if opcode == 0b00101:
        if unsigned:
            name = 'rbit' if size == 1 else 'not'
        else:
            name = 'cnt'
        return name, (vector(rd, source), vector(rn, source))
    if opcode == 0b00001 and not unsigned:
        return 'rev16', (vector(rd, source), vector(rn, source))
    if opcode in TWO_MISC_UNSIGNED_ZERO and unsigned:
        return TWO_MISC_UNSIGNED_ZERO[opcode], (vector(rd, source), vector(rn, source), Immediate(0))
    if opcode in (0b01000, 0b01001, 0b01010) and not unsigned:
        zero_names = {0b01000: 'cmgt', 0b01001: 'cmeq', 0b01010: 'cmlt'}
        return zero_names[opcode], (vector(rd, source), vector(rn, source), Immediate(0))
    table = TWO_MISC_UNSIGNED if unsigned else TWO_MISC_SIGNED
    name = table.get(opcode)
    if name is None:
        raise DecodeError('unallocated vector two-register word {:08x}'.format(word))
    return name, (vector(rd, source), vector(rn, source))


def decode_across_lanes(word):
    """
    Decode the across-lanes reductions: ADDV, the maximum and minimum, and the widening sums.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the scalar destination and the vector source.

    Raises:
        DecodeError: When the opcode is unallocated for the U bit.
    """
    quad = ((word >> 30) & 0x1)
    unsigned = ((word >> 29) & 0x1)
    size = ((word >> 22) & 0x3)
    opcode = ((word >> 12) & 0x1f)
    name = ACROSS_LANES.get((unsigned, opcode))
    if name is None:
        raise DecodeError('unallocated across-lanes word {:08x}'.format(word))
    widen = name.endswith('lv') and name != 'addv'
    width = (1 << size) * (2 if widen else 1)
    source = ARRANGEMENTS[quad][size]
    return name, (scalar((word & 0x1f), width), vector(((word >> 5) & 0x1f), source))


def decode_indexed_element(word):
    """
    Decode the by-element multiplies: MUL, MLA, MLS, FMLA, FMLS, FMUL and FMULX.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the destination, source and indexed operands.

    Raises:
        DecodeError: When the element size or the opcode is unallocated.
    """
    quad = ((word >> 30) & 0x1)
    unsigned = ((word >> 29) & 0x1)
    size = ((word >> 22) & 0x3)
    opcode = ((word >> 12) & 0xf)
    high = ((word >> 11) & 0x1)
    low = ((word >> 21) & 0x1)
    middle = ((word >> 20) & 0x1)
    rm_low = ((word >> 16) & 0xf)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    if opcode in (0b0001, 0b0101, 0b1001):
        name = ELEMENT_FLOAT.get((unsigned, opcode))
        if name is None or size == 1:
            raise DecodeError('unallocated element word {:08x}'.format(word))
        if size == 0:
            arrangement, letter = ARRANGEMENTS[quad][1], 'h'
            index, number = (high << 2) | (low << 1) | middle, rm_low
        elif size == 2:
            arrangement, letter = ARRANGEMENTS[quad][2], 's'
            index, number = (high << 1) | low, (middle << 4) | rm_low
        else:
            if not quad:
                raise DecodeError('double element on a 64-bit vector in {:08x}'.format(word))
            arrangement, letter = '2d', 'd'
            index, number = high, (middle << 4) | rm_low
    else:
        name = ELEMENT_INTEGER.get((unsigned, opcode))
        if name is None or size not in (1, 2):
            raise DecodeError('unallocated element word {:08x}'.format(word))
        arrangement, letter = ARRANGEMENTS[quad][size], ELEMENT_LETTERS[size]
        if size == 1:
            index, number = (high << 2) | (low << 1) | middle, rm_low
        else:
            index, number = (high << 1) | low, (middle << 4) | rm_low
    return name, (
        vector(rd, arrangement),
        vector(rn, arrangement),
        vector(number, letter, index),
    )

