"""
Advanced SIMD structure loads and stores: LD1 to LD4 and ST1 to ST4 on whole vectors,
single lanes, and the replicating LD1R to LD4R, each with or without post-index write-back.
"""

from .errors import DecodeError
from .operands import Memory, RegisterList
from .registers import gpr, vector

ARRANGEMENTS = (('8b', '4h', '2s', '1d'), ('16b', '8h', '4s', '2d'))
MULTIPLE_FORMS = {
    0b0000: (4, '4'),
    0b0010: (4, '1'),
    0b0100: (3, '3'),
    0b0110: (3, '1'),
    0b0111: (1, '1'),
    0b1000: (2, '2'),
    0b1010: (2, '1'),
}


def decode_simd_structure(word):
    """
    Decode one Advanced SIMD structure load or store.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the encoding is unallocated.
    """
    if ((word >> 24) & 0x1) == 0:
        return _multiple(word)
    return _single(word)


def _write_back(word, nbytes):
    """
    Build the memory operand of a structure access, with its post-index write-back when present.

    Args:
        word (int): The 32-bit instruction word.
        nbytes (int): Bytes moved by the access, used as the immediate of a post-index with Rm of 31.

    Returns:
        Memory: The memory operand.
    """
    base = gpr(((word >> 5) & 0x1f), True, stack=True).name
    if not ((word >> 23) & 0x1):
        return Memory(base, size=nbytes)
    rm = ((word >> 16) & 0x1f)
    if rm == 31:
        return Memory(base, displacement=nbytes, size=nbytes, mode='post', post_style='decimal')
    return Memory(base, index=gpr(rm, True).name, size=nbytes, mode='post', post_style='decimal')


def _name(word, count, replicate=False):
    """
    Spell the mnemonic of a structure access.

    Args:
        word (int): The 32-bit instruction word.
        count (int): Number of registers, 1 to 4, which the mnemonic's digit follows.
        replicate (bool): True for the replicating loads.

    Returns:
        str: For example `ld1`, `st4` or `ld2r`.
    """
    stem = 'ld' if ((word >> 22) & 0x1) else 'st'
    suffix = 'r' if replicate else ''
    return '{}{}{}'.format(stem, count, suffix)


def _multiple(word):
    """
    Decode LD1 to LD4 and ST1 to ST4 on one to four whole vectors.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the register list and memory operands.

    Raises:
        DecodeError: When the opcode is unallocated.
    """
    form = MULTIPLE_FORMS.get(((word >> 12) & 0xf))
    if form is None:
        raise DecodeError('unallocated structure word {:08x}'.format(word))
    count, digit = form
    if count > 1 and digit != '1' and ((word >> 10) & 0x3) == 3 and not ((word >> 30) & 0x1):
        raise DecodeError('multi-register structure of 1d vectors in {:08x}'.format(word))
    if ((word >> 16) & 0x3f) and not ((word >> 23) & 0x1):
        raise DecodeError('structure offset bits set in {:08x}'.format(word))
    if ((word >> 21) & 0x1):
        raise DecodeError('structure post-index bit set in {:08x}'.format(word))
    quad = ((word >> 30) & 0x1)
    arrangement = ARRANGEMENTS[quad][((word >> 10) & 0x3)]
    first = (word & 0x1f)
    registers = tuple(vector((first + index) % 32, arrangement) for index in range(count))
    nbytes = count * (16 if quad else 8)
    return _name(word, digit), (RegisterList(registers), _write_back(word, nbytes))


def _single(word):
    """
    Decode a single-lane structure access, or a replicating load.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the lane index or the register count is unallocated.
    """
    opcode = ((word >> 13) & 0x7)
    count = ((opcode & 1) << 1 | ((word >> 21) & 0x1)) + 1
    kind = opcode >> 1
    quad = ((word >> 30) & 0x1)
    size = ((word >> 10) & 0x3)
    selected = ((word >> 12) & 0x1)
    first = (word & 0x1f)
    if kind == 3:
        if not ((word >> 22) & 0x1) or selected or ((word >> 16) & 0x1f) and not ((word >> 23) & 0x1):
            raise DecodeError('unallocated replicating structure word {:08x}'.format(word))
        arrangement = ARRANGEMENTS[quad][size]
        registers = tuple(vector((first + index) % 32, arrangement) for index in range(count))
        return _name(word, count, replicate=True), (RegisterList(registers), _write_back(word, count << size))
    if ((word >> 16) & 0x1f) and not ((word >> 23) & 0x1):
        raise DecodeError('structure offset bits set in {:08x}'.format(word))
    lane, letter = _lane(kind, quad, selected, size, word)
    registers = tuple(vector((first + index) % 32, letter) for index in range(count))
    nbytes = count << kind
    return _name(word, count), (RegisterList(registers, lane=lane), _write_back(word, nbytes))


def _lane(kind, quad, selected, size, word):
    """
    Work out the element index and the element letter of a single-lane access.

    Args:
        kind (int): The element size selector: 0 for bytes, 1 for halfwords, 2 for words or doublewords.
        quad (int): The Q bit.
        selected (int): The S bit.
        size (int): The size field.
        word (int): The 32-bit instruction word, for errors.

    Returns:
        tuple: The element index and the element letter.

    Raises:
        DecodeError: When the size bits do not select a lane.
    """
    if kind == 0:
        return (quad << 3) | (selected << 2) | size, 'b'
    if kind == 1:
        if size & 1:
            raise DecodeError('unallocated halfword lane word {:08x}'.format(word))
        return (quad << 2) | (selected << 1) | (size >> 1), 'h'
    if size == 0:
        return (quad << 1) | selected, 's'
    if size == 1 and not selected:
        return quad, 'd'
    raise DecodeError('unallocated word lane {:08x}'.format(word))
