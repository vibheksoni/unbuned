import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot import layout
from unbuned.bunaot.coded_texts import (
    CODE_BY_PREVIOUS_BYTE,
    NUMBER_OF_TEXT_CODES,
    PREFIX_LENGTH_CODE,
    TEXTS_IN_GROUP,
    CodedTexts,
)
from unbuned.bunaot.prefix_code import PrefixCode, PrefixCodeReader
from unbuned.bunaot.program_tables import PROGRAM_TABLE_NAMES, ProgramTables

HEADER_SIZE = 592
NUMBERS_OFFSET = 556
FUNCTION_COUNT = 7
FLAGS = (1 << 0) | (1 << 14)
CODE = b'\xc3' * 32

LATIN1 = 'alpha'
SECRET = 'secret'
HELLO = 'hello world'
WIDE = 'h\u00e9llo \u2713 \U0001d11e'
SHORT_LISTED = 'listed text'
PLACED = 'placed constant'
LONG = 'L' * 300 + ' end'
CODED = [
    'Error.prototype',
    'apple',
    'applesauce',
    'apply',
    'banana',
    'band',
    'bandana',
    'cat',
    'catalog',
    'zebra_[0]',
]


def canonical_words(lengths):
    """
    Assign canonical prefix code words to symbols by length.

    Args:
        lengths (dict): Symbol to word length, every length from 1 to 15.

    Returns:
        dict: Symbol to (word bits, length).
    """
    words = {}
    word = 0
    previous = 0
    for symbol, length in sorted(lengths.items(), key=lambda item: (item[1], item[0])):
        word <<= length - previous
        words[symbol] = (word, length)
        word += 1
        previous = length
    return words


def build_code_table(lengths, short_bits):
    """
    Write one prefix code table the way `PrefixCode::append` lays it out.

    Args:
        lengths (dict): Symbol to word length.
        short_bits (int): Bits that the short word table is indexed by.

    Returns:
        tuple: (table bytes, symbol to (word bits, length))
    """
    words = canonical_words(lengths)
    short = [0] * (1 << short_bits)
    covered = 0
    for symbol, (word, length) in words.items():
        if length <= short_bits:
            covered += 1
            for fill in range(1 << (short_bits - length)):
                short[(word << (short_bits - length)) | fill] = (length << 8) | symbol
    ordered = sorted(words.items(), key=lambda item: (item[1][1], item[0]))
    counts = [0] * 15
    for _symbol, (_word, length) in words.items():
        counts[length - 1] += 1
    first_word = 0
    for length in range(1, short_bits + 1):
        first_word = (first_word + counts[length - 1]) << 1
    table = struct.pack('<{}H'.format(len(short)), *short)
    table += struct.pack('<HH', first_word, covered)
    table += bytes(counts)
    table += bytes(symbol for symbol, _word in ordered)
    return table, words


class BitWriter(object):
    """
    Writes prefix code words most significant bit first, padded with one bits.
    """

    def __init__(self):
        """
        Start an empty stream.
        """
        self.bits = []

    def write(self, word, length):
        """
        Append one word.

        Args:
            word (int): Word bits.
            length (int): Word length.
        """
        for shift in range(length - 1, -1, -1):
            self.bits.append((word >> shift) & 1)

    def finish(self):
        """
        Pad the stream to whole bytes with one bits.

        Returns:
            bytes: The stream.
        """
        bits = self.bits + [1] * (-len(self.bits) % 8)
        return bytes(
            int(''.join(str(bit) for bit in bits[place:place + 8]), 2)
            for place in range(0, len(bits), 8)
        )


def encode_coded_texts(texts):
    """
    Encode ascending ASCII texts the way `CodedTexts::encode` does.

    Every code shares one table. Bytes that the texts use get short words,
    the prefix lengths get the same code, and a rarely used symbol gets a
    word longer than the short words reach so that the long word path runs.

    Args:
        texts (list): Ascending texts as str.

    Returns:
        bytes: The coded block.
    """
    raw = [text.encode('ascii') for text in texts]
    symbols = sorted(set(byte for text in raw for byte in text) | set(range(0, 12)))
    lengths = {symbol: 8 for symbol in symbols}
    lengths[symbols[-1]] = 12
    table, words = build_code_table(lengths, 8)

    places_size = (NUMBER_OF_TEXT_CODES + 1) * 4
    places = b''.join(
        struct.pack('<I', (places_size << 6) | (64 - 8)) for _code in range(NUMBER_OF_TEXT_CODES)
    )
    places += struct.pack('<I', ((places_size + len(table)) << 6) | 63)

    streams = []
    for first in range(0, len(raw), TEXTS_IN_GROUP):
        writer = BitWriter()
        previous_text = b''
        for number, text in enumerate(raw[first:first + TEXTS_IN_GROUP]):
            shared = 0
            if number:
                while shared < min(len(text), len(previous_text)) and text[shared] == previous_text[shared]:
                    shared += 1
                writer.write(*words[shared])
            for byte in text[shared:]:
                writer.write(*words[byte])
            writer.write(*words[0])
            previous_text = text
        streams.append(writer.finish())

    index = b''
    place = 0
    for stream in streams:
        index += struct.pack('<I', place)
        place += len(stream)
    return places + table + index + b''.join(streams)


