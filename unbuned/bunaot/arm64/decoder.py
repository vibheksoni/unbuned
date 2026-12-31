"""
Decode AArch64 machine code one 32-bit word at a time.

`decode` reads the instruction at an offset of a code buffer and `decode_range`
sweeps a span of it linearly, emitting `(bad)` for words it cannot decode. The
top four bits below bit 28 select the group of the instruction through a table of
sixteen handlers; each group decoder reads the remaining fields and names the
instruction the way capstone does.
"""

from .branch import decode_branch_system
from .dp_imm import decode_dp_immediate
from .dp_reg import decode_dp_register
from .errors import DecodeError
from .instruction import Instruction
from .loadstore import decode_load_store
from .operands import Immediate
from .simd_fp import decode_simd_fp

WORD_SIZE = 4
GROUP_SHIFT = 25
GROUP_MASK = 0xF


def decode(code, offset, address):
    """
    Decode the instruction that starts at an offset of a code buffer.

    Args:
        code (bytes): Buffer that holds the machine code.
        offset (int): Offset of the instruction's first byte in the buffer.
        address (int): Absolute address of that byte, used for PC-relative targets.

    Returns:
        Instruction: The decoded instruction.

    Raises:
        DecodeError: When the word is not an instruction the decoder accepts or the buffer ends inside it.
    """
    raw = code[offset:offset + WORD_SIZE]
    if len(raw) < WORD_SIZE:
        raise DecodeError('instruction at offset {} runs past the buffer'.format(offset))
    return _decode_word(int.from_bytes(raw, 'little'), address, raw)


def _decode_word(word, address, raw):
    """
    Decode one instruction word whose bytes are already read.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.
        raw (bytes): The instruction's bytes.

    Returns:
        Instruction: The decoded instruction.

    Raises:
        DecodeError: When the word is not an instruction the decoder accepts.
    """
    try:
        name, operands = GROUP_HANDLERS[(word >> GROUP_SHIFT) & GROUP_MASK](word, address)
    except (IndexError, KeyError, ValueError):
        raise DecodeError('unallocated encoding {:08x} at {:#x}'.format(word, address))
    return Instruction(address, WORD_SIZE, name, operands, raw)


def _undefined(word, address):
    """
    Decode the permanently undefined encoding, whose top sixteen bits are zero.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction, unused by this group.

    Returns:
        tuple: `udf` and its sixteen-bit immediate.

    Raises:
        DecodeError: When the top sixteen bits are not zero.
    """
    if word >> 16:
        raise DecodeError('unallocated encoding {:08x} at {:#x}'.format(word, address))
    return 'udf', (Immediate(word & 0xFFFF),)


def _reserved(word, address):
    """
    Refuse an encoding group that the architecture reserves or leaves to extensions.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Raises:
        DecodeError: Always.
    """
    raise DecodeError('reserved encoding {:08x} at {:#x}'.format(word, address))


GROUP_HANDLERS = (
    _undefined,
    _reserved,
    _reserved,
    _reserved,
    decode_load_store,
    decode_dp_register,
    decode_load_store,
    decode_simd_fp,
    decode_dp_immediate,
    decode_dp_immediate,
    decode_branch_system,
    decode_branch_system,
    decode_load_store,
    decode_dp_register,
    decode_load_store,
    decode_simd_fp,
)


def decode_range(code, start, end, address_of_start):
    """
    Sweep the instructions of a span of code from its first byte to its end.

    Words that do not decode become a `(bad)` instruction, and the sweep goes on.

    Args:
        code (bytes): Buffer that holds the machine code.
        start (int): Offset of the first byte of the span.
        end (int): Offset past the span; an instruction may run past it.
        address_of_start (int): Absolute address of the byte at `start`.

    Returns:
        list: The instructions in order.
    """
    instructions = []
    append = instructions.append
    offset = start
    address = address_of_start
    while offset < end:
        raw = code[offset:offset + WORD_SIZE]
        if len(raw) < WORD_SIZE:
            append(Instruction(address, WORD_SIZE, '(bad)', (), raw))
            break
        try:
            append(_decode_word(int.from_bytes(raw, 'little'), address, raw))
        except DecodeError:
            append(Instruction(address, WORD_SIZE, '(bad)', (), raw))
        offset += WORD_SIZE
        address += WORD_SIZE
    return instructions
