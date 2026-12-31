"""
Advanced SIMD permutes and byte moves: ZIP, UZP and TRN, EXT, and the table lookups TBL and TBX.

Each function returns the name capstone prints and the operands in ARM order.
"""

from .errors import DecodeError
from .operands import Immediate, RegisterList
from .registers import vector
from .simd_tables import ARRANGEMENTS, PERMUTE_NAMES


def decode_permute(word):
    """
    Decode ZIP, UZP and TRN.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the three vector operands.

    Raises:
        DecodeError: When the opcode bits name no permute.
    """
    name = PERMUTE_NAMES.get(((word >> 12) & 0x7))
    if name is None:
        raise DecodeError('unallocated permute word {:08x}'.format(word))
    arrangement = ARRANGEMENTS[((word >> 30) & 0x1)][((word >> 22) & 0x3)]
    return name, (
        vector((word & 0x1f), arrangement),
        vector(((word >> 5) & 0x1f), arrangement),
        vector(((word >> 16) & 0x1f), arrangement),
    )


def decode_extract(word):
    """
    Decode EXT, which extracts a vector from the concatenation of two sources.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the three vector operands with the byte index.

    Raises:
        DecodeError: When the byte index is out of range for the 64-bit form.
    """
    quad = ((word >> 30) & 0x1)
    index = ((word >> 11) & 0xf)
    if not quad and index > 7:
        raise DecodeError('ext index out of range in {:08x}'.format(word))
    arrangement = ARRANGEMENTS[quad][0]
    return 'ext', (
        vector((word & 0x1f), arrangement),
        vector(((word >> 5) & 0x1f), arrangement),
        vector(((word >> 16) & 0x1f), arrangement),
        Immediate(index),
    )


def decode_table(word):
    """
    Decode TBL and TBX, which look up bytes of one to four table registers.

    Args:
        word (int): The 32-bit instruction word.

    Returns:
        tuple: The mnemonic and the destination, table list and index operands.
    """
    quad = ((word >> 30) & 0x1)
    count = ((word >> 13) & 0x3) + 1
    first = ((word >> 5) & 0x1f)
    arrangement = ARRANGEMENTS[quad][0]
    table = RegisterList(tuple(vector((first + index) % 32, '16b') for index in range(count)))
    name = 'tbx' if ((word >> 12) & 0x1) else 'tbl'
    return name, (
        vector((word & 0x1f), arrangement),
        table,
        vector(((word >> 16) & 0x1f), arrangement),
    )