def string_record(offset, length, is_16bit=False):
    """
    Pack one position-independent string record.

    Args:
        offset (int): Offset of the characters in `Text`.
        length (int): Length in characters, at most 255.
        is_16bit (bool): Whether the characters are UTF-16.

    Returns:
        bytes: The record.
    """
    flags = layout.STRING_HAS_TEXT | (layout.STRING_IS_16BIT if is_16bit else 0)
    return struct.pack('<II', offset << 8 | length, flags)


def build_image(include_coded=True, format_version=6):
    """
    Build an image that stores a string of every kind, format 6 by default.

    String numbers: 1 identifier `alpha`, 2 private name whose text is string
    3, 3 to 7 string words (record, 16 bit record, listed, placed, long
    record), then the coded texts.

    Args:
        include_coded (bool): Whether to append coded texts.
        format_version (int): Format version the header names; the layout is the same for 6 and 8.

    Returns:
        tuple: (image bytes, dict of expectations)
    """
    text = bytearray()

    def place(value, is_16bit=False):
        """
        Append characters to `Text`.

        Args:
            value (str): Characters to append.
            is_16bit (bool): Whether to store them as UTF-16.

        Returns:
            tuple: (offset, length in characters)
        """
        offset = len(text)
        encoded = value.encode('utf-16-le' if is_16bit else 'latin-1')
        text.extend(encoded)
        return offset, len(encoded) // (2 if is_16bit else 1)

    alpha = place(LATIN1)
    secret = place(SECRET)
    hello = place(HELLO)
    wide = place(WIDE, True)
    listed = place(SHORT_LISTED)
    placed = place(PLACED)
    long_range = place(LONG)

    long_strings = struct.pack('<I', listed[0] << 8 | listed[1])
    long_strings += struct.pack('<III', 0, long_range[0], long_range[1])

    headers = struct.pack('<II', 0, 0)
    headers += string_record(*alpha)
    headers += string_record(*secret)
    headers += string_record(*hello)
    headers += string_record(*wide, is_16bit=True)
    headers += struct.pack('<II', 1 << 8, layout.STRING_HAS_TEXT)
    end_of_string_headers = 6

    no_header = layout.STRING_HAS_TEXT | layout.STRING_HAS_NO_HEADER
    placed_bits = no_header | layout.STRING_IS_CODED | layout.STRING_HAS_LISTED_HASH
    words = [
        layout.STRING_HAS_TEXT | 3,
        layout.STRING_HAS_TEXT | 4,
        no_header | 0,
        placed_bits | 0,
        layout.STRING_HAS_TEXT | 5,
    ]
    coded = encode_coded_texts(CODED) if include_coded else b''
    strings = struct.pack('<{}I'.format(len(words)), *words) + coded

    end_of_identifiers = 3
    identifiers = bytes([0, 0, 2])
    identifiers += b'\x00' * (-len(identifiers) % 4)
    identifiers += struct.pack('<II', 2, 4)

    constants = struct.pack(
        '<III',
        placed[0] << layout.PLACED_STRING_LENGTH_BITS | placed[1],
        layout.STRING_HAS_TEXT | 3,
        0xABCDEF,
    )

    contents = {
        'Strings': strings,
        'LongStrings': long_strings,
        'Text': bytes(text),
        'Identifiers': identifiers,
        'StringConstants': constants,
        'StringHeaders': headers,
    }
    body = bytearray()
    ranges = {}
    for name in layout.SECTION_NAMES:
        content = contents.get(name, b'')
        while (HEADER_SIZE + len(body)) % 16:
            body.append(0)
        ranges[name] = (HEADER_SIZE + len(body), len(content))
        body.extend(content)
    while (HEADER_SIZE + len(body)) % 16:
        body.append(0)
    code_offset = HEADER_SIZE + len(body)
    size = code_offset + len(CODE)

    header = bytearray(HEADER_SIZE)
    struct.pack_into(
        layout.HEADER_FIXED_FORMAT, header, 0,
        layout.IMAGE_MAGIC, 0x1122334455667788, b'I' * 16, size, code_offset, len(CODE), 0, len(CODE),
        format_version, 0,
    )
    for index, name in enumerate(layout.SECTION_NAMES):
        struct.pack_into('<II', header, layout.SECTIONS_OFFSET + index * 8, *ranges[name])
    struct.pack_into('<II', header, layout.COUNTS_OFFSET, FUNCTION_COUNT, 0)
    struct.pack_into('<I', header, layout.FLAGS_OFFSET, FLAGS)
    struct.pack_into(
        '<7I', header, NUMBERS_OFFSET,
        0, 0, end_of_identifiers, end_of_string_headers, len(words), len(CODED) if include_coded else 0, 1,
    )
    image = bytes(header) + bytes(body) + CODE
    expected = {
        'end_of_identifiers': end_of_identifiers,
        'number_of_words': len(words),
        'code_offset': code_offset,
    }
    return image, expected


