"""
Branches, exception generation, system instructions and unconditional branches to registers.

The top bits of the word select the form: unconditional and compare-and-branch
forms are told apart by their opcode bits, and the system space is handed to the
system module.
"""

from .bits import address_add, signed
from .errors import DecodeError
from .names import CONDITIONS
from .operands import Immediate
from .registers import gpr
from .system import decode_system

BRANCH_REGISTER_NAMES = {0: 'br', 1: 'blr', 2: 'ret', 4: 'eret', 5: 'drps'}
EXCEPTION_NAMES = {
    (0, 1): 'svc',
    (0, 2): 'hvc',
    (0, 3): 'smc',
    (1, 0): 'brk',
    (2, 0): 'hlt',
}


def decode_branch_system(word, address):
    """
    Decode one instruction of the branch, exception and system space.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction, for PC-relative targets.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the instruction is unallocated or uses an unsupported form.
    """
    top = ((word >> 26) & 0x3f)
    if top == 0b000101:
        return 'b', (Immediate(address_add(address, signed((word & 0x3ffffff), 26) * 4)),)
    if top == 0b100101:
        return 'bl', (Immediate(address_add(address, signed((word & 0x3ffffff), 26) * 4)),)
    if ((word >> 25) & 0x3f) == 0b011010:
        return _compare_branch(word, address)
    if ((word >> 25) & 0x3f) == 0b011011:
        return _test_branch(word, address)
    if ((word >> 24) & 0xff) == 0x54:
        return _conditional_branch(word, address)
    if ((word >> 24) & 0xff) == 0xD4:
        return _exception(word)
    if ((word >> 22) & 0x3ff) == 0x354:
        return decode_system(word, address)
    if ((word >> 25) & 0x7f) == 0x6B:
        return _branch_register(word)
    raise DecodeError('unallocated branch word {:08x}'.format(word))


def _compare_branch(word, address):
    """
    Decode CBZ and CBNZ.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    is_64 = bool(((word >> 31) & 0x1))
    target = address_add(address, signed(((word >> 5) & 0x7ffff), 19) * 4)
    name = 'cbnz' if ((word >> 24) & 0x1) else 'cbz'
    return name, (gpr((word & 0x1f), is_64), Immediate(target))


def _test_branch(word, address):
    """
    Decode TBZ and TBNZ, whose bit number is split across the b5 and b40 fields.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    bit = (((word >> 31) & 0x1) << 5) | ((word >> 19) & 0x1f)
    target = address_add(address, signed(((word >> 5) & 0x3fff), 14) * 4)
    name = 'tbnz' if ((word >> 24) & 0x1) else 'tbz'
    register = gpr((word & 0x1f), bool(((word >> 31) & 0x1)))
    return name, (register, Immediate(bit), Immediate(target))


def _conditional_branch(word, address):
    """
    Decode B.cond and its BC.cond form, whose condition is in the low four bits.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Returns:
        tuple: The mnemonic and the target operand.
    """
    target = address_add(address, signed(((word >> 5) & 0x7ffff), 19) * 4)
    prefix = 'bc.' if ((word >> 4) & 0x1) else 'b.'
    return prefix + CONDITIONS[(word & 0xf)], (Immediate(target),)


def _exception(word):
    """
    Decode SVC, HVC, SMC, BRK and HLT, which take a sixteen-bit immediate.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the immediate operand.

    Raises:
        DecodeError: When the opcode and the low bits do not name an exception instruction.
    """
    key = (((word >> 21) & 0x7), (word & 0x3))
    name = EXCEPTION_NAMES.get(key)
    if name is None or ((word >> 2) & 0x7):
        raise DecodeError('unallocated exception word {:08x}'.format(word))
    return name, (Immediate(((word >> 5) & 0xffff)),)


def _branch_register(word):
    """
    Decode BR, BLR, RET, ERET and DRPS, with the pointer-authenticated forms excluded.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the register operand, if any.

    Raises:
        DecodeError: When the fields do not name one of the unauthenticated forms.
    """
    opcode = ((word >> 21) & 0xf)
    name = BRANCH_REGISTER_NAMES.get(opcode)
    if name is None or ((word >> 16) & 0x1f) != 0x1F or ((word >> 10) & 0x3f) or (word & 0x1f):
        raise DecodeError('unsupported branch register word {:08x}'.format(word))
    number = ((word >> 5) & 0x1f)
    if name == 'eret' or name == 'drps':
        if number != 0x1F:
            raise DecodeError('unallocated {} word {:08x}'.format(name, word))
        return name, ()
    if name == 'ret' and number == 30:
        return name, ()
    return name, (gpr(number, True),)
