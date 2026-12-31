"""
Data processing with an immediate operand: PC-relative addressing, add and subtract,
logical immediates, move wide, bitfield moves and extract.

Each function returns the name capstone prints, including its aliases, and the
operands in ARM order.
"""

from .bitmasks import expand
from .bits import MASK64, signed
from .errors import DecodeError
from .operands import Immediate, Shift
from .registers import gpr

LOGICAL_NAMES = ('and', 'orr', 'eor', 'ands')
MOVE_WIDE_NAMES = ('movn', None, 'movz', 'movk')
ADD_SUB_NAMES = ('add', 'adds', 'sub', 'subs')


def decode_dp_immediate(word, address):
    """
    Decode one data processing instruction with an immediate operand.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction, for PC-relative results.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the instruction is unallocated or uses an unsupported form.
    """
    op0 = ((word >> 23) & 0x7)
    if op0 < 2:
        return _pc_relative(word, address)
    if op0 == 2:
        return _add_sub_immediate(word)
    if op0 == 4:
        return _logical_immediate(word)
    if op0 == 5:
        return _move_wide(word)
    if op0 == 6:
        return _bitfield(word)
    if op0 == 7:
        return _extract(word)
    raise DecodeError('unsupported immediate data processing word {:08x}'.format(word))


def _pc_relative(word, address):
    """
    Decode ADR and ADRP, whose operand is the absolute address they produce.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Returns:
        tuple: The mnemonic and the destination register with the target address.
    """
    offset = signed((((word >> 5) & 0x7ffff) << 2) | ((word >> 29) & 0x3), 21)
    destination = gpr((word & 0x1f), True)
    if ((word >> 31) & 0x1):
        target = ((address & ~0xFFF) + (offset << 12)) & MASK64
        return 'adrp', (destination, Immediate(target))
    return 'adr', (destination, Immediate((address + offset) & MASK64))