def build_graph_with_image(image, lead=24):
    """
    Wrap an image in a Bun graph blob whose tail points at it.

    Args:
        image (bytes): The image.
        lead (int): Bytes of filler in front of the image, a multiple of eight.

    Returns:
        tuple: (graph bytes, absolute offset of the image)
    """
    body = bytearray(b'\x00' * lead)
    image_at = len(body)
    body.extend(image)
    body.extend(b'\x00' * (-len(body) % 8))
    tail = len(body)
    body.extend(b'\xff' * 12)
    body.extend(struct.pack('<II', image_at, len(image)))
    body.extend(b'\xff' * 4)
    offsets_at = len(body)
    body.extend(struct.pack('<QIIIIII', offsets_at, tail, 0, 0, 0, 0, 1 << 14))
    body.extend(unbuned.BUN_TRAILER)
    graph = struct.pack('<Q', len(body)) + bytes(body)
    return graph, 8 + image_at


def build_split_pe(graph):
    """
    Build a PE whose graph lies in a `.bundata` section, as Bun 1.5 writes it.

    Args:
        graph (bytes): The graph blob, its length header included.

    Returns:
        bytes: The executable.
    """
    pe_offset = 0x80
    raw_offset = 0x200
    data = bytearray(raw_offset + len(graph))
    data[:2] = b'MZ'
    data[0x3C:0x40] = struct.pack('<I', pe_offset)
    data[pe_offset:pe_offset + 4] = b'PE\x00\x00'
    data[pe_offset + 6:pe_offset + 8] = struct.pack('<H', 1)
    section = pe_offset + 24
    data[section:section + 8] = b'.bundata'
    data[section + 8:section + 12] = struct.pack('<I', len(graph))
    data[section + 16:section + 20] = struct.pack('<I', len(graph))
    data[section + 20:section + 24] = struct.pack('<I', raw_offset)
    data[raw_offset:] = graph
    return bytes(data)


class PrefixCodeTests(unittest.TestCase):
    """
    The canonical prefix code reader against hand-built codes.
    """

    def test_short_and_long_words_decode(self):
        """
        A one bit short table reaches its long words through the long word table.
        """
        table, words = build_code_table({ord('a'): 1, ord('b'): 2, ord('c'): 3, ord('d'): 3}, 1)
        codes = struct.pack('<I', (8 << 6) | 63) + struct.pack('<I', ((8 + len(table)) << 6) | 63) + table
        code = PrefixCode(codes, 0)
        writer = BitWriter()
        message = b'abacddcb'
        for byte in message:
            writer.write(*words[byte])
        stream = writer.finish()
        reader = PrefixCodeReader(stream, 0, len(stream))
        self.assertEqual(bytes(reader.read(code) for _byte in message), message)

    def test_stream_past_its_end_reads_one_bits(self):
        """
        Past the last byte the reader sees one bits, as `lastBytes` pads them.
        """
        table, words = build_code_table({0: 1, 1: 1}, 1)
        codes = struct.pack('<I', (8 << 6) | 63) + struct.pack('<I', 0) + table
        code = PrefixCode(codes, 0)
        reader = PrefixCodeReader(b'', 0, 0)
        self.assertEqual(reader.read(code), 1)


