"""
Every string of an image, by the string number that compiled code names it with.

String numbers fall in three runs, as `ImageText::wordOf` lays them out:

* below `endOfIdentifiers`: identifiers, whose text is the string header or
  record of the same number;
* up to `endOfIdentifiers + numberOfStringWords`: one `ImageStringWord` each,
  naming a string header or record, a long string listed in `LongStrings`,
  or a placed constant;
* past those: coded texts, compressed at the tail of the `Strings` section.
"""

import collections
import struct

from .coded_texts import CodedTexts
from .header import align_up
from .layout import (
    IDENTIFIER_KIND_BITS,
    IDENTIFIER_KIND_MASK,
    OTHER_IDENTIFIER_SIZE,
    PLACED_STRING_LENGTH_BITS,
    PLACED_STRING_LENGTH_MASK,
    PROPERTY_KEY_KINDS,
    STATIC_STRING_IS_8BIT,
    STRING_HAS_IDENTIFIER_NUMBER,
    STRING_HAS_LISTED_HASH,
    STRING_HAS_NO_HEADER,
    STRING_HAS_TEXT,
    STRING_IS_16BIT,
    STRING_IS_ATOM,
    STRING_IS_CODED,
    STRING_LENGTH_BITS,
    STRING_LENGTH_MASK,
    STRING_NUMBER_MASK,
    STRING_RECORD_SIZE,
    WELL_KNOWN_SYMBOLS,
)

StringEntry = collections.namedtuple('StringEntry', ['number', 'kind', 'text'])
IdentifierEntry = collections.namedtuple('IdentifierEntry', ['number', 'kind', 'detail', 'text'])
ConstantEntry = collections.namedtuple('ConstantEntry', ['number', 'kind', 'text'])


def unpack_words(data, count=None):
    """
    Read little-endian `u32` words from the front of a buffer.

    Args:
        data (bytes): Buffer to read.
        count (int|None): Number of words, default as many as fit.

    Returns:
        tuple: The words.
    """
    if count is None:
        count = len(data) // 4
    return struct.unpack_from('<{}I'.format(count), data, 0)


def decode_characters(raw, is_16bit):
    """
    Turn the characters of one image string into text.

    Args:
        raw (bytes): The string's bytes in the `Text` section.
        is_16bit (bool): Whether the string holds UTF-16 code units.

    Returns:
        str: The text, with any lone surrogate kept as it is.
    """
    if is_16bit:
        return raw.decode('utf-16-le', 'surrogatepass')
    return raw.decode('latin-1')


