"""
System instructions: hints, barriers, clrex, MSR and MRS, SYS and SYSL, and the cache
and translation maintenance aliases that SYS prints under their own names.
"""

from .errors import DecodeError
from .names import (
    BARRIER_NAMES,
    DC_NAMES,
    HINT_NAMES,
    IC_NAMES,
    PSTATE_NAMES,
    generic_system_name,
    pstate_name,
    system_register_name,
)
from .operands import Immediate, Name
from .registers import gpr

DSB_SSBB_OPTION = 0
DSB_PSSBB_OPTION = 4
DMB_OPERATION = 5
DSB_OPERATION = 4
ISB_OPERATION = 6
CLREX_OPERATION = 2
ALL_BITS_OPTION = 15
HINT_CRN = 2
BARRIER_CRN = 3
PSTATE_CRN = 4


def decode_system(word, address):
    """
    Decode one instruction of the system space, which lies under the 0xD5 prefix.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the instruction is not one the decoder names.
    """
    is_read = ((word >> 21) & 0x1)
    op0 = ((word >> 19) & 0x3)
    op1 = ((word >> 16) & 0x7)
    crn = ((word >> 12) & 0xf)
    crm = ((word >> 8) & 0xf)
    op2 = ((word >> 5) & 0x7)
    rt = (word & 0x1f)
    if not is_read and op0 == 0:
        if crn == HINT_CRN and op1 == 3 and rt == 0x1F:
            return _hint(crm, op2)
        if crn == BARRIER_CRN and op1 == 3 and rt == 0x1F:
            return _barrier(word, crm, op2, rt)
        if crn == PSTATE_CRN and rt == 0x1F:
            if (op1, op2) in PSTATE_NAMES:
                return 'msr', (Name(pstate_name(op1, crm, op2)), Immediate(crm))
    if op0 == 1:
        return _cache_maintenance(is_read, op1, crn, crm, op2, rt)
    if op0 == 0:
        return _system_register_write(is_read, op0, op1, crn, crm, op2, rt)
    if is_read:
        return 'mrs', (gpr(rt, True), Name(system_register_name(op0, op1, crn, crm, op2)))
    return 'msr', (Name(system_register_name(op0, op1, crn, crm, op2)), gpr(rt, True))


def _hint(crm, op2):
    """
    Spell a HINT instruction, by its name when it has one.

    Args:
        crm (int): The CRm field.
        op2 (int): The op2 field.

    Returns:
        tuple: The mnemonic and the operand, which is empty for a named hint.
    """
    number = (crm << 3) | op2
    name = HINT_NAMES.get(number)
    if name is None:
        return 'hint', (Immediate(number),)
    return name, ()


def _barrier(word, crm, op2, rt):
    """
    Spell CLREX, DSB, DMB, SSBB, PSSBB and ISB.

    Args:
        word (int): The 32-bit instruction word.
        crm (int): The CRm field, the barrier option.
        op2 (int): The op2 field, which selects the barrier.
        rt (int): The Rt field, which must be 31 for a barrier.

    Returns:
        tuple: The mnemonic and the operands.

    Raises:
        DecodeError: When the barrier form is not one the decoder names.
    """
    if op2 == CLREX_OPERATION:
        return 'clrex', (() if crm == ALL_BITS_OPTION else (Immediate(crm),))
    if op2 == DSB_OPERATION and crm == DSB_SSBB_OPTION:
        return 'ssbb', ()
    if op2 == DSB_OPERATION and crm == DSB_PSSBB_OPTION:
        return 'pssbb', ()
    if op2 == DMB_OPERATION or op2 == DSB_OPERATION:
        name = 'dmb' if op2 == DMB_OPERATION else 'dsb'
        return name, (_barrier_option(crm),)
    if op2 == ISB_OPERATION:
        return 'isb', (() if crm == ALL_BITS_OPTION else (Immediate(crm),))
    raise DecodeError('unallocated barrier word {:08x}'.format(word))


def _barrier_option(crm):
    """
    Spell the domain and type option of a DMB or DSB.

    Args:
        crm (int): The CRm field.

    Returns:
        Name|Immediate: The option name, or the number when it has no name.
    """
    name = BARRIER_NAMES.get(crm)
    if name is None:
        return Immediate(crm)
    return Name(name)


def _cache_maintenance(is_read, op1, crn, crm, op2, rt):
    """
    Spell SYS and SYSL, with the DC and IC names where the operation has one.

    Args:
        is_read (int): The L bit, 1 for SYSL.
        op1 (int): The op1 field.
        crn (int): The CRn field.
        crm (int): The CRm field.
        op2 (int): The op2 field.
        rt (int): The Rt field.

    Returns:
        tuple: The mnemonic and the operands.
    """
    if is_read:
        return 'sysl', (gpr(rt, True), Immediate(op1), Name('c{}'.format(crn)), Name('c{}'.format(crm)), Immediate(op2))
    if crn == 7:
        name = DC_NAMES.get((op1, crn, crm, op2))
        if name is not None:
            return 'dc', (Name(name), gpr(rt, True))
        name = IC_NAMES.get((op1, crn, crm, op2))
        if name is not None:
            return 'ic', (Name(name), gpr(rt, True))
    operands = (Immediate(op1), Name('c{}'.format(crn)), Name('c{}'.format(crm)), Immediate(op2))
    if rt != 0x1F:
        operands += (gpr(rt, True),)
    return 'sys', operands


def _system_register_write(is_read, op0, op1, crn, crm, op2, rt):
    """
    Spell an MSR or MRS of a system register that the encoding names with op0 zero, in its generic form.

    Args:
        is_read (int): The L bit, 1 for MRS.
        op0 (int): The op0 field, zero here.
        op1 (int): The op1 field.
        crn (int): The CRn field.
        crm (int): The CRm field.
        op2 (int): The op2 field.
        rt (int): The Rt field.

    Returns:
        tuple: The mnemonic and the register and name operands.
    """
    name = Name(generic_system_name(op0, op1, crn, crm, op2))
    if is_read:
        return 'mrs', (gpr(rt, True), name)
    return 'msr', (name, gpr(rt, True))