class CodedTextTests(unittest.TestCase):
    """
    Coded texts decode back to the ascending texts they were encoded from.
    """

    def test_every_text_round_trips_across_groups(self):
        """
        Texts spanning two groups decode in order, prefixes included.
        """
        block = encode_coded_texts(CODED)
        texts = CodedTexts(block, len(CODED))
        self.assertEqual([text.decode() for text in texts.all()], CODED)
        self.assertEqual(texts.at(TEXTS_IN_GROUP + 1).decode(), CODED[TEXTS_IN_GROUP + 1])

    def test_a_number_past_the_count_is_refused(self):
        """
        Asking for a text that does not exist raises IndexError.
        """
        texts = CodedTexts(encode_coded_texts(CODED), len(CODED))
        with self.assertRaises(IndexError):
            texts.at(len(CODED))

    def test_context_codes_follow_the_previous_byte(self):
        """
        Lowercase letters, uppercase letters, digits and punctuation pick their own codes.
        """
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[ord('a')], 0)
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[ord('z')], 25)
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[ord('Q')], 26)
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[ord('7')], 27)
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[0], 28)
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[ord(']')], 38)
        self.assertEqual(CODE_BY_PREVIOUS_BYTE[ord('@')], 39)
        self.assertEqual(PREFIX_LENGTH_CODE, 40)


class ImageHeaderTests(unittest.TestCase):
    """
    The image header and its number ranges.
    """

    def test_header_fields_and_sections_parse(self):
        """
        Fixed fields, counts, flags and the section table read back.
        """
        data, expected = build_image()
        image = bunaot.Image(data)
        self.assertEqual(image.format_version, 6)
        self.assertTrue(image.is_supported_version)
        self.assertTrue(image.is_position_independent)
        self.assertEqual(image.function_count, FUNCTION_COUNT)
        self.assertEqual(image.header.code_offset, expected['code_offset'])
        self.assertEqual(image.code(), CODE)
        self.assertEqual(image.flag_names(), ['IsObfuscated', 'TakesNamesFromTables'])
        self.assertTrue(image.has_flag('IsObfuscated'))
        self.assertFalse(image.has_flag('RecordsOrder'))
        self.assertEqual(image.header.numbers_offset, NUMBERS_OFFSET)
        self.assertEqual(image.header.numbers.end_of_identifiers, expected['end_of_identifiers'])

    def test_format_8_reads_with_the_header_of_format_6(self):
        """
        Format 8 keeps the header of format 6, so its number ranges are found at the same offset.
        """
        self.assertEqual(layout.SUPPORTED_FORMAT_VERSIONS, (6, 8))
        self.assertEqual(layout.NUMBER_RANGES_OFFSETS[8], NUMBERS_OFFSET)
        data, expected = build_image(format_version=8)
        image = bunaot.Image(data)
        self.assertEqual(image.format_version, 8)
        self.assertTrue(image.is_supported_version)
        self.assertEqual(image.header.numbers_offset, NUMBERS_OFFSET)
        self.assertEqual(image.header.code_offset, expected['code_offset'])
        self.assertNotIn('unverified', bunaot.describe_image(image))
        self.assertEqual(bunaot.ImageText(image).string(1), LATIN1)

    def test_a_format_between_the_supported_ones_is_unverified(self):
        """
        Format 7 was never released, so the reader labels it unverified.
        """
        image = bunaot.Image(build_image(format_version=7)[0])
        self.assertFalse(image.is_supported_version)
        self.assertIn('format 7 (unverified version)', bunaot.describe_image(image))

    def test_number_ranges_are_found_when_their_offset_moves(self):
        """
        An engine with a longer runtime table moves the ranges; the validated search still finds them.
        """
        data, _expected = build_image()
        moved = bytearray(data)
        numbers = bytes(moved[NUMBERS_OFFSET:NUMBERS_OFFSET + 28])
        moved[NUMBERS_OFFSET:NUMBERS_OFFSET + 28] = b'\x00' * 28
        moved[NUMBERS_OFFSET + 8:NUMBERS_OFFSET + 36] = numbers
        moved[layout.FLAGS_OFFSET + 4:layout.FLAGS_OFFSET + 8] = b'\x00' * 4
        image = bunaot.Image(bytes(moved))
        self.assertEqual(image.header.numbers_offset, NUMBERS_OFFSET + 8)

    def test_bad_magic_and_short_buffers_are_refused(self):
        """
        Bytes without the magic, or cut short, raise ImageError.
        """
        data, _expected = build_image()
        with self.assertRaises(bunaot.ImageError):
            bunaot.Image(b'NOTANIMG' + data[8:])
        with self.assertRaises(bunaot.ImageError):
            bunaot.Image(data[:1000])

    def test_a_section_past_the_image_end_is_refused(self):
        """
        A section range that leaves the image raises ImageError.
        """
        data = bytearray(build_image()[0])
        struct.pack_into('<II', data, layout.SECTIONS_OFFSET, 0, len(data) * 2)
        with self.assertRaises(bunaot.ImageError):
            bunaot.Image(bytes(data))