class ImageText(object):
    """
    Resolves string numbers, identifiers and string constants to text.
    """

    def __init__(self, image):
        """
        Read the string tables of an image.

        Args:
            image (Image): The image whose strings to read.
        """
        numbers = image.header.numbers
        self.end_of_identifiers = numbers.end_of_identifiers
        self._identifier_entries = None
        strings = image.section('Strings')
        self.words = unpack_words(strings, numbers.number_of_string_words)
        self.coded = CodedTexts(strings[numbers.number_of_string_words * 4:], numbers.number_of_coded_texts)
        self.listed = unpack_words(image.section('LongStrings'))
        self.text = image.section('Text')

        identifiers = image.section('Identifiers')
        self.identifier_bytes = identifiers[:numbers.end_of_identifiers]
        others = identifiers[align_up(numbers.end_of_identifiers, 4):]
        self.other_identifiers = dict(
            struct.unpack_from('<II', others, place)
            for place in range(0, len(others) - OTHER_IDENTIFIER_SIZE + 1, OTHER_IDENTIFIER_SIZE)
        )

        constants = unpack_words(image.section('StringConstants'))
        placed = numbers.number_of_placed_constants
        self.constant_words = constants[:len(constants) - placed]
        self.placed_hashes = constants[len(constants) - placed:]

        self.record_size = image.header.string_record_size
        self.headers = image.section('StringHeaders')
        self.text_address = image.header.address + image.header.sections['Text'].offset
        self.decoded_coded_texts = None

    @property
    def end_of_strings_with_words(self):
        """
        First string number of the coded texts.

        Returns:
            int: `endOfIdentifiers + numberOfStringWords`.
        """
        return self.end_of_identifiers + len(self.words)

    @property
    def number_of_strings(self):
        """
        Number of string numbers the image defines.

        Returns:
            int: Identifiers, string words and coded texts together.
        """
        return self.end_of_strings_with_words + len(self.coded)

    def word_of(self, number):
        """
        Find the `ImageStringWord` of a string number.

        Args:
            number (int): String number.

        Returns:
            int: The word's bits, 0 for a string without text.
        """
        if number < self.end_of_identifiers:
            return STRING_HAS_TEXT | STRING_IS_ATOM | STRING_HAS_IDENTIFIER_NUMBER | number if number else 0
        if number < self.end_of_strings_with_words:
            return self.words[number - self.end_of_identifiers]
        return STRING_HAS_TEXT | STRING_HAS_NO_HEADER | STRING_IS_CODED | (number - self.end_of_strings_with_words)

    @staticmethod
    def kind_of_word(word):
        """
        Name the storage that a string word points into.

        Args:
            word (int): The word's bits.

        Returns:
            str: One of `none`, `identifier`, `record`, `listed`, `placed`, `coded`.
        """
        if not word:
            return 'none'
        if not word & STRING_HAS_NO_HEADER:
            return 'identifier' if word & STRING_HAS_IDENTIFIER_NUMBER else 'record'
        coded_bits = word & (STRING_IS_CODED | STRING_HAS_LISTED_HASH)
        if coded_bits == STRING_IS_CODED:
            return 'coded'
        if coded_bits == STRING_IS_CODED | STRING_HAS_LISTED_HASH:
            return 'placed'
        return 'listed'

    def listed_range(self, index):
        """
        Read the range of a long string listed in `LongStrings`.

        Args:
            index (int): Index of the string's first word.

        Returns:
            tuple: (offset in `Text`, length in characters)
        """
        first = self.listed[index]
        if first & STRING_LENGTH_MASK:
            return first >> STRING_LENGTH_BITS, first & STRING_LENGTH_MASK
        return self.listed[index + 1], self.listed[index + 2]

    def header_range(self, number):
        """
        Read the range of the string that a header or record holds.

        Args:
            number (int): String header number.

        Returns:
            tuple: (offset in `Text`, length in characters, is_16bit)
        """
        if self.record_size == STRING_RECORD_SIZE:
            range_or_index, hash_and_flags = struct.unpack_from('<II', self.headers, number * STRING_RECORD_SIZE)
            is_16bit = bool(hash_and_flags & STRING_IS_16BIT)
            length = range_or_index & STRING_LENGTH_MASK
            if length:
                return range_or_index >> STRING_LENGTH_BITS, length, is_16bit
            if not hash_and_flags:
                return 0, 0, False
            offset, length = self.listed_range(range_or_index >> STRING_LENGTH_BITS)
            return offset, length, is_16bit
        _ref_count, length, characters, hash_and_flags, _unused = struct.unpack_from(
            '<IIQII', self.headers, number * self.record_size
        )
        if not length:
            return 0, 0, False
        return characters - self.text_address, length, not hash_and_flags & STATIC_STRING_IS_8BIT

    def coded_text(self, number):
        """
        Decode one coded text, decoding all of them on first use.

        Args:
            number (int): Coded text number.

        Returns:
            str: The text.
        """
        if self.decoded_coded_texts is None:
            self.decoded_coded_texts = self.coded.all()
        return self.decoded_coded_texts[number].decode('latin-1')

    def view(self, word):
        """
        Read the text that a string word names.

        Args:
            word (int): The word's bits.

        Returns:
            str|None: The text, or None for a word without text.
        """
        if not word:
            return None
        number = word & STRING_NUMBER_MASK
        is_16bit = bool(word & STRING_IS_16BIT)
        kind = self.kind_of_word(word)
        if kind == 'coded':
            return self.coded_text(number)
        if kind == 'placed':
            placed = self.constant_words[number]
            offset, length = placed >> PLACED_STRING_LENGTH_BITS, placed & PLACED_STRING_LENGTH_MASK
        elif kind == 'listed':
            offset, length = self.listed_range(number)
        else:
            offset, length, is_16bit = self.header_range(number)
        width = 2 if is_16bit else 1
        return decode_characters(self.text[offset:offset + length * width], is_16bit)

    def string(self, number):
        """
        Read the text of a string number.

        Args:
            number (int): String number.

        Returns:
            str|None: The text, or None for a string without text.
        """
        return self.view(self.word_of(number))

    def strings(self):
        """
        Read every string number of the image.

        Returns:
            generator: StringEntry per string number, in order.
        """
        for number in range(self.number_of_strings):
            word = self.word_of(number)
            yield StringEntry(number, self.kind_of_word(word), self.view(word))

    def identifier_entries(self):
        """
        Every identifier of the image, read once and then kept.

        Returns:
            list: IdentifierEntry per identifier number, in order.
        """
        if self._identifier_entries is None:
            self._identifier_entries = list(self.identifiers())
        return self._identifier_entries

    def identifiers(self):
        """
        Read every identifier of the image with its property key kind.

        Returns:
            generator: IdentifierEntry per identifier number, in order.
        """
        for number in range(self.end_of_identifiers):
            byte = self.identifier_bytes[number]
            kind_number = byte & IDENTIFIER_KIND_MASK
            kind = PROPERTY_KEY_KINDS[kind_number] if kind_number < len(PROPERTY_KEY_KINDS) else str(kind_number)
            detail = byte >> IDENTIFIER_KIND_BITS
            if kind == 'Text':
                text_number = number if number else None
            else:
                text_plus_one = self.other_identifiers.get(number, 0)
                text_number = text_plus_one - 1 if text_plus_one else None
            if kind == 'WellKnownSymbol' and detail < len(WELL_KNOWN_SYMBOLS):
                detail = WELL_KNOWN_SYMBOLS[detail]
            text = None if text_number is None else self.string(text_number)
            yield IdentifierEntry(number, kind, detail, text)

    def string_constants(self):
        """
        Read every string constant that compiled code loads by constant number.

        Constants below the placed count are placed strings whose range is the
        constant word itself, every other constant word is an `ImageStringWord`.

        Returns:
            generator: ConstantEntry per constant number, in order.
        """
        placed = len(self.placed_hashes)
        for number, constant in enumerate(self.constant_words):
            if number < placed:
                word = STRING_HAS_TEXT | STRING_HAS_NO_HEADER | STRING_IS_CODED | STRING_HAS_LISTED_HASH | number
            else:
                word = constant
            yield ConstantEntry(number, self.kind_of_word(word), self.view(word))
