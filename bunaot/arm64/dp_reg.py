"""
Data processing with register operands: logical and add/subtract forms with shifted
or extended registers, carry arithmetic, conditional compare and select, and the
one-, two- and three-source operations.

Each function returns the name capstone prints, including its aliases, and the
operands in ARM order.
"""

from .errors import DecodeError
from .names import CONDITIONS
from .operands import Condition, Immediate, Shift
from .registers import gpr

LOGICAL_NAMES = ('and', 'bic', 'orr', 'orn', 'eor', 'eon', 'ands', 'bics')
ADD_SUB_NAMES = ('add', 'adds', 'sub', 'subs')
SHIFT_NAMES = ('lsl', 'lsr', 'asr', 'ror')
EXTEND_NAMES = ('uxtb', 'uxth', 'uxtw', 'uxtx', 'sxtb', 'sxth', 'sxtw', 'sxtx')
ONE_SOURCE_NAMES = {0: 'rbit', 1: 'rev16', 4: 'clz', 5: 'cls'}
TWO_SOURCE_NAMES = {2: 'udiv', 3: 'sdiv', 8: 'lsl', 9: 'lsr', 10: 'asr', 11: 'ror'}
INVERTED = {
    'eq': 'ne',
    'ne': 'eq',
    'hs': 'lo',
    'lo': 'hs',
    'mi': 'pl',
    'pl': 'mi',
    'vs': 'vc',
    'vc': 'vs',
    'hi': 'ls',
    'ls': 'hi',
    'ge': 'lt',
    'lt': 'ge',
    'gt': 'le',
    'le': 'gt',
    'al': 'nv',
    'nv': 'al',
}
ALWAYS = ('al', 'nv')


def decode_dp_register(word, address):
    """
    Decode one data processing instruction with register operands.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction, unused by this group.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the instruction is unallocated or uses an unsupported form.
    """
    key = ((word >> 24) & 0x1f)
    if key == 0b01010:
        return _logical_shifted(word)
    if key == 0b01011:
        if ((word >> 21) & 0x1):
            return _add_sub_extended(word)
        return _add_sub_shifted(word)
    if key == 0b11010:
        return _register_group_11010(word)
    if key == 0b11011:
        return _multiply(word)
    raise DecodeError('unallocated data processing word {:08x}'.format(word))


def _register_group_11010(word):
    """
    Dispatch the group whose bits 28 to 21 select carry arithmetic, conditional compare or select, or 2 and 1 source.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When bits 28 to 21 match no allocated form.
    """
    key = ((word >> 21) & 0xff)
    if key == 0b11010000:
        return _add_sub_carry(word)
    if key == 0b11010010:
        return _conditional_compare(word)
    if key == 0b11010100:
        return _conditional_select(word)
    if key == 0b11010110:
        if ((word >> 30) & 0x1):
            return _one_source(word)
        return _two_source(word)
    raise DecodeError('unallocated data processing word {:08x}'.format(word))


def _shift_operand(word):
    """
    Read the shift of a shifted register operand, which prints only when it is not `lsl #0`.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The empty tuple, or the Shift operand.
    """
    kind = SHIFT_NAMES[((word >> 22) & 0x3)]
    amount = ((word >> 10) & 0x3f)
    if kind == 'lsl' and amount == 0:
        return ()
    return (Shift(kind, amount),)


def _logical_shifted(word):
    """
    Decode the logical shifted register forms, with the mov, mvn and tst aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When a 32-bit form shifts by 32 or more.
    """
    is_64 = bool(((word >> 31) & 0x1))
    if not is_64 and ((word >> 15) & 0x1):
        raise DecodeError('shift amount out of range in {:08x}'.format(word))
    selector = ((word >> 29) & 0x3) * 2 + ((word >> 21) & 0x1)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    rm = ((word >> 16) & 0x1f)
    destination = gpr(rd, is_64)
    source = gpr(rn, is_64)
    operand = gpr(rm, is_64)
    shift = _shift_operand(word)
    if selector == 2 and rn == 31 and not shift:
        return 'mov', (destination, operand)
    if selector == 3 and rn == 31:
        return 'mvn', (destination, operand) + shift
    if selector == 6 and rd == 31:
        return 'tst', (source, operand) + shift
    return LOGICAL_NAMES[selector], (destination, source, operand) + shift


def _add_sub_shifted(word):
    """
    Decode ADD, ADDS, SUB and SUBS with a shifted register, with the cmp, cmn, neg and negs aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the shift type is reserved.
    """
    is_64 = bool(((word >> 31) & 0x1))
    if ((word >> 22) & 0x3) == 3 or not is_64 and ((word >> 15) & 0x1):
        raise DecodeError('reserved shift in {:08x}'.format(word))
    selector = ((word >> 29) & 0x3)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    source = gpr(rn, is_64)
    operand = gpr(((word >> 16) & 0x1f), is_64)
    shift = _shift_operand(word)
    sets_flags = selector & 1
    if sets_flags and rd == 31:
        name = 'cmn' if selector == 1 else 'cmp'
        return name, (source, operand) + shift
    if selector == 2 and rn == 31:
        return 'neg', (gpr(rd, is_64), operand) + shift
    if selector == 3 and rn == 31:
        return 'negs', (gpr(rd, is_64), operand) + shift
    return ADD_SUB_NAMES[selector], (gpr(rd, is_64), source, operand) + shift