class ProgramTableDirectoryTests(unittest.TestCase):
    """
    The directory of program tables in each format.
    """

    def test_format_8_drops_one_table_and_adds_another(self):
        """
        Format 8 drops `staticsLayout` and lists `identifiersOfEngineNames` behind `identifiersOfEngineSymbols`.
        """
        six, eight = PROGRAM_TABLE_NAMES[6], PROGRAM_TABLE_NAMES[8]
        self.assertEqual((len(six), len(eight)), (103, 103))
        self.assertIn('staticsLayout', six)
        self.assertNotIn('staticsLayout', eight)
        self.assertNotIn('identifiersOfEngineNames', six)
        symbols = eight.index('identifiersOfEngineSymbols')
        self.assertEqual(eight[symbols + 1], 'identifiersOfEngineNames')
        self.assertEqual([name for name in six if name != 'staticsLayout'],
                         [name for name in eight if name != 'identifiersOfEngineNames'])
        self.assertEqual(eight.index('moduleStartSteps'), six.index('moduleStartSteps'))

    def test_a_format_without_a_directory_is_refused(self):
        """
        Program tables of a format whose directory is not known are refused.
        """
        image = bunaot.Image(build_image(format_version=7)[0])
        with self.assertRaises(bunaot.ImageError):
            ProgramTables(image)

class ImageTextTests(unittest.TestCase):
    """
    Every string storage kind resolves to its text.
    """

    def setUp(self):
        """
        Read the strings of the synthetic image.
        """
        self.text = bunaot.ImageText(bunaot.Image(build_image()[0]))

    def test_identifiers_and_string_words_resolve(self):
        """
        Identifiers, records, 16 bit records, listed, placed and long strings read back.
        """
        self.assertIsNone(self.text.string(0))
        self.assertEqual(self.text.string(1), LATIN1)
        self.assertEqual(self.text.string(3), HELLO)
        self.assertEqual(self.text.string(4), WIDE)
        self.assertEqual(self.text.string(5), SHORT_LISTED)
        self.assertEqual(self.text.string(6), PLACED)
        self.assertEqual(self.text.string(7), LONG)

    def test_coded_texts_follow_the_string_words(self):
        """
        String numbers past the words are the coded texts, in order.
        """
        first = self.text.end_of_strings_with_words
        self.assertEqual(self.text.number_of_strings, first + len(CODED))
        self.assertEqual([self.text.string(first + index) for index in range(len(CODED))], CODED)

    def test_storage_kinds_are_named(self):
        """
        Each string number reports where its text is stored.
        """
        kinds = [entry.kind for entry in self.text.strings()]
        self.assertEqual(kinds[:8], ['none', 'identifier', 'identifier', 'record', 'record', 'listed', 'placed', 'record'])
        self.assertEqual(set(kinds[8:]), {'coded'})

    def test_identifier_kinds_and_listed_texts(self):
        """
        A private name takes its text from the other identifiers list.
        """
        identifiers = list(self.text.identifiers())
        self.assertEqual(identifiers[1].kind, 'Text')
        self.assertEqual(identifiers[1].text, LATIN1)
        self.assertEqual(identifiers[2].kind, 'PrivateName')
        self.assertEqual(identifiers[2].text, HELLO)

    def test_string_constants_are_placed_then_words(self):
        """
        Constants below the placed count are placed strings, later ones are string words.
        """
        constants = list(self.text.string_constants())
        self.assertEqual([(entry.kind, entry.text) for entry in constants], [('placed', PLACED), ('record', HELLO)])

    def test_an_image_without_coded_texts_reads(self):
        """
        An image whose Strings section holds only words has no coded texts.
        """
        text = bunaot.ImageText(bunaot.Image(build_image(include_coded=False)[0]))
        self.assertEqual(text.number_of_strings, text.end_of_strings_with_words)
        self.assertEqual(text.string(7), LONG)


