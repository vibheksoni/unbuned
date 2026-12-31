"""
Canonical prefix codes as `AOTPrefixCode.h` writes them.

A block of codes opens with one `u32` place per code plus one that marks the
end of the codes. A place holds the byte offset of the code's table in its
upper 26 bits and `64 - shortCodeBits` in its lower 6. The table starts with
`2 ** shortCodeBits` little-endian `u16` short words, each holding a word
length in its high byte and a symbol in its low byte, or a zero length for
words longer than `shortCodeBits`. Those are found through the long word
table behind the short words: a `u16` first word, a `u16` count of symbols
that short words already cover, fifteen counts of words by length, and the
symbols in canonical order.

The bit stream is read most significant bit first, four bytes at a time in
big-endian order, and is padded with one bits past its end.
"""

import struct

MAX_LENGTH = 15
END_OF_STREAM = 256
BITS_OF_SHIFT = 6
MASK64 = (1 << 64) - 1


class PrefixCode(object):
    """
    One canonical prefix code, decoded from its table.
    """

    __slots__ = ('shift', 'short_bits', 'short_words', 'first_word', 'counts', 'symbols')

    def __init__(self, codes, number):
        """
        Read the table of one code out of a block of codes.

        Args:
            codes (bytes): The block, starting at its table of places.
            number (int): Index of the code within the block.
        """
        place, = struct.unpack_from('<I', codes, number * 4)
        table = place >> BITS_OF_SHIFT
        self.shift = place & ((1 << BITS_OF_SHIFT) - 1)
        self.short_bits = 64 - self.shift
        short_count = 1 << self.short_bits
        self.short_words = struct.unpack_from('<{}H'.format(short_count), codes, table)
        long_words = table + 2 * short_count
        self.first_word, covered = struct.unpack_from('<HH', codes, long_words)
        counts_at = long_words + 4
        self.counts = tuple(codes[counts_at:counts_at + MAX_LENGTH])
        symbols_at = counts_at + MAX_LENGTH + covered
        self.symbols = codes[symbols_at:symbols_at + sum(self.counts)]

    def long_word(self, next_bits):
        """
        Find a word longer than the short words reach.

        Args:
            next_bits (int): The next fifteen bits of the stream.

        Returns:
            tuple: (word length, symbol), or (0, END_OF_STREAM) when no word matches.
        """
        first_word = self.first_word
        place = 0
        for length in range(self.short_bits + 1, MAX_LENGTH + 1):
            word = next_bits >> (MAX_LENGTH - length)
            count = self.counts[length - 1]
            if first_word <= word < first_word + count:
                return length, self.symbols[place + word - first_word]
            place += count
            first_word = ((first_word + count) << 1) & 0xFFFFFFFF
        return 0, END_OF_STREAM


def end_of_codes(codes, number_of_codes):
    """
    Find where a block of codes ends.

    Args:
        codes (bytes): The block, starting at its table of places.
        number_of_codes (int): Number of codes in the block.

    Returns:
        int: Offset of the first byte past the codes.
    """
    place, = struct.unpack_from('<I', codes, number_of_codes * 4)
    return place >> BITS_OF_SHIFT


def read_codes(codes, number_of_codes):
    """
    Decode every code of a block.

    Args:
        codes (bytes): The block, starting at its table of places.
        number_of_codes (int): Number of codes in the block.

    Returns:
        list: One PrefixCode per code number.
    """
    return [PrefixCode(codes, number) for number in range(number_of_codes)]


class PrefixCodeReader(object):
    """
    Reads symbols from a bit stream, each through the code that the caller names.
    """

    __slots__ = ('data', 'cursor', 'end', 'bits', 'count')

    def __init__(self, data, begin, end):
        """
        Start reading a stream.

        Args:
            data (bytes): Buffer that holds the stream.
            begin (int): Offset of the stream's first byte.
            end (int): Offset past the stream's last byte.
        """
        self.data = data
        self.cursor = begin
        self.end = end
        self.bits = 0
        self.count = 0

    def fill(self):
        """
        Move the next four bytes of the stream into the bit buffer.
        """
        cursor = self.cursor
        if self.end - cursor >= 4:
            following = int.from_bytes(self.data[cursor:cursor + 4], 'big')
            self.cursor = cursor + 4
        else:
            following = 0xFFFFFFFF
            shift = 24
            while cursor < self.end:
                following ^= (~self.data[cursor] & 0xFF) << shift
                cursor += 1
                shift -= 8
            self.cursor = self.end
        self.bits |= following << (32 - self.count)
        self.count += 32

    def read(self, code):
        """
        Read one symbol.

        Args:
            code (PrefixCode): The code that the symbol is written in.

        Returns:
            int: The symbol, or END_OF_STREAM past the last word.
        """
        if self.count < MAX_LENGTH:
            self.fill()
        word = code.short_words[self.bits >> code.shift]
        length = word >> 8
        if length:
            symbol = word & 0xFF
        else:
            length, symbol = code.long_word(self.bits >> (64 - MAX_LENGTH))
        self.bits = (self.bits << length) & MASK64
        self.count -= length
        return symbol
