"""
Texts that `AOTCodedTexts.cpp` compresses with prefix codes.

The texts are ASCII, sorted ascending and cut into groups of eight. The block
opens with 41 prefix codes, then one `u32` per group with the offset of the
group's stream behind that index. Each byte is read through the code chosen
by the byte before it: one code per lowercase letter, one for uppercase
letters, one for digits, one per punctuation byte, and one for any other byte.
Every text but the first of a group starts with the length of the prefix it
shares with the text before it, read through its own code. A zero byte ends a
text.
"""

import struct

from .prefix_code import END_OF_STREAM, PrefixCodeReader, end_of_codes, read_codes

TEXTS_IN_GROUP = 8
PUNCTUATION = (0, ord('.'), ord('('), ord(')'), ord('_'), ord('$'), ord(' '), ord('"'), ord("'"), ord('['), ord(']'))
UPPERCASE_CODE = 26
DIGIT_CODE = 27
FIRST_PUNCTUATION_CODE = 28
OTHER_BYTE_CODE = FIRST_PUNCTUATION_CODE + len(PUNCTUATION)
PREFIX_LENGTH_CODE = OTHER_BYTE_CODE + 1
NUMBER_OF_TEXT_CODES = PREFIX_LENGTH_CODE + 1


def build_code_by_previous_byte():
    """
    Map each byte to the code that the byte after it is read through.

    Returns:
        tuple: 256 code numbers.
    """
    codes = [OTHER_BYTE_CODE] * 256
    for letter in range(ord('a'), ord('z') + 1):
        codes[letter] = letter - ord('a')
    for letter in range(ord('A'), ord('Z') + 1):
        codes[letter] = UPPERCASE_CODE
    for digit in range(ord('0'), ord('9') + 1):
        codes[digit] = DIGIT_CODE
    for index, byte in enumerate(PUNCTUATION):
        codes[byte] = FIRST_PUNCTUATION_CODE + index
    return tuple(codes)


CODE_BY_PREVIOUS_BYTE = build_code_by_previous_byte()


class CodedTexts(object):
    """
    The coded texts of an image, decoded group by group.
    """

    def __init__(self, data, count):
        """
        Read the codes and the group index of a block of coded texts.

        Args:
            data (bytes): The block, starting at its table of places.
            count (int): Number of texts in the block.
        """
        self.data = data
        self.count = count
        self.codes = read_codes(data, NUMBER_OF_TEXT_CODES) if count else []
        self.index = end_of_codes(data, NUMBER_OF_TEXT_CODES) if count else 0
        self.number_of_groups = (count + TEXTS_IN_GROUP - 1) // TEXTS_IN_GROUP
        self.first_group = self.index + self.number_of_groups * 4

    def __len__(self):
        """
        Number of texts in the block.

        Returns:
            int: The text count.
        """
        return self.count

    def group_begin(self, group):
        """
        Find where the stream of one group starts.

        Args:
            group (int): Group number.

        Returns:
            int: Offset of the group's first byte within the block.
        """
        place, = struct.unpack_from('<I', self.data, self.index + group * 4)
        return self.first_group + place

    def read_text(self, reader, text, is_first_of_group):
        """
        Read one text, which may reuse a prefix of the text before it.

        Args:
            reader (PrefixCodeReader): Reader positioned at the text.
            text (bytearray): The text before it, replaced by the text read.
            is_first_of_group (bool): Whether the text opens its group.
        """
        if is_first_of_group:
            del text[:]
        else:
            shared = reader.read(self.codes[PREFIX_LENGTH_CODE])
            del text[min(shared, len(text)):]
        codes = self.codes
        previous = text[-1] if text else 0
        while True:
            byte = reader.read(codes[CODE_BY_PREVIOUS_BYTE[previous]])
            if not byte or byte == END_OF_STREAM:
                return
            text.append(byte)
            previous = byte

    def group(self, group):
        """
        Decode every text of one group.

        Args:
            group (int): Group number.

        Returns:
            list: The texts of the group as bytes, in order.
        """
        reader = PrefixCodeReader(self.data, self.group_begin(group), len(self.data))
        first = group * TEXTS_IN_GROUP
        text = bytearray()
        texts = []
        for number in range(first, min(first + TEXTS_IN_GROUP, self.count)):
            self.read_text(reader, text, number == first)
            texts.append(bytes(text))
        return texts

    def at(self, number):
        """
        Decode one text.

        Args:
            number (int): Text number.

        Returns:
            bytes: The text.

        Raises:
            IndexError: When `number` is not below the text count.
        """
        if not 0 <= number < self.count:
            raise IndexError('coded text {} out of {}'.format(number, self.count))
        return self.group(number // TEXTS_IN_GROUP)[number % TEXTS_IN_GROUP]

    def all(self):
        """
        Decode every text of the block.

        Returns:
            list: Every text as bytes, by number.
        """
        texts = []
        for group in range(self.number_of_groups):
            texts.extend(self.group(group))
        return texts
