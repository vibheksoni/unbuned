"""
Loads and stores: register forms with unsigned, unscaled, pre-index, post-index,
unprivileged and register offsets, literal loads, register pairs, exclusive and
ordered accesses, compare-and-swap, and the atomic memory operations.

Each function returns the name capstone prints and the operands in ARM order.
Advanced SIMD structure loads and stores are handled by the ldst_simd module.
"""

from .bits import address_add, signed
from .errors import DecodeError
from .ldst_simd import decode_simd_structure
from .names import PREFETCH_NAMES
from .operands import Immediate, Memory, Name
from .registers import gpr, scalar

ATOMIC_NAMES = ('ldadd', 'ldclr', 'ldeor', 'ldset', 'ldsmax', 'ldsmin', 'ldumax', 'ldumin')
SIZE_SUFFIX = ('b', 'h', '', '')
SIGNED_SUFFIX = ('sb', 'sh', 'sw')
REGISTER_EXTENDS = {2: 'uxtw', 3: 'lsl', 6: 'sxtw', 7: 'sxtx'}
EXCLUSIVE_NAMES = {
    (0, 0): 'stxr',
    (0, 1): 'stlxr',
    (1, 0): 'ldxr',
    (1, 1): 'ldaxr',
    (2, 0): 'stllr',
    (2, 1): 'stlr',
    (3, 0): 'ldlar',
    (3, 1): 'ldar',
}
PAIR_EXCLUSIVE_NAMES = {(0, 0): 'stxp', (0, 1): 'stlxp', (1, 0): 'ldxp', (1, 1): 'ldaxp'}
STEMS = {
    'scaled': ('ldr', 'str'),
    'unscaled': ('ldur', 'stur'),
    'unprivileged': ('ldtr', 'sttr'),
}


def decode_load_store(word, address):
    """
    Decode one load or store instruction, or hand an Advanced SIMD structure access to its decoder.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction, for literal loads.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the instruction is unallocated or uses an unsupported form.
    """
    if ((word >> 31) & 0x1) == 0 and ((word >> 24) & 0x3f) in (0b001100, 0b001101):
        return decode_simd_structure(word)
    if ((word >> 24) & 0x3f) == 0b001000:
        return _exclusive(word)
    if ((word >> 27) & 0x7) == 0b011 and ((word >> 24) & 0x3) == 0:
        return _literal(word, address)
    if ((word >> 27) & 0x7) == 0b101:
        return _pair(word)
    if ((word >> 27) & 0x7) == 0b111:
        return _single(word)
    raise DecodeError('unallocated load/store word {:08x}'.format(word))


def _single(word):
    """
    Route a single-register load or store by its addressing mode.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the addressing mode is unallocated.
    """
    kind = ((word >> 24) & 0x3)
    if kind == 1:
        return _unsigned_offset(word)
    if kind != 0:
        raise DecodeError('unallocated load/store word {:08x}'.format(word))
    if ((word >> 21) & 0x1):
        if ((word >> 10) & 0x3) == 2:
            return _register_offset(word)
        if ((word >> 10) & 0x3) == 0 and not ((word >> 26) & 0x1):
            return _atomic(word)
        raise DecodeError('unallocated load/store word {:08x}'.format(word))
    mode = ((word >> 10) & 0x3)
    if mode == 0:
        return _unscaled(word)
    if mode == 1:
        return _indexed(word, 'post')
    if mode == 2:
        return _unprivileged(word)
    return _indexed(word, 'pre')


def _access(word):
    """
    Work out the direction, the name suffix, the access size and the register kind of a single access.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: Whether it stores, the suffix, the size in bytes, the register kind (x, w or v) and whether it prefetches.

    Raises:
        DecodeError: When the size and opcode combination is unallocated.
    """
    size = ((word >> 30) & 0x3)
    opc = ((word >> 22) & 0x3)
    if ((word >> 26) & 0x1):
        if opc >= 2 and size:
            raise DecodeError('unallocated SIMD load/store word {:08x}'.format(word))
        nbytes = 16 if opc >= 2 else 1 << size
        return (opc & 1) == 0, '', nbytes, 'v', False
    if opc == 0:
        return True, SIZE_SUFFIX[size], 1 << size, 'x' if size == 3 else 'w', False
    if opc == 1:
        return False, SIZE_SUFFIX[size], 1 << size, 'x' if size == 3 else 'w', False
    if opc == 2:
        if size == 3:
            return False, '', 8, 'x', True
        return False, SIGNED_SUFFIX[size], 1 << size, 'x', False
    if size > 1:
        raise DecodeError('unallocated load/store word {:08x}'.format(word))
    return False, SIGNED_SUFFIX[size], 1 << size, 'w', False


