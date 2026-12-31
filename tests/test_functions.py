import collections
import mmap
import struct
import time
import types
import unittest
from pathlib import Path

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.errors import ImageError
from unbuned.bunaot.functions import ConstructEntry, FunctionTable
from unbuned.bunaot.functions_index import decode_starts, decode_units
from unbuned.bunaot.functions_layout import (
    CONSTRUCT_ALLOCATES_THIS,
    CONSTRUCT_ONLY_RETURNS,
    FUNCTION_KIND_FIELDS,
    FUNCTION_TRACE_FIELDS,
    LISTED_PLACE_FLAG,
    WHOLE_PLACES,
    WIDE_GROUP_FLAG,
)
from unbuned.bunaot.functions_records import decode_closure_word, decode_kind, decode_trace
from unbuned.bunaot.header import SectionRange
from unbuned.bunaot.program_tables import ProgramTables
from unbuned.bunaot.text import ImageText

CLAUDE_PATH = Path('C:/Users/win/.local/bin/claude.exe')
FixedPart = collections.namedtuple(
    'FixedPart',
    ['closure_functions_first', 'closure_functions_end', 'closure_functions_omitted_word_count'],
)
BASE_STARTS = (0x00, 0x20, 0x40, 0x80, 0xC0, 0xE0)
BASE_FUNCTIONS_END = 0x100
BASE_CLOSURE_OFFSETS = (0x40, 0x80, 0xC0)
UNIT_FUNCTION_IDS = (0, 1, 3, 4, 5, 6)
UNIT_SIDE_TABLES = (0, 8, 16, 24, 32, 40)
SIDE_TABLE_SIZE = 64
TEXTS = {7: 'alpha', 9: 'beta', 12: 'hidden'}


def pack_bits(fields, values):
    """
    Pack named bit fields into one integer.

    Args:
        fields (tuple): (name, shift, width) for each field.
        values (dict): Field name to the value to store, absent fields are zero.

    Returns:
        int: The packed bits.
    """
    raw = 0
    for name, shift, width in fields:
        raw |= (values.get(name, 0) & ((1 << width) - 1)) << shift
    return raw


def pack_words(values):
    """
    Pack `u32` words little-endian.

    Args:
        values (list): The words.

    Returns:
        bytes: The packed words.
    """
    return struct.pack('<{}I'.format(len(values)), *values)


def pack_number24(values):
    """
    Pack `u24` numbers little-endian.

    Args:
        values (list): The numbers.

    Returns:
        bytes: Three bytes per number.
    """
    return b''.join(value.to_bytes(3, 'little') for value in values)


