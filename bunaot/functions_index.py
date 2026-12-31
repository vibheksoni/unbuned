"""
The unit index of a function table: where each unit starts and which FunctionID it has.

`FunctionStarts` and `ImageFunctions` of `image/AOTImageFormat.h`, written by
`image/AOTFunctionTable.cpp`. The starts give one code offset per unit, and the
`Functions` section gives each unit its FunctionID and the offset of its side
table within the `SideTables` section.
"""

import collections
import struct

from .errors import ImageError
from .functions_layout import (
    FUNCTIONS_GROUP_WORDS,
    FUNCTIONS_HEAD_WORDS,
    FUNCTIONS_IN_GROUP,
    LISTED_PLACE_FLAG,
    NUMBER24_SIZE,
    WHOLE_PLACES,
    WIDE_GROUP_FLAG,
)
from .number_tables import popcount

Unit = collections.namedtuple('Unit', ['index', 'start', 'end', 'function_id', 'side_table'])


def read_word(data, position):
    """
    Read one little-endian `u32` at a byte position.

    Args:
        data (bytes): The buffer to read.
        position (int): Byte position of the word.

    Returns:
        int: The word.

    Raises:
        ImageError: When the word reaches past the end of the buffer.
    """
    if position < 0 or position + 4 > len(data):
        raise ImageError('a word at byte {} reaches past the end of its table'.format(position))
    return struct.unpack_from('<I', data, position)[0]


def decode_starts(data, count, functions_end):
    """
    Read the code offset at which each unit starts.

    A group of 32 units either holds a base with `u16` steps, or has the wide
    flag set and names 32 words of starts elsewhere in the section.

    Args:
        data (bytes): The `FunctionStarts` section.
        count (int): Number of units, the image's `functionCount`.
        functions_end (int): Code offset where the last unit ends.

    Returns:
        list: The start of each unit, strictly ascending.

    Raises:
        ImageError: When the section is too short or the starts are out of order.
    """
    steps_words = (count + 2) // 2
    group_count = (count + FUNCTIONS_IN_GROUP) // FUNCTIONS_IN_GROUP
    if len(data) < 4 * (steps_words + group_count):
        raise ImageError('the function starts are too short for {} units'.format(count))
    steps = struct.unpack_from('<{}H'.format(count), data, 0)
    groups_base = 4 * steps_words
    groups = struct.unpack_from('<{}I'.format(group_count), data, groups_base)
    starts = []
    previous = -1
    for index in range(count):
        group = groups[index // FUNCTIONS_IN_GROUP]
        if group & WIDE_GROUP_FLAG:
            start = read_word(data, groups_base + 4 * ((group & ~WIDE_GROUP_FLAG) + index % FUNCTIONS_IN_GROUP))
        else:
            start = group + steps[index]
        if start <= previous:
            raise ImageError('unit {} starts at {:#x}, not past {:#x}'.format(index, start, previous))
        starts.append(start)
        previous = start
    if starts and starts[-1] >= functions_end:
        raise ImageError('unit {} starts at {:#x}, past the functions end {:#x}'.format(
            count - 1, starts[-1], functions_end
        ))
    return starts


def decode_units(data, count):
    """
    Read the FunctionID and side table offset of each unit from the `Functions` section.

    Each group of 32 units has a bit set, which is clear where a listed number
    starts and set where the number is one more than the unit before it, and
    a base into the listed numbers. A side table place is a `u16` step from the
    group base, or a listed place when bit 15 is set. When the first word is
    `WHOLE_PLACES` every place is a full `u32` instead.

    Args:
        data (bytes): The `Functions` section.
        count (int): Number of units, the image's `functionCount`.

    Returns:
        tuple: (list of FunctionIDs, list of side table offsets within `SideTables`).

    Raises:
        ImageError: When the section does not have the size its counts give.
    """
    if len(data) < 4 * FUNCTIONS_HEAD_WORDS:
        raise ImageError('the functions section is shorter than its header')
    first, listed_number_count, stored_count = struct.unpack_from('<3I', data, 0)
    if stored_count != count:
        raise ImageError('the functions section counts {} units, the image {}'.format(stored_count, count))
    whole = first == WHOLE_PLACES
    listed_place_count = 0 if whole else first
    first_group = FUNCTIONS_HEAD_WORDS + (count if whole else (count + 1) // 2)
    group_count = (count + FUNCTIONS_IN_GROUP - 1) // FUNCTIONS_IN_GROUP
    first_list = first_group + group_count * FUNCTIONS_GROUP_WORDS
    first_number = first_list + listed_place_count
    expected_words = first_number + (listed_number_count * NUMBER24_SIZE + 3) // 4
    if len(data) != 4 * expected_words:
        raise ImageError('the functions section holds {} words, its counts need {}'.format(len(data) // 4, expected_words))

    if whole:
        places = struct.unpack_from('<{}I'.format(count), data, 4 * FUNCTIONS_HEAD_WORDS)
    else:
        steps = struct.unpack_from('<{}H'.format(count), data, 4 * FUNCTIONS_HEAD_WORDS)
    groups = struct.unpack_from('<{}I'.format(group_count * FUNCTIONS_GROUP_WORDS), data, 4 * first_group)
    listed_places = struct.unpack_from('<{}I'.format(listed_place_count), data, 4 * first_list)
    numbers = [
        int.from_bytes(data[position:position + NUMBER24_SIZE], 'little')
        for position in range(4 * first_number, 4 * first_number + NUMBER24_SIZE * listed_number_count, NUMBER24_SIZE)
    ]

    function_ids = []
    side_tables = []
    try:
        for index in range(count):
            group = index // FUNCTIONS_IN_GROUP * FUNCTIONS_GROUP_WORDS
            entry = index % FUNCTIONS_IN_GROUP
            listed = ~groups[group] & 0xFFFFFFFF & (0xFFFFFFFF >> (31 - entry))
            if not listed:
                raise ImageError('unit {} has no listed number in its group'.format(index))
            rank = popcount(listed)
            function_ids.append(numbers[groups[group + 1] + rank - 1] + entry - (listed.bit_length() - 1))
            if whole:
                side_tables.append(places[index])
            else:
                step = steps[index]
                if step & LISTED_PLACE_FLAG:
                    side_tables.append(listed_places[step & (LISTED_PLACE_FLAG - 1)])
                else:
                    side_tables.append(groups[group + 2] + step)
    except IndexError:
        raise ImageError('the functions section points past its listed tables')
    return function_ids, side_tables