def _register_of(kind, number, nbytes):
    """
    Pick the register a single access moves.

    Args:
        kind (str): `x`, `w` or `v` for a general or a SIMD and floating point register.
        number (int): The Rt field.
        nbytes (int): Size of the access in bytes.

    Returns:
        Register: The register operand.
    """
    if kind == 'v':
        return scalar(number, nbytes)
    return gpr(number, kind == 'x')


def _base(word):
    """
    Name the base register of a memory access, which reads the stack pointer at 31.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        str: The base register name.
    """
    return gpr(((word >> 5) & 0x1f), True, stack=True).name


def _unsigned_offset(word):
    """
    Decode a load or store with a scaled twelve-bit unsigned offset, and PRFM with the same form.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    is_store, suffix, nbytes, kind, prefetch = _access(word)
    offset = ((word >> 10) & 0xfff) * nbytes
    memory = Memory(_base(word), displacement=offset, size=nbytes)
    if prefetch:
        return 'prfm', (_prefetch(word), memory)
    stem = STEMS['scaled'][1 if is_store else 0]
    return stem + suffix, (_register_of(kind, (word & 0x1f), nbytes), memory)


def _unscaled(word):
    """
    Decode LDUR and STUR and their byte, half and signed forms, and PRFUM.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    is_store, suffix, nbytes, kind, prefetch = _access(word)
    memory = Memory(_base(word), displacement=signed(((word >> 12) & 0x1ff), 9), size=nbytes)
    if prefetch:
        return 'prfum', (_prefetch(word), memory)
    stem = STEMS['unscaled'][1 if is_store else 0]
    return stem + suffix, (_register_of(kind, (word & 0x1f), nbytes), memory)


def _indexed(word, mode):
    """
    Decode a load or store with a nine-bit signed offset that writes the base back.

    Args:
        word (int): The 32-bit instruction word.
        mode (str): `pre` for pre-index or `post` for post-index.

    Returns:
        tuple: The mnemonic and the operands in ARM order.
    """
    is_store, suffix, nbytes, kind, prefetch = _access(word)
    if prefetch:
        raise DecodeError('unallocated prefetch write-back word {:08x}'.format(word))
    if not is_store and (word & 0x1f) == ((word >> 5) & 0x1f) and ((word >> 5) & 0x1f) != 31:
        raise DecodeError('load writes back into its transfer register in {:08x}'.format(word))
    memory = Memory(
        _base(word),
        displacement=signed(((word >> 12) & 0x1ff), 9),
        size=nbytes,
        mode=mode,
        post_style='unsigned' if mode == 'post' else None,
    )
    stem = STEMS['scaled'][1 if is_store else 0]
    return stem + suffix, (_register_of(kind, (word & 0x1f), nbytes), memory)


def _unprivileged(word):
    """
    Decode LDTR and STTR and their byte, half and signed forms.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the access is a SIMD or prefetch form, which has no unprivileged encoding.
    """
    is_store, suffix, nbytes, kind, prefetch = _access(word)
    if kind == 'v' or prefetch:
        raise DecodeError('unallocated unprivileged word {:08x}'.format(word))
    if not is_store and (word & 0x1f) == ((word >> 5) & 0x1f) and ((word >> 5) & 0x1f) != 31:
        raise DecodeError('unprivileged load into its base register in {:08x}'.format(word))
    memory = Memory(_base(word), displacement=signed(((word >> 12) & 0x1ff), 9), size=nbytes)
    stem = STEMS['unprivileged'][1 if is_store else 0]
    return stem + suffix, (_register_of(kind, (word & 0x1f), nbytes), memory)


