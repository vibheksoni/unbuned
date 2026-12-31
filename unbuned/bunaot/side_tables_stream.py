"""
Coded byte streams of the side-table and fault-site sections.

A section opens with a block of prefix codes, one code per kind of byte, and
its coded bytes follow. Each byte is read through the code of its kind. A
varint takes its first byte through one code and its later bytes through
another, least significant group first, as `SideTableReader::nextVarint`
does in the engine. Parts of a section that sit between streams, such as a
part's size, are plain varints that no code touches. A stream that ends a
part is padded to a byte, and `CodedStream.align` moves past that padding.
"""

from .errors import ImageError
from .prefix_code import PrefixCodeReader

PAYLOAD_MASK = 0x7F
CONTINUATION_BIT = 0x80
PAYLOAD_BITS = 7
MAX_VARINT_BITS = 64


class CodedStream(object):
    """
    A cursor over coded bytes, each read through the prefix code of its kind.
    """

    __slots__ = ('codes', 'data', 'reader')

    def __init__(self, codes, data, begin):
        """
        Start reading coded bytes at an offset.

        Args:
            codes (list): The prefix codes of the section, one per kind of byte.
            data (bytes): The section that holds the stream.
            begin (int): Offset of the stream's first byte in `data`.
        """
        self.codes = codes
        self.data = data
        self.reader = PrefixCodeReader(data, begin, len(data))

    def symbol(self, kind):
        """
        Read one byte of a kind.

        Args:
            kind (int): Index of the prefix code that the byte is written in.

        Returns:
            int: The byte's value.
        """
        return self.reader.read(self.codes[kind])

    def varint(self, first, following):
        """
        Read one varint whose first byte and later bytes have their own kinds.

        Args:
            first (int): Kind of the first byte.
            following (int): Kind of every byte after the first.

        Returns:
            int: The value, least significant group first.

        Raises:
            ImageError: When the varint runs past 64 bits.
        """
        value = 0
        shift = 0
        kind = first
        while True:
            byte = self.symbol(kind)
            value |= (byte & PAYLOAD_MASK) << shift
            if not byte & CONTINUATION_BIT:
                return value
            shift += PAYLOAD_BITS
            if shift >= MAX_VARINT_BITS:
                raise ImageError('a coded varint is longer than 64 bits')
            kind = following

    def align(self):
        """
        Move the cursor to the next byte boundary and drop the bits before it.

        Returns:
            int: Offset of the byte that the stream continues at.
        """
        reader = self.reader
        cursor = reader.cursor - reader.count // 8
        self.reader = PrefixCodeReader(self.data, cursor, len(self.data))
        return cursor


def plain_varint(data, cursor):
    """
    Read one plain LEB128 varint, which no prefix code covers.

    Args:
        data (bytes): Buffer that holds the varint.
        cursor (int): Offset of the varint's first byte.

    Returns:
        tuple: (value, offset of the byte past the varint).

    Raises:
        ImageError: When the varint runs past the buffer or 64 bits.
    """
    value = 0
    shift = 0
    while True:
        if cursor >= len(data):
            raise ImageError('a plain varint runs past the end of its section')
        byte = data[cursor]
        cursor += 1
        value |= (byte & PAYLOAD_MASK) << shift
        if not byte & CONTINUATION_BIT:
            return value, cursor
        shift += PAYLOAD_BITS
        if shift >= MAX_VARINT_BITS:
            raise ImageError('a plain varint is longer than 64 bits')


def zigzag_decode(value):
    """
    Undo the zigzag coding of a signed number.

    Args:
        value (int): The coded number, non-negative.

    Returns:
        int: The signed number.
    """
    return (value >> 1) ^ -(value & 1)


class SideTableKind(object):
    """
    Indexes of the prefix codes of the side tables, as `SideTableByte` numbers them.
    """

    FLAGS = 0
    FRAME_CHANGES_SIZE = 1
    FIRST_FRAME_CHANGE = 2
    LATER_FRAME_CHANGE = 3
    FRAME = 4
    FRAME_MAP_START = 5
    FRAME_MAP_START_CONTINUATION = 6
    FRAME_MAP_SIZE = 7
    HANDLER_ROWS = 8
    HANDLER_START = 9
    HANDLER_SITES = 10
    HANDLER_TARGET = 11
    HANDLER_TARGET_CONTINUATION = 12
    CONSTRUCTED_CALLEE = 13
    CALL_SITE_HEAD = 14
    CALL_SITE_HEAD_CONTINUATION = 15
    PROLOGUE_CHECK_COUNT = 16
    PROLOGUE_CALL = 17
    PROLOGUE_CALL_CONTINUATION = 18
    PROLOGUE_RESUME = 19
    SITES_WITHOUT_CODE = 20
    INLINE_FRAME_COUNT = 21
    INLINE_FRAME_PARENT = 22
    INLINE_FUNCTION = 23
    INLINE_FUNCTION_CONTINUATION = 24
    SITES_WITH_DETAILS = 25
    SITES_SKIPPED = 26
    SITE_DETAILS = 27
    SITE_DETAILS_CONTINUATION = 28
    SITE_DETAILS_AFTER_INLINED = 29
    SITE_DETAILS_AFTER_INLINED_CONTINUATION = 30
    CALLED_BUILTIN = 31
    CALLED_BUILTIN_CONTINUATION = 32
    DISTANCE = 33
    DISTANCE_CONTINUATION = 34
    DISTANCE_AFTER_DETAILS = 35
    DISTANCE_AFTER_DETAILS_CONTINUATION = 36
    CONTINUATION = 37
    COUNT = 38