def _add_sub_extended(word):
    """
    Decode ADD, ADDS, SUB and SUBS with an extended register, with the cmp and cmn aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the reserved bits are set or the shift amount is above four.
    """
    is_64 = bool(((word >> 31) & 0x1))
    if ((word >> 22) & 0x3):
        raise DecodeError('reserved extended add/sub word {:08x}'.format(word))
    amount = ((word >> 10) & 0x7)
    if amount > 4:
        raise DecodeError('extended register shift above four in {:08x}'.format(word))
    selector = ((word >> 29) & 0x3)
    option = ((word >> 13) & 0x7)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    sets_flags = selector & 1
    extend_is_64 = option in (3, 7) and is_64
    operand = gpr(((word >> 16) & 0x1f), extend_is_64)
    source = gpr(rn, is_64, stack=True)
    lsl_form = is_64 and option == 3 or not is_64 and option == 2
    stack_form = rn == 31 or rd == 31 and not sets_flags
    if sets_flags and rd == 31:
        compare_shift = () if lsl_form and not amount else _extend_shift(option, amount, lsl_form and stack_form)
        return ('cmn' if selector == 1 else 'cmp'), (source, operand) + compare_shift
    destination = gpr(rd, is_64, stack=not sets_flags)
    if lsl_form and stack_form and not amount:
        return ADD_SUB_NAMES[selector], (destination, source, operand)
    return ADD_SUB_NAMES[selector], (destination, source, operand) + _extend_shift(option, amount, lsl_form and stack_form)


def _extend_shift(option, amount, as_lsl):
    """
    Spell the extension of an extended register operand, which prints as lsl when a stack pointer is involved.

    Args:
        option (int): The option field, 0 to 7.
        amount (int): The left shift amount, 0 to 4.
        as_lsl (bool): True when the extension is the unsigned form of the register width and prints as lsl.

    Returns:
        tuple: The Shift operand.
    """
    name = 'lsl' if as_lsl else EXTEND_NAMES[option]
    return (Shift(name, amount or None),)


def _add_sub_carry(word):
    """
    Decode ADC, ADCS, SBC and SBCS, with the ngc and ngcs aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode bits below the register field are not zero.
    """
    if ((word >> 10) & 0x3f):
        raise DecodeError('unallocated add with carry word {:08x}'.format(word))
    is_64 = bool(((word >> 31) & 0x1))
    selector = ((word >> 29) & 0x3)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    operand = gpr(((word >> 16) & 0x1f), is_64)
    if (selector & 2) == 0:
        name = 'adcs' if selector & 1 else 'adc'
    else:
        name = 'sbcs' if selector & 1 else 'sbc'
    if name in ('sbc', 'sbcs') and rn == 31:
        return ('ngcs' if name == 'sbcs' else 'ngc'), (gpr(rd, is_64), operand)
    return name, (gpr(rd, is_64), gpr(rn, is_64), operand)


def _conditional_compare(word):
    """
    Decode CCMP and CCMN with a register or a five-bit immediate operand.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the S bit is clear or the bit ten is set.
    """
    if not ((word >> 29) & 0x1) or ((word >> 10) & 0x1) or ((word >> 4) & 0x1):
        raise DecodeError('unallocated conditional compare word {:08x}'.format(word))
    is_64 = bool(((word >> 31) & 0x1))
    name = 'ccmp' if ((word >> 30) & 0x1) else 'ccmn'
    if ((word >> 11) & 0x1):
        operand = Immediate(((word >> 16) & 0x1f))
    else:
        operand = gpr(((word >> 16) & 0x1f), is_64)
    return name, (
        gpr(((word >> 5) & 0x1f), is_64),
        operand,
        Immediate((word & 0xf)),
        Condition(CONDITIONS[((word >> 12) & 0xf)]),
    )


def _conditional_select(word):
    """
    Decode CSEL, CSINC, CSINV and CSNEG, with the cset, csetm, cinc, cinv and cneg aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the S bit is set.
    """
    if ((word >> 29) & 0x1) or ((word >> 11) & 0x1):
        raise DecodeError('unallocated conditional select word {:08x}'.format(word))
    is_64 = bool(((word >> 31) & 0x1))
    selector = ((word >> 30) & 0x1) * 2 + ((word >> 10) & 0x1)
    condition = CONDITIONS[((word >> 12) & 0xf)]
    rn = ((word >> 5) & 0x1f)
    rm = ((word >> 16) & 0x1f)
    rd = (word & 0x1f)
    destination = gpr(rd, is_64)
    inverted = Condition(INVERTED[condition])
    if selector == 0:
        return 'csel', (destination, gpr(rn, is_64), gpr(rm, is_64), Condition(condition))
    same = rn == rm and condition not in ALWAYS
    if selector == 1:
        if same and rn == 31:
            return 'cset', (destination, inverted)
        if same:
            return 'cinc', (destination, gpr(rn, is_64), inverted)
        return 'csinc', (destination, gpr(rn, is_64), gpr(rm, is_64), Condition(condition))
    if selector == 2:
        if same and rn == 31:
            return 'csetm', (destination, inverted)
        if same:
            return 'cinv', (destination, gpr(rn, is_64), inverted)
        return 'csinv', (destination, gpr(rn, is_64), gpr(rm, is_64), Condition(condition))
    if same:
        return 'cneg', (destination, gpr(rn, is_64), inverted)
    return 'csneg', (destination, gpr(rn, is_64), gpr(rm, is_64), Condition(condition))