def encode_ascending(functions):
    """
    Encode numbers the way `AscendingNumberTable::create` does.

    Args:
        functions (list): The numbers, one per entry.

    Returns:
        list: The `u32` words of the table.
    """
    words = [0] * ((len(functions) + 31) // 32 * 2)
    end_of_bits = len(words) * 32
    for first in range(0, len(functions), 32):
        values = functions[first:first + 32]
        group = first // 32 * 2
        words[group] = values[0]
        if values != sorted(values) or values[-1] - values[0] > 512:
            words[group + 1] = len(words) | 0x80000000
            words.extend(values)
            end_of_bits = len(words) * 32
            continue
        words[group + 1] = end_of_bits
        for entry in range(1, len(values)):
            end_of_bits += values[entry] - values[entry - 1]
            while len(words) * 32 <= end_of_bits:
                words.append(0)
            words[end_of_bits // 32] |= 1 << end_of_bits % 32
            end_of_bits += 1
    return words


def encode_starts(starts):
    """
    Encode unit starts the way `FunctionStarts::encode` does.

    Args:
        starts (list): The start of each unit, ascending.

    Returns:
        bytes: The `FunctionStarts` section.
    """
    count = len(starts)
    entries = list(starts) + [0xFFFFFFFF]
    first_group = (count + 2) // 2
    group_count = (count + 32) // 32
    steps = [0] * (2 * first_group)
    groups = [0] * group_count
    for group in range(group_count):
        first = group * 32
        last = min(first + 32, count + 1) - 1
        start = entries[first]
        if start < WIDE_GROUP_FLAG and entries[last] - start <= 0xFFFF:
            groups[group] = start
            for index in range(first, last + 1):
                steps[index] = entries[index] - start
            continue
        groups[group] = WIDE_GROUP_FLAG | len(groups)
        groups.extend(entries[index] if index < len(entries) else 0xFFFFFFFF for index in range(first, first + 32))
    return struct.pack('<{}H'.format(len(steps)), *steps) + pack_words(groups)


def encode_functions(side_tables, numbers):
    """
    Encode the `Functions` section the way `ImageFunctions::encode` does.

    Args:
        side_tables (list): The side table offset of each unit.
        numbers (list): The FunctionID of each unit.

    Returns:
        bytes: The section.
    """
    groups = []
    listed_numbers = []
    steps = []
    listed_places = []
    listed_of_place = {}
    first_place_after = 0
    for index, number in enumerate(numbers):
        entry = index % 32
        if not entry:
            groups.extend([0, len(listed_numbers), first_place_after])
        if entry and number == numbers[index - 1] + 1:
            groups[len(groups) - 3] |= 1 << entry
        else:
            listed_numbers.append(number)
        place = side_tables[index]
        first_place_after = max(first_place_after, place + 1)
        group_place = groups[-1]
        if group_place <= place and place - group_place < LISTED_PLACE_FLAG:
            steps.append(place - group_place)
        else:
            if place not in listed_of_place:
                listed_of_place[place] = len(listed_places)
                listed_places.append(place)
            steps.append(LISTED_PLACE_FLAG | listed_of_place[place])
    count = len(numbers)
    whole = len(listed_places) > LISTED_PLACE_FLAG
    first_word = WHOLE_PLACES if whole else len(listed_places)
    head = struct.pack('<3I', first_word, len(listed_numbers), count)
    if whole:
        places = pack_words(side_tables)
    else:
        places = struct.pack('<{}H'.format(count), *steps)
        places += b'\0' * (-len(places) % 4)
    numbers_bytes = pack_number24(listed_numbers)
    numbers_bytes += b'\0' * (-len(numbers_bytes) % 4)
    body = places + pack_words(groups) + pack_words(listed_places if not whole else []) + numbers_bytes
    return head + body


def encode_closure_word(offset, closure_number, parameters, takes_new_target=False, not_callable=False,
                        returns_capture=False, borrowed=0, ends_tail_calls=False):
    """
    Encode one closure word the way `ClosureWord::encode` does on x86-64.

    Args:
        offset (int): Code offset in units of the entry.
        closure_number (int): Closure number, the FunctionID less the first closure FunctionID.
        parameters (int): Number of parameters, at most 15.
        takes_new_target (bool): Whether the closure takes `new.target`.
        not_callable (bool): Whether the closure refuses a call without `new`.
        returns_capture (bool): Whether the closure returns a capture, which needs no parameters.
        borrowed (int): Borrowed argument count, at most 3.
        ends_tail_calls (bool): Whether the closure ends its tail calls.

    Returns:
        int: The closure word.
    """
    upper = (
        closure_number
        | borrowed << 22
        | int(returns_capture) << 23
        | int(ends_tail_calls) << 24
        | int(takes_new_target) << 25
        | (15 - parameters) << 26
        | 1 << 30
        | int(not_callable) << 31
    )
    return offset | upper << 32


class SyntheticTables(object):
    """
    Stands in for `ProgramTables` with tables given as bytes.
    """

    def __init__(self, fixed, tables):
        """
        Hold the fixed part and the tables.

        Args:
            fixed (FixedPart): The closure range of the fixed part.
            tables (dict): Table name to (element size, bytes).
        """
        self.fixed = fixed
        self.tables = tables

    def count(self, name):
        """
        Count the elements of a table.

        Args:
            name (str): Table name.

        Returns:
            int: Element count.
        """
        size, data = self.tables.get(name, (1, b''))
        return len(data) // size

    def raw(self, name, element_size):
        """
        Copy the bytes of a table.

        Args:
            name (str): Table name.
            element_size (int): Size of one element in bytes.

        Returns:
            bytes: The table's bytes.
        """
        return self.tables.get(name, (element_size, b''))[1]

    def words(self, name):
        """
        Read a table of `u32` words.

        Args:
            name (str): Table name.

        Returns:
            tuple: The words.
        """
        data = self.raw(name, 4)
        return struct.unpack('<{}I'.format(len(data) // 4), data)

    def records(self, name, record_format):
        """
        Read a table of fixed-size records.

        Args:
            name (str): Table name.
            record_format (str): `struct` format of one record.

        Returns:
            list: One tuple per record.
        """
        size = struct.calcsize(record_format)
        return list(struct.iter_unpack(record_format, self.raw(name, size)))


class SyntheticImage(object):
    """
    Stands in for `Image` with sections given as bytes.
    """

    def __init__(self, sections, function_count, functions_end):
        """
        Hold the sections and the code range.

        Args:
            sections (dict): Section name to bytes.
            function_count (int): Number of units.
            functions_end (int): Code offset where the functions end.
        """
        self.sections = sections
        self.function_count = function_count
        self.header = types.SimpleNamespace(code=types.SimpleNamespace(functions_end=functions_end))

    def section(self, name):
        """
        Copy one section.

        Args:
            name (str): Section name.

        Returns:
            bytes: The section's bytes, empty when absent.
        """
        return self.sections.get(name, b'')

    def section_range(self, name):
        """
        Give the size of one section.

        Args:
            name (str): Section name.

        Returns:
            SectionRange: Offset zero and the section's size.
        """
        return SectionRange(0, len(self.sections.get(name, b'')))


class StubText(object):
    """
    Stands in for `ImageText` with the strings given as a dictionary.
    """

    def __init__(self, strings):
        """
        Hold the strings.

        Args:
            strings (dict): String number to text.
        """
        self.strings = strings

    def string(self, number):
        """
        Read the text of a string number.

        Args:
            number (int): String number.

        Returns:
            str|None: The text, None for an unknown number.
        """
        return self.strings.get(number)


def pack_words_u64(values):
    """
    Pack `u64` words little-endian.

    Args:
        values (list): The words.

    Returns:
        bytes: The packed words.
    """
    return struct.pack('<{}Q'.format(len(values)), *values)


def fixture_tables(unit=1, overrides=None):
    """
    Build the tables of a small image with three source functions and three closures.

    The image has FunctionIDs 0 to 6: sources 0 to 2, closures 3 to 5, and the
    further unit 6, which has an unshared record. Closure 3 is made from source
    0, closure 4 from source 1 and closure 5 from source 2.

    Args:
        unit (int): Bytes per code offset unit, 1 for x86-64 and 4 for ARM64.
        overrides (dict|None): Table name to replacement (element size, bytes).

    Returns:
        dict: Table name to (element size, bytes).
    """
    kind_plain = 0
    kind_arrow = pack_bits(FUNCTION_KIND_FIELDS, {'callable': 1})
    kind_constructor = pack_bits(FUNCTION_KIND_FIELDS, {'is_constructor': 1})
    trace_source = pack_bits(FUNCTION_TRACE_FIELDS, {'code_type': 2, 'is_strict': 1})
    trace_builtin = pack_bits(FUNCTION_TRACE_FIELDS, {'implements_builtin': 1, 'code_type': 3, 'is_strict': 1})
    unshared_kind = pack_bits(FUNCTION_KIND_FIELDS, {'takes_new_target': 1, 'is_constructor': 1})
    unshared_trace = pack_bits(FUNCTION_TRACE_FIELDS, {'visibility': 2, 'is_named_by_owner': 1})
    closure_words = [
        encode_closure_word(BASE_CLOSURE_OFFSETS[0], 0, 2),
        encode_closure_word(BASE_CLOSURE_OFFSETS[1], 1, 0, returns_capture=True),
        encode_closure_word(BASE_CLOSURE_OFFSETS[2], 2, 1, not_callable=True),
    ]
    tables = {
        'functionRecordNumbers': (1, bytes([0, 1, 0, 0, 0, 0, 0xFF])),
        'functionRecords': (4, struct.pack('<HH', kind_plain, trace_source) + struct.pack('<HH', kind_plain, trace_builtin)),
        'unsharedFunctionRecords': (8, struct.pack('<IHH', 6, unshared_kind, unshared_trace)),
        'sourceFunctions': (4, pack_words(encode_ascending([0, 1, 2, 1]))),
        'functionNameGroups': (4, pack_words([0b101, 0])),
        'functionNames': (3, pack_number24([7, 9])),
        'closureFactNumbers': (2, struct.pack('<3H', 0, 1, 2)),
        'closureFacts': (
            4,
            struct.pack('<HBB', kind_plain, 2, 0x21)
            + struct.pack('<HBB', kind_arrow, 255, 255)
            + struct.pack('<HBB', kind_constructor, 1, 0),
        ),
        'functionsWithLargeCounts': (7, struct.pack('<3sBBH', (4).to_bytes(3, 'little'), 3, 20, 300)),
        'constructEntrypoints': (
            8,
            struct.pack('<II', 0, 2 | CONSTRUCT_ALLOCATES_THIS) + struct.pack('<II', 2, CONSTRUCT_ONLY_RETURNS),
        ),
        'constructors': (8, struct.pack('<II', 5, 3)),
        'implementedBuiltins': (8, struct.pack('<II', 1, 9)),
        'asyncFunctionsWithoutAwait': (4, pack_words([1])),
        'closurePropertyNames': (8, struct.pack('<II', 4, 12)),
        'functionVariables': (8, struct.pack('<II', 16, 3) + struct.pack('<II', 40, 5)),
        'ClosureWords': (8, pack_words_u64(closure_words)),
        'FunctionStarts': (1, encode_starts([value * unit for value in BASE_STARTS])),
        'Functions': (1, encode_functions(UNIT_SIDE_TABLES, UNIT_FUNCTION_IDS)),
        'SideTables': (1, bytes(SIDE_TABLE_SIZE)),
    }
    tables.update(overrides or {})
    return tables


def build_fixture(unit=1, overrides=None, with_text=True):
    """
    Build a function table over the synthetic fixture.

    Args:
        unit (int): Bytes per code offset unit of the closure words.
        overrides (dict|None): Table name to replacement (element size, bytes).
        with_text (bool): Whether to give the table a string reader.

    Returns:
        FunctionTable: The table.
    """
    raw = fixture_tables(unit, overrides)
    sections = {
        name: raw[name][1] for name in ('FunctionStarts', 'Functions', 'ClosureWords', 'SideTables') if name in raw
    }
    image = SyntheticImage(sections, len(UNIT_FUNCTION_IDS), BASE_FUNCTIONS_END * unit)
    fixed = FixedPart(3, 6, 3)
    tables = SyntheticTables(fixed, {k: v for k, v in raw.items() if k not in sections})
    text = StubText(TEXTS) if with_text else None
    return FunctionTable(image, tables, text)


class FunctionStartsTests(unittest.TestCase):
    """
    The `FunctionStarts` section decodes to the starts it was encoded from.
    """

    def test_steps_and_wide_groups_round_trip(self):
        """
        Groups with small steps and groups with wide bases both decode to their starts.
        """
        starts = [3 * index for index in range(32)] + [70000 + 3 * index for index in range(14)]
        ends = starts[-1] + 16
        data = encode_starts(starts)
        self.assertEqual(decode_starts(data, len(starts), ends), starts)

    def test_starts_out_of_order_are_refused(self):
        """
        A start that does not ascend makes the whole table unreadable.
        """
        data = encode_starts([0, 10, 5, 20])
        with self.assertRaises(ImageError):
            decode_starts(data, 4, 100)

    def test_start_past_the_functions_end_is_refused(self):
        """
        The last unit must start before the functions end.
        """
        data = encode_starts([0, 10])
        with self.assertRaises(ImageError):
            decode_starts(data, 2, 10)


class FunctionUnitsTests(unittest.TestCase):
    """
    The `Functions` section gives each unit its FunctionID and side table.
    """

    def test_listed_and_continuing_numbers_round_trip(self):
        """
        Consecutive FunctionIDs continue a listed run, and gaps start a new one.
        """
        numbers = [5, 6, 7, 20, 21, 40, 41, 42, 43]
        sides = [0, 2, 2, 8, 9, 9, 30, 31, 33]
        function_ids, side_tables = decode_units(encode_functions(sides, numbers), len(numbers))
        self.assertEqual(function_ids, numbers)
        self.assertEqual(side_tables, sides)

    def test_whole_places_mode_round_trips(self):
        """
        Past 32768 listed places every side table is a full word.
        """
        count = 33000
        numbers = list(range(count))
        sides = [index * 40000 for index in range(count)]
        function_ids, side_tables = decode_units(encode_functions(sides, numbers), count)
        self.assertEqual(function_ids, numbers)
        self.assertEqual(side_tables, sides)

    def test_size_that_disagrees_with_counts_is_refused(self):
        """
        A section with a word more or less than its counts give is refused.
        """
        data = encode_functions([0, 1], [0, 1]) + b'\0' * 4
        with self.assertRaises(ImageError):
            decode_units(data, 2)


class ClosureWordTests(unittest.TestCase):
    """
    A closure word decodes to the fields it was encoded from.
    """

    def test_fields_round_trip(self):
        """
        The entry, parameters, flags and closure number come back unchanged.
        """
        word = encode_closure_word(0x1234, 77, 3, takes_new_target=True, ends_tail_calls=True, borrowed=2)
        entry = decode_closure_word(word, 1)
        self.assertEqual(entry.code_offset, 0x1234)
        self.assertEqual(entry.closure_number, 77)
        self.assertEqual(entry.number_of_parameters, 3)
        self.assertTrue(entry.takes_new_target)
        self.assertTrue(entry.ends_its_tail_calls)
        self.assertEqual(entry.borrowed_arguments, 2)
        self.assertFalse(entry.returns_capture)
        self.assertFalse(entry.is_not_callable)

    def test_returns_capture_reports_no_borrowed_arguments(self):
        """
        A returned capture needs no parameters and borrows nothing, so bit 55 is not read as borrowing.
        """
        entry = decode_closure_word(encode_closure_word(0x40, 3, 0, returns_capture=True), 1)
        self.assertTrue(entry.returns_capture)
        self.assertEqual(entry.borrowed_arguments, 0)
        self.assertEqual(entry.number_of_parameters, 0)

    def test_offset_unit_scales_the_code_offset(self):
        """
        Four bytes per unit turn the stored offset into bytes.
        """
        entry = decode_closure_word(encode_closure_word(0x40, 0, 1), 4)
        self.assertEqual(entry.code_offset, 0x100)

    def test_word_without_the_closure_bit_is_refused(self):
        """
        Bit 62 is always set, so a word without it is not a closure word.
        """
        with self.assertRaises(ImageError):
            decode_closure_word(encode_closure_word(0x40, 0, 1) & ~(1 << 62), 1)


class RecordBitTests(unittest.TestCase):
    """
    The packed kind and trace words decode to named fields.
    """

    def test_kind_fields_decode(self):
        """
        Accessor, callable and flag bits land on the named fields.
        """
        raw = pack_bits(FUNCTION_KIND_FIELDS, {'is_async': 1, 'is_generator': 1, 'accessor': 2, 'callable': 2})
        kind = decode_kind(raw)
        self.assertTrue(kind.is_async)
        self.assertTrue(kind.is_generator)
        self.assertFalse(kind.is_constructor)
        self.assertEqual(kind.accessor_name, 'setter')
        self.assertEqual(kind.callable_name, 'method')
        self.assertEqual(kind.raw, raw)

    def test_trace_fields_decode(self):
        """
        Visibility, built-in kind, code type and flag bits land on the named fields.
        """
        raw = pack_bits(FUNCTION_TRACE_FIELDS, {'visibility': 2, 'builtin_kind': 1, 'code_type': 3, 'is_strict': 1})
        trace = decode_trace(raw)
        self.assertEqual(trace.visibility_name, 'hidden')
        self.assertEqual(trace.builtin_kind_name, 'js_builtin')
        self.assertEqual(trace.code_type_name, 'module')
        self.assertTrue(trace.is_strict)
        self.assertFalse(trace.implements_builtin)

    def test_builtin_kind_is_none_inside_a_helper(self):
        """
        A function inside a compiler helper reports no built-in kind.
        """
        raw = pack_bits(FUNCTION_TRACE_FIELDS, {'builtin_kind': 2})
        trace = decode_trace(raw)
        self.assertTrue(trace.is_inside_helper_of_compiler)
        self.assertEqual(trace.builtin_kind_name, 'none')


class FunctionTableTests(unittest.TestCase):
    """
    The function table over the synthetic fixture answers every query consistently.
    """

    def setUp(self):
        """
        Build the table over the fixture at one byte per unit.
        """
        self.table = build_fixture()

    def test_units_are_read_in_address_order(self):
        """
        Each unit spans to the next start, and the last unit ends at the functions end.
        """
        units = self.table.units
        self.assertEqual([unit.start for unit in units], [value for value in BASE_STARTS])
        self.assertEqual([unit.end for unit in units], list(BASE_STARTS[1:]) + [BASE_FUNCTIONS_END])
        self.assertEqual([unit.function_id for unit in units], list(UNIT_FUNCTION_IDS))
        self.assertEqual([unit.side_table for unit in units], list(UNIT_SIDE_TABLES))

    def test_unit_at_finds_the_containing_unit(self):
        """
        A code offset inside a unit finds that unit, and offsets outside find none.
        """
        self.assertEqual(self.table.unit_at(0x50).index, 2)
        self.assertEqual(self.table.unit_at(0xFF).index, 5)
        self.assertIsNone(self.table.unit_at(BASE_FUNCTIONS_END))
        self.assertIsNone(self.table.unit_at(-1))

    def test_source_functions_follow_the_ascending_table(self):
        """
        Source functions below the closure range are their own, the rest come from the table.
        """
        sources = [self.table.source_function_of(function_id) for function_id in range(7)]
        self.assertEqual(sources, [0, 1, 2, 0, 1, 2, 1])

    def test_units_of_a_source_function(self):
        """
        Every unit whose FunctionID is made from the source function is listed in address order.
        """
        self.assertEqual([unit.index for unit in self.table.units_of_source_function(1)], [1, 3, 5])
        self.assertEqual(self.table.units_of_source_function(9), [])

    def test_source_function_has_its_name(self):
        """
        A named source function shows its name, and a closure made from it shows the same name.
        """
        info = self.table.function(0)
        self.assertEqual(info.name_number, 7)
        self.assertEqual(info.name, 'alpha')
        self.assertFalse(info.is_closure)
        self.assertIsNone(info.closure_word)
        self.assertEqual(self.table.function(3).name, 'alpha')

    def test_unnamed_source_function_has_no_name(self):
        """
        A function with no bit in the name groups has no name.
        """
        info = self.table.function(1)
        self.assertIsNone(info.name_number)
        self.assertIsNone(info.name)
        self.assertIsNone(self.table.function(4).name)

    def test_name_is_none_without_a_string_reader(self):
        """
        The string number is still known, and the text waits for a reader.
        """
        table = build_fixture(with_text=False)
        info = table.function(0)
        self.assertEqual(info.name_number, 7)
        self.assertIsNone(info.name)

    def test_closure_facts_and_word(self):
        """
        A closure takes its kind, length and counts from its facts, and its entry from its word.
        """
        info = self.table.function(4)
        self.assertTrue(info.is_closure)
        self.assertEqual(info.closure_number, 1)
        self.assertEqual(info.kind.callable_name, 'arrow')
        self.assertEqual(info.length, 300)
        self.assertEqual(info.references, 3)
        self.assertEqual(info.captures, 20)
        self.assertTrue(info.closure_word.returns_capture)
        self.assertEqual(info.closure_word.code_offset, BASE_CLOSURE_OFFSETS[1])

    def test_closure_counts_from_packed_facts(self):
        """
        Counts that fit a nibble each come from the packed byte of the facts.
        """
        info = self.table.function(3)
        self.assertEqual(info.length, 2)
        self.assertEqual(info.references, 1)
        self.assertEqual(info.captures, 2)
        self.assertEqual(info.closure_word.number_of_parameters, 2)

    def test_construct_entry_names_the_closure_it_enters(self):
        """
        A closure whose row allocates `this` enters the closure with the named number.
        """
        info = self.table.function(3)
        self.assertEqual(info.construct_entry, ConstructEntry(5, True, False))

    def test_construct_entry_that_only_returns(self):
        """
        A row holding the only-returns marker has no function to enter.
        """
        info = self.table.function(5)
        self.assertEqual(info.construct_entry, ConstructEntry(None, False, True))
        self.assertTrue(info.closure_word.is_not_callable)
        self.assertEqual(info.layout_index, 3)

    def test_unshared_record_is_found(self):
        """
        A FunctionID whose record number is 255 reads its record from the unshared rows.
        """
        info = self.table.function(6)
        self.assertTrue(info.kind.is_constructor)
        self.assertTrue(info.kind.takes_new_target)
        self.assertEqual(info.trace.visibility_name, 'hidden')
        self.assertFalse(info.is_closure)

    def test_record_bits_come_from_the_shared_records(self):
        """
        A source function reads its kind and trace from its shared record.
        """
        info = self.table.function(1)
        self.assertEqual(info.trace.code_type_name, 'module')
        self.assertTrue(info.trace.implements_builtin)
        self.assertEqual(info.implemented_builtin, 9)
        self.assertTrue(info.async_without_await)

    def test_closure_facts_are_refused_for_sources(self):
        """
        Facts are only read for closures, so a source function is refused.
        """
        with self.assertRaises(IndexError):
            self.table.closure_facts_of(0)

    def test_closure_names_and_variables(self):
        """
        Property names and statics variables are listed under their functions.
        """
        self.assertEqual(self.table.function(4).closure_property_names, (12,))
        self.assertEqual(self.table.function(5).function_variables, (40,))
        self.assertEqual(self.table.function(3).function_variables, (16,))

    def test_closure_entry_by_number(self):
        """
        A closure number decodes its word, and a number past the range is refused.
        """
        self.assertEqual(self.table.closure_entry(2).number_of_parameters, 1)
        with self.assertRaises(IndexError):
            self.table.closure_entry(3)

    def test_function_id_past_the_records_is_refused(self):
        """
        A FunctionID past the records has no function to describe.
        """
        with self.assertRaises(IndexError):
            self.table.function(7)

    def test_offset_unit_is_detected_from_the_starts(self):
        """
        Closure words that name starts only once scaled by four are read in words.
        """
        table = build_fixture(unit=4)
        self.assertEqual(table._offset_unit, 4)
        self.assertEqual(table.closure_entry(0).code_offset, BASE_CLOSURE_OFFSETS[0] * 4)
        self.assertEqual(table.unit_at(BASE_CLOSURE_OFFSETS[0] * 4).function_id, 3)

    def test_closure_word_with_wrong_number_is_refused(self):
        """
        A closure word whose check field names another closure is refused.
        """
        words = pack_words_u64([
            encode_closure_word(BASE_CLOSURE_OFFSETS[0], 1, 2),
            encode_closure_word(BASE_CLOSURE_OFFSETS[1], 1, 0),
            encode_closure_word(BASE_CLOSURE_OFFSETS[2], 2, 1),
        ])
        table = build_fixture(overrides={'ClosureWords': (8, words)})
        with self.assertRaises(ImageError):
            table.closure_entry(0)

    def test_closure_words_of_the_wrong_size_are_refused(self):
        """
        The closure words must hold one word for each closure from the omitted count on.
        """
        with self.assertRaises(ImageError):
            build_fixture(overrides={'ClosureWords': (8, pack_words_u64([1, 2]))})

    def test_unsorted_constructors_are_refused(self):
        """
        The constructor rows must ascend by FunctionID.
        """
        bad = struct.pack('<II', 5, 3) + struct.pack('<II', 4, 1)
        with self.assertRaises(ImageError):
            build_fixture(overrides={'constructors': (8, bad)})

    def test_starts_out_of_order_are_refused_by_the_table(self):
        """
        A table whose starts do not ascend is refused as a whole.
        """
        starts = [0x00, 0x40, 0x20, 0x80, 0xC0, 0xE0]
        with self.assertRaises(ImageError):
            build_fixture(overrides={'FunctionStarts': (1, encode_starts(starts))})


class RealBinaryTests(unittest.TestCase):
    """
    The function tables of the installed Claude Code binary are consistent.
    """

    def setUp(self):
        """
        Skip the test when the binary is not installed.
        """
        if not CLAUDE_PATH.exists():
            self.skipTest('the Claude Code binary is not installed at {}'.format(CLAUDE_PATH))

    def test_function_tables_of_the_installed_binary(self):
        """
        The units ascend, FunctionIDs and side tables are in range, and closure words are consistent.
        """
        started = time.monotonic()
        with open(CLAUDE_PATH, 'rb') as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                section, _, _ = unbuned.find_bun_section_any(data)
                location = bunaot.find_image(data, section.file_offset, section.file_offset + section.size)
                image = bunaot.Image(data, location.offset)
                tables = ProgramTables(image)
                table = FunctionTable(image, tables, ImageText(image))
                self.check_structure(image, table)
            finally:
                data.close()
        self.assertLess(time.monotonic() - started, 20)

    def check_structure(self, image, table):
        """
        Check the structural invariants of a function table built from the binary.

        Args:
            image (Image): The image the table was built from.
            table (FunctionTable): The table to check.
        """
        self.assertEqual(len(table.units), image.function_count)
        self.assertTrue(all(table.units[index].start < table.units[index + 1].start for index in range(len(table.units) - 1)))
        self.assertEqual(table.units[-1].end, image.header.code.functions_end)
        self.assertLess(max(unit.function_id for unit in table.units), table.number_of_functions)
        self.assertLess(max(unit.side_table for unit in table.units), image.section_range('SideTables').size)
        first = table.closure_first
        self.assertTrue(all(table.source_function_of(function_id) < first for function_id in range(first, table.number_of_functions)))
        first_unit = table.units[0].start
        for number in range(table.closure_end - first):
            entry = table.closure_entry(number)
            self.assertTrue(entry.code_offset < first_unit or table.unit_at(entry.code_offset) is not None)
        self.assertTrue(any(table.function(function_id).name is not None for function_id in range(first, table.closure_end)))