class LocateTests(unittest.TestCase):
    """
    Finding the image inside a graph and inside an executable.
    """

    def test_the_graph_pointer_finds_the_image(self):
        """
        The tail pointer whose length matches the header size wins.
        """
        image, _expected = build_image()
        graph, image_at = build_graph_with_image(image)
        location = bunaot.find_image(graph)
        self.assertEqual((location.offset, location.size, location.found_by), (image_at, len(image), 'graph pointer'))

    def test_the_magic_scan_finds_an_image_without_a_pointer(self):
        """
        A graph without a trailer still yields its image through the magic scan.
        """
        image, _expected = build_image()
        graph = struct.pack('<Q', 0) + b'\x00' * 8 + image
        location = bunaot.find_image(graph)
        self.assertEqual((location.offset, location.found_by), (16, 'magic scan'))

    def test_a_misaligned_or_implausible_magic_is_ignored(self):
        """
        Magic bytes off the eight byte grid or with a size past the end are not an image.
        """
        self.assertIsNone(bunaot.find_image(b'\x00' * 3 + layout.IMAGE_MAGIC + b'\x00' * 200))
        fake = layout.IMAGE_MAGIC + b'\x00' * 24 + struct.pack('<QQ', 10 ** 9, 1) + b'\x00' * 200
        self.assertIsNone(bunaot.find_image(fake))

    def test_split_pe_layout_is_located_and_named(self):
        """
        A PE without `.bun` falls back to its first `.bundata` section.
        """
        graph, _image_at = build_graph_with_image(build_image()[0])
        data = build_split_pe(graph)
        section, _stop_at_nul, error_message = unbuned.find_bun_section_any(data)
        self.assertIsNone(error_message)
        self.assertEqual((section.container, section.name, section.file_offset, section.size), ('pe', '.bundata', 0x200, len(graph)))


class AotCommandTests(unittest.TestCase):
    """
    The unbuned command line on an AOT compiled executable.
    """

    def setUp(self):
        """
        Write a split-layout PE that holds the synthetic image.
        """
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        graph, _image_at = build_graph_with_image(build_image()[0])
        self.executable = self.root / 'app.exe'
        self.executable.write_bytes(build_split_pe(graph))

    def tearDown(self):
        """
        Remove the temporary directory.
        """
        self.directory.cleanup()

    def test_extraction_writes_the_decoded_tables(self):
        """
        Extracting writes the manifest, strings, identifiers and constants.
        """
        output = self.root / 'out'
        with redirect_stdout(io.StringIO()):
            ok = unbuned.extract_bun_js(self.executable, output_dir=output, quiet=True)
        self.assertTrue(ok)
        names = sorted(path.name for path in output.iterdir())
        self.assertEqual(names, ['identifiers.json', 'image.json', 'string-constants.json', 'strings.json', 'strings.txt'])
        manifest = json.loads((output / 'image.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['format_version'], 6)
        self.assertEqual(manifest['function_count'], FUNCTION_COUNT)
        self.assertEqual(manifest['container']['name'], '.bundata')
        strings = json.loads((output / 'strings.json').read_text(encoding='utf-8'))
        self.assertEqual(strings[4]['text'], WIDE)
        self.assertEqual(strings[-1]['text'], CODED[-1])
        lines = (output / 'strings.txt').read_text(encoding='utf-8').splitlines()
        self.assertIn('3\trecord\t' + HELLO, lines)

    def test_inspect_reports_the_image(self):
        """
        `--inspect` describes the image without writing files.
        """
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = unbuned.main([str(self.executable), '--inspect'])
        self.assertEqual(code, 0)
        report = buffer.getvalue()
        self.assertIn('AOT image: BUNAOT01 format 6', report)
        self.assertIn('Compiled functions: {}'.format(FUNCTION_COUNT), report)
        self.assertIn('Obfuscated', report)

    def test_inspect_json_carries_the_manifest(self):
        """
        `--inspect --json` prints the image manifest.
        """
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = unbuned.main([str(self.executable), '--inspect', '--json'])
        self.assertEqual(code, 0)
        manifest = json.loads(buffer.getvalue())
        self.assertEqual(manifest['found_by'], 'graph pointer')
        self.assertEqual(len(manifest['sections']), len(layout.SECTION_NAMES))


if __name__ == '__main__':
    unittest.main()