def _add_sub_immediate(word):
    """
    Decode ADD, ADDS, SUB and SUBS with a 12-bit immediate, and their cmp, cmn and mov aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    is_64 = bool(((word >> 31) & 0x1))
    operation = ((word >> 29) & 0x3)
    shifted = ((word >> 22) & 0x1)
    immediate = ((word >> 10) & 0xfff)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    sets_flags = operation & 1
    source = gpr(rn, is_64, stack=True)
    tail = (Shift('lsl', 12),) if shifted else ()
    if operation == 0 and immediate == 0 and not shifted and (rd == 31 or rn == 31):
        return 'mov', (gpr(rd, is_64, stack=True), source)
    if sets_flags and rd == 31 and operation in (1, 3):
        name = 'cmn' if operation == 1 else 'cmp'
        return name, (source, Immediate(immediate)) + tail
    destination = gpr(rd, is_64, stack=not sets_flags)
    return ADD_SUB_NAMES[operation], (destination, source, Immediate(immediate)) + tail


def _logical_immediate(word):
    """
    Decode AND, ORR, EOR and ANDS with a bitmask immediate, and their mov and tst aliases.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the bitmask immediate is not a valid one.
    """
    is_64 = bool(((word >> 31) & 0x1))
    operation = ((word >> 29) & 0x3)
    value = expand(((word >> 22) & 0x1), ((word >> 10) & 0x3f), ((word >> 16) & 0x3f), is_64)
    rn = ((word >> 5) & 0x1f)
    rd = (word & 0x1f)
    source = gpr(rn, is_64)
    if operation == 1 and rn == 31:
        return 'mov', (gpr(rd, is_64, stack=True), Immediate(signed(value, 64 if is_64 else 32)))
    if operation == 3 and rd == 31:
        return 'tst', (source, Immediate(signed(value, 64) if is_64 else value))
    destination = gpr(rd, is_64, stack=operation != 3)
    if operation == 3:
        return 'ands', (destination, source, Immediate(signed(value, 64) if is_64 else value))
    return LOGICAL_NAMES[operation], (destination, source, Immediate(value))


def _move_wide(word):
    """
    Decode MOVN, MOVZ and MOVK, with the mov alias where the shift is zero.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode or the 32-bit shift is not allocated.
    """
    is_64 = bool(((word >> 31) & 0x1))
    opcode = ((word >> 29) & 0x3)
    half = ((word >> 21) & 0x3)
    if opcode == 1 or (not is_64 and half >= 2):
        raise DecodeError('unallocated move wide word {:08x}'.format(word))
    immediate = ((word >> 5) & 0xffff)
    destination = gpr((word & 0x1f), is_64)
    width = 64 if is_64 else 32
    width = 64 if is_64 else 32
    if opcode == 0 and (half == 0 or immediate):
        return 'mov', (destination, Immediate(signed(~(immediate << (half * 16)) & ((1 << width) - 1), width)))
    if opcode == 2 and (half == 0 or immediate):
        return 'mov', (destination, Immediate(signed((immediate << (half * 16)) & ((1 << width) - 1), width)))
    name = MOVE_WIDE_NAMES[opcode]
    if half:
        return name, (destination, Immediate(immediate), Shift('lsl', half * 16))
    return name, (destination, Immediate(immediate))


def _bitfield(word):
    """
    Decode SBFM, BFM and UBFM, with the aliases capstone prints for each of them.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the N bit disagrees with the register width or the opcode is unallocated.
    """
    is_64 = bool(((word >> 31) & 0x1))
    opcode = ((word >> 29) & 0x3)
    if opcode == 3 or ((word >> 22) & 0x1) != ((word >> 31) & 0x1):
        raise DecodeError('unallocated bitfield word {:08x}'.format(word))
    immr = ((word >> 16) & 0x3f)
    imms = ((word >> 10) & 0x3f)
    rn = ((word >> 5) & 0x1f)
    width = 64 if is_64 else 32
    if not is_64 and (immr | imms) >> 5:
        raise DecodeError('bitfield field out of range in {:08x}'.format(word))
    destination = gpr((word & 0x1f), is_64)
    source = gpr(rn, is_64)
    if opcode == 0:
        return _signed_bitfield(destination, source, gpr(rn, False), immr, imms, width, is_64)
    if opcode == 2:
        return _unsigned_bitfield(destination, source, gpr(rn, False), immr, imms, width, is_64)
    return _insert_bitfield(destination, source, rn, immr, imms, width)


def _signed_bitfield(destination, source, narrow, immr, imms, width, is_64):
    """
    Name an SBFM, with asr, sxtb, sxth, sxtw, sbfiz and sbfx.

    Args:
        destination (Register): The destination register.
        source (Register): The source register, in the width of the destination.
        narrow (Register): The same source register viewed as a w register, for the extend forms.
        immr (int): The immr field.
        imms (int): The imms field.
        width (int): Register width in bits, 32 or 64.
        is_64 (bool): True for the x registers.

    Returns:
        tuple: The mnemonic and the operands.
    """
    if imms == width - 1:
        return 'asr', (destination, source, Immediate(immr))
    if immr == 0 and imms in (7, 15) or (is_64 and immr == 0 and imms == 31):
        names = {7: 'sxtb', 15: 'sxth', 31: 'sxtw'}
        return names[imms], (destination, narrow)
    if imms < immr:
        return 'sbfiz', (destination, source, Immediate(width - immr), Immediate(imms + 1))
    return 'sbfx', (destination, source, Immediate(immr), Immediate(imms - immr + 1))


def _unsigned_bitfield(destination, source, narrow, immr, imms, width, is_64):
    """
    Name a UBFM, with lsr, lsl, uxtb, uxth, ubfiz and ubfx.

    Args:
        destination (Register): The destination register.
        source (Register): The source register, in the width of the destination.
        narrow (Register): The same source register viewed as a w register, for the extend forms.
        immr (int): The immr field.
        imms (int): The imms field.
        width (int): Register width in bits, 32 or 64.
        is_64 (bool): True for the x registers.

    Returns:
        tuple: The mnemonic and the operands.
    """
    if imms == width - 1:
        return 'lsr', (destination, source, Immediate(immr))
    if imms + 1 == immr:
        return 'lsl', (destination, source, Immediate(width - immr))
    if not is_64 and immr == 0 and imms in (7, 15):
        names = {7: 'uxtb', 15: 'uxth'}
        return names[imms], (destination, narrow)
    if imms < immr:
        return 'ubfiz', (destination, source, Immediate(width - immr), Immediate(imms + 1))
    return 'ubfx', (destination, source, Immediate(immr), Immediate(imms - immr + 1))


def _insert_bitfield(destination, source, rn, immr, imms, width):
    """
    Name a BFM, with bfc, bfi and bfxil.

    Args:
        destination (Register): The destination register.
        source (Register): The source register, in the width of the destination.
        rn (int): The Rn field, 31 for the zero register.
        immr (int): The immr field.
        imms (int): The imms field.
        width (int): Register width in bits, 32 or 64.

    Returns:
        tuple: The mnemonic and the operands.
    """
    if imms < immr:
        if rn == 31:
            return 'bfc', (destination, Immediate(width - immr), Immediate(imms + 1))
        return 'bfi', (destination, source, Immediate(width - immr), Immediate(imms + 1))
    return 'bfxil', (destination, source, Immediate(immr), Immediate(imms - immr + 1))


def _extract(word):
    """
    Decode EXTR, with its ror alias when both source registers are the same.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the fields disagree with the register width.
    """
    is_64 = bool(((word >> 31) & 0x1))
    if ((word >> 22) & 0x1) != ((word >> 31) & 0x1) or ((word >> 29) & 0x3) or not ((word >> 23) & 0x1) or ((word >> 21) & 0x1):
        raise DecodeError('unallocated extract word {:08x}'.format(word))
    lsb = ((word >> 10) & 0x3f)
    if not is_64 and lsb >= 32:
        raise DecodeError('extract lsb out of range in {:08x}'.format(word))
    rn = ((word >> 5) & 0x1f)
    rm = ((word >> 16) & 0x1f)
    destination = gpr((word & 0x1f), is_64)
    source = gpr(rn, is_64)
    if rn == rm:
        return 'ror', (destination, source, Immediate(lsb))
    return 'extr', (destination, source, gpr(rm, is_64), Immediate(lsb))