def _register_offset(word):
    """
    Decode a load or store with a register offset, extended or shifted as the option field says.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the option field names no allowed extension.
    """
    option = ((word >> 13) & 0x7)
    if option not in REGISTER_EXTENDS or option in (0, 1, 4, 5):
        raise DecodeError('unallocated register offset word {:08x}'.format(word))
    is_store, suffix, nbytes, kind, prefetch = _access(word)
    wide_index = option in (3, 7)
    shift = nbytes.bit_length() - 1 if ((word >> 12) & 0x1) else None
    memory = Memory(
        _base(word),
        index=gpr(((word >> 16) & 0x1f), wide_index).name,
        extend=REGISTER_EXTENDS[option],
        shift=shift,
        size=nbytes,
    )
    if prefetch:
        return 'prfm', (_prefetch(word), memory)
    stem = STEMS['scaled'][1 if is_store else 0]
    return stem + suffix, (_register_of(kind, (word & 0x1f), nbytes), memory)


def _prefetch(word):
    """
    Name the prefetch operation that PRFM carries in its Rt field.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        Name|Immediate: The operation name, or its number when it has none.
    """
    return Name(PREFETCH_NAMES.get((word & 0x1f), ''))


def _literal(word, address):
    """
    Decode a PC-relative load, whose operand is the absolute address of the data.

    Args:
        word (int): The 32-bit instruction word.
        address (int): Absolute address of the instruction.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is unallocated for the vector bit.
    """
    opc = ((word >> 30) & 0x3)
    target = Immediate(address_add(address, signed(((word >> 5) & 0x7ffff), 19) * 4))
    if ((word >> 26) & 0x1):
        if opc == 3:
            raise DecodeError('unallocated SIMD literal word {:08x}'.format(word))
        nbytes = 4 << opc
        return 'ldr', (scalar((word & 0x1f), nbytes), target)
    number = (word & 0x1f)
    if opc == 3:
        return 'prfm', (_prefetch(word), target)
    if opc == 2:
        return 'ldrsw', (gpr(number, True), target)
    return 'ldr', (gpr(number, opc == 1), target)


def _pair(word):
    """
    Decode the load and store register pair forms, the non-temporal forms and LDPSW.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the pair size or the addressing mode is unallocated.
    """
    mode = ((word >> 23) & 0x7)
    if mode > 3:
        raise DecodeError('unallocated pair word {:08x}'.format(word))
    is_load = ((word >> 22) & 0x1)
    opc = ((word >> 30) & 0x3)
    is_vector = ((word >> 26) & 0x1)
    if is_vector:
        if opc == 3:
            raise DecodeError('unallocated SIMD pair word {:08x}'.format(word))
        nbytes = 4 << opc
        kind = 'v'
        name_stem = 'ld' if is_load else 'st'
    else:
        if opc == 1 and is_load and mode != 0:
            nbytes, kind, name_stem = 4, 'x', 'ldpsw'
        elif opc in (0, 2):
            nbytes = 4 if opc == 0 else 8
            kind = 'x' if opc == 2 else 'w'
            name_stem = 'ld' if is_load else 'st'
        else:
            raise DecodeError('unallocated pair word {:08x}'.format(word))
    first_number = (word & 0x1f)
    second_number = ((word >> 10) & 0x1f)
    base_number = ((word >> 5) & 0x1f)
    if is_load and first_number == second_number:
        raise DecodeError('load pair with equal registers in {:08x}'.format(word))
    if not is_vector and mode in (1, 3) and base_number != 31 and base_number in (first_number, second_number):
        raise DecodeError('load pair writes back into a transfer register in {:08x}'.format(word))
    if name_stem == 'ldpsw':
        name = 'ldpsw'
    else:
        name = name_stem + ('np' if mode == 0 else 'p')
    modes = {0: None, 1: 'post', 2: None, 3: 'pre'}
    memory = Memory(
        _base(word),
        displacement=signed(((word >> 15) & 0x7f), 7) * nbytes,
        size=nbytes,
        mode=modes[mode],
    )
    first = _register_of(kind, (word & 0x1f), nbytes)
    second = _register_of(kind, ((word >> 10) & 0x1f), nbytes)
    return name, (first, second, memory)