def _two_source(word):
    """
    Decode the two-source operations: the variable shifts, UDIV and SDIV.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is not one of the decoded two-source forms.
    """
    if ((word >> 29) & 0x1):
        raise DecodeError('unallocated two-source word {:08x}'.format(word))
    name = TWO_SOURCE_NAMES.get(((word >> 10) & 0x3f))
    if name is None:
        raise DecodeError('unallocated two-source word {:08x}'.format(word))
    is_64 = bool(((word >> 31) & 0x1))
    return name, (
        gpr((word & 0x1f), is_64),
        gpr(((word >> 5) & 0x1f), is_64),
        gpr(((word >> 16) & 0x1f), is_64),
    )


def _one_source(word):
    """
    Decode the one-source operations: RBIT, REV, REV16, REV32, CLZ and CLS.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the fields are reserved or the opcode is unallocated for the width.
    """
    if ((word >> 29) & 0x1) or ((word >> 16) & 0x1f):
        raise DecodeError('unallocated one-source word {:08x}'.format(word))
    is_64 = bool(((word >> 31) & 0x1))
    opcode = ((word >> 10) & 0x3f)
    if opcode == 2:
        name = 'rev32' if is_64 else 'rev'
    elif opcode == 3:
        if not is_64:
            raise DecodeError('unallocated one-source word {:08x}'.format(word))
        name = 'rev'
    else:
        name = ONE_SOURCE_NAMES.get(opcode)
    if name is None:
        raise DecodeError('unallocated one-source word {:08x}'.format(word))
    return name, (gpr((word & 0x1f), is_64), gpr(((word >> 5) & 0x1f), is_64))


def _multiply(word):
    """
    Decode the three-source operations: multiply-add and multiply-subtract, with the mul, mneg and long forms, and the high multiplies.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the fields are reserved or name no allocated operation.
    """
    if ((word >> 29) & 0x3):
        raise DecodeError('unallocated three-source word {:08x}'.format(word))
    is_64 = bool(((word >> 31) & 0x1))
    op31 = ((word >> 21) & 0x7)
    subtract = ((word >> 15) & 0x1)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    rm = ((word >> 16) & 0x1f)
    ra = ((word >> 10) & 0x1f)
    if op31 == 0:
        return _plain_multiply(is_64, subtract, rd, rn, rm, ra)
    if op31 in (1, 5):
        if not is_64:
            raise DecodeError('unallocated long multiply word {:08x}'.format(word))
        return _long_multiply(op31 == 5, subtract, rd, rn, rm, ra)
    if op31 in (2, 6) and not subtract and is_64:
        name = 'smulh' if op31 == 2 else 'umulh'
        return name, (gpr(rd, True), gpr(rn, True), gpr(rm, True))
    raise DecodeError('unallocated three-source word {:08x}'.format(word))


def _plain_multiply(is_64, subtract, rd, rn, rm, ra):
    """
    Decode MADD and MSUB, with the mul and mneg aliases.

    Args:
        is_64 (bool): True for the x registers.
        subtract (int): The o0 bit, 1 for MSUB.
        rd (int): Destination number.
        rn (int): First source number.
        rm (int): Second source number.
        ra (int): Accumulator number, 31 for none.

    Returns:
        tuple: The mnemonic and the operands.
    """
    destination = gpr(rd, is_64)
    first = gpr(rn, is_64)
    second = gpr(rm, is_64)
    if ra == 31:
        return ('mneg' if subtract else 'mul'), (destination, first, second)
    name = 'msub' if subtract else 'madd'
    return name, (destination, first, second, gpr(ra, is_64))


def _long_multiply(unsigned, subtract, rd, rn, rm, ra):
    """
    Decode the widening multiply-add and multiply-subtract forms, with the long-multiply aliases.

    Args:
        unsigned (bool): True for the unsigned forms.
        subtract (int): The o0 bit, 1 for the subtracting form.
        rd (int): Destination number.
        rn (int): First source number, a w register.
        rm (int): Second source number, a w register.
        ra (int): Accumulator number, 31 for none.

    Returns:
        tuple: The mnemonic and the operands.
    """
    prefix = 'u' if unsigned else 's'
    first = gpr(rn, False)
    second = gpr(rm, False)
    destination = gpr(rd, True)
    if ra == 31:
        name = prefix + ('mnegl' if subtract else 'mull')
        return name, (destination, first, second)
    name = prefix + ('msubl' if subtract else 'maddl')
    return name, (destination, first, second, gpr(ra, True))