def _exclusive(word):
    """
    Decode exclusive and ordered accesses, the exclusive pairs, CAS and CASP.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the combination of bits names no allocated instruction or a fixed field is not at its value.
    """
    size = ((word >> 30) & 0x3)
    o2 = ((word >> 23) & 0x1)
    load = ((word >> 22) & 0x1)
    o1 = ((word >> 21) & 0x1)
    status = ((word >> 16) & 0x1f)
    o0 = ((word >> 15) & 0x1)
    second = ((word >> 10) & 0x1f)
    rt = (word & 0x1f)
    if o1 and not o2 and not ((word >> 31) & 0x1):
        return _compare_and_swap_pair(word, load, o0)
    if o1 and o2:
        if second != 0x1F:
            raise DecodeError('compare and swap with a second register in {:08x}'.format(word))
        return _compare_and_swap(word, size, load, o0)
    if o1:
        if ((word >> 31) & 0x1) == 0:
            raise DecodeError('unallocated exclusive pair word {:08x}'.format(word))
        if load and status != 0x1F:
            raise DecodeError('exclusive pair load with a status register in {:08x}'.format(word))
        is_64 = bool(((word >> 30) & 0x1))
        name = PAIR_EXCLUSIVE_NAMES[(load, o0)]
        memory = Memory(_base(word), size=16 if is_64 else 8)
        first = gpr(rt, is_64)
        pair = gpr(second, is_64)
        if load:
            return name, (first, pair, memory)
        return name, (gpr(status, False), first, pair, memory)
    if second != 0x1F or (load or o2) and status != 0x1F:
        raise DecodeError('exclusive word with fixed fields set in {:08x}'.format(word))
    base = EXCLUSIVE_NAMES[(o2 * 2 + load, o0)]
    suffix = SIZE_SUFFIX[size]
    register = gpr(rt, size == 3)
    memory = Memory(_base(word), size=1 << size)
    if not load and not o2:
        return base + suffix, (gpr(status, False), register, memory)
    return base + suffix, (register, memory)


def _compare_and_swap_pair(word, load, o0):
    """
    Decode CASP, which swaps a pair of registers in one atomic access.

    Args:
        word (int): The 32-bit instruction word.
        load (int): The acquire bit.
        o0 (int): The release bit.

    Returns:
        tuple: The mnemonic and the four register operands with the memory operand.

    Raises:
        DecodeError: When a register pair starts at an odd number.
    """
    is_64 = bool(((word >> 30) & 0x1))
    compare = ((word >> 16) & 0x1f)
    swap = (word & 0x1f)
    if compare & 1 or swap & 1 or ((word >> 10) & 0x1f) != 0x1F:
        raise DecodeError('casp register pair is odd in {:08x}'.format(word))
    name = 'casp' + ('a' if load else '') + ('l' if o0 else '')
    memory = Memory(_base(word), size=16 if is_64 else 8)
    return name, (
        gpr(compare, is_64),
        gpr(compare + 1, is_64),
        gpr(swap, is_64),
        gpr(swap + 1, is_64),
        memory,
    )


def _compare_and_swap(word, size, load, o0):
    """
    Decode CAS, which compares and swaps one register in one atomic access.

    Args:
        word (int): The 32-bit instruction word.
        size (int): The size field, 0 to 3.
        load (int): The acquire bit.
        o0 (int): The release bit.

    Returns:
        tuple: The mnemonic and the compare, swap and memory operands.
    """
    is_64 = size == 3
    name = 'cas' + ('a' if load else '') + ('l' if o0 else '') + SIZE_SUFFIX[size]
    memory = Memory(_base(word), size=1 << size)
    return name, (gpr(((word >> 16) & 0x1f), is_64), gpr((word & 0x1f), is_64), memory)


def _atomic(word):
    """
    Decode the LSE atomic memory operations and SWP.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the operands in ARM order.

    Raises:
        DecodeError: When the opcode is unallocated for the o3 bit.
    """
    size = ((word >> 30) & 0x3)
    opc = ((word >> 12) & 0x7)
    if ((word >> 15) & 0x1):
        if opc:
            raise DecodeError('unallocated atomic word {:08x}'.format(word))
        base = 'swp'
    else:
        base = ATOMIC_NAMES[opc]
    acquire = ((word >> 23) & 0x1)
    release = ((word >> 22) & 0x1)
    is_64 = size == 3
    memory = Memory(_base(word), size=1 << size)
    if (word & 0x1f) == 0x1F and base != 'swp' and not acquire:
        name = 'st' + base[2:] + ('l' if release else '') + SIZE_SUFFIX[size]
        return name, (gpr(((word >> 16) & 0x1f), is_64), memory)
    name = base + ('a' if acquire else '') + ('l' if release else '') + SIZE_SUFFIX[size]
    return name, (gpr(((word >> 16) & 0x1f), is_64), gpr((word & 0x1f), is_64), memory)
