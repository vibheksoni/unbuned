"""
The function model of an image: units, FunctionIDs, records, closures and names.

A unit is one body in the code, numbered in address order. A FunctionID names
a source function (below the closure range), a closure function (inside it)
or a further unit (above it). A closure number counts the closure range from
its start. The tables follow `image/AOTFunctionTable.cpp`,
`image/AOTFunctionProgramTables.cpp` and `object/AOTFunctionTables.cpp` of
oven-sh/WebKit at the commit that writes image format version 6.
"""

import bisect
import collections
import struct

from .errors import ImageError
from .functions_index import Unit, decode_starts, decode_units
from .functions_layout import (
    CLOSURE_COUNTS_LISTED,
    CLOSURE_FACTS_FORMAT,
    CLOSURE_OFFSET_UNITS,
    CLOSURE_WORD_SIZE,
    CONSTRUCT_ALLOCATES_THIS,
    CONSTRUCT_ONLY_RETURNS,
    FUNCTION_RECORD_FORMAT,
    FUNCTIONS_IN_GROUP,
    LARGE_COUNTS_FORMAT,
    LENGTH_LISTED,
    NUMBER24_SIZE,
    OFFSET_MASK,
    PAIR_FORMAT,
    UNSHARED_FUNCTION_RECORD,
    UNSHARED_RECORD_FORMAT,
)
from .functions_records import decode_capture_counts, decode_closure_word, decode_kind, decode_trace
from .number_tables import AscendingNumberTable, popcount

ConstructEntry = collections.namedtuple('ConstructEntry', ['function_id', 'allocates_this', 'only_returns'])
ClosureFacts = collections.namedtuple('ClosureFacts', ['kind', 'length', 'references', 'captures'])
LargeCounts = collections.namedtuple('LargeCounts', ['references', 'captures', 'length'])
FunctionInfo = collections.namedtuple(
    'FunctionInfo',
    [
        'function_id',
        'source_function',
        'kind',
        'trace',
        'name_number',
        'name',
        'is_closure',
        'closure_number',
        'length',
        'captures',
        'references',
        'closure_word',
        'construct_entry',
        'implemented_builtin',
        'layout_index',
        'async_without_await',
        'closure_property_names',
        'function_variables',
        'units',
    ],
)


def read_sorted_rows(program_tables, name, record_format):
    """
    Read a table of records that must ascend.

    Args:
        program_tables (ProgramTables): The program tables of the image.
        name (str): Table name as the engine spells it.
        record_format (str): `struct` format of one record, little-endian.

    Returns:
        list: One tuple per record, in table order.

    Raises:
        ImageError: When the records do not ascend.
    """
    rows = program_tables.records(name, record_format)
    if any(later < earlier for earlier, later in zip(rows, rows[1:])):
        raise ImageError('program table {} is not sorted'.format(name))
    return rows


def group_rows(rows, key_index, value_index):
    """
    Collect the values of rows under their keys, keeping the row order.

    Args:
        rows (list): Tuples, one per row.
        key_index (int): Position of the key within a row.
        value_index (int): Position of the value within a row.

    Returns:
        dict: Key to a tuple of the values in row order.
    """
    grouped = {}
    for row in rows:
        grouped.setdefault(row[key_index], []).append(row[value_index])
    return {key: tuple(values) for key, values in grouped.items()}


class FunctionTable(object):
    """
    The units, FunctionIDs, records and closures of one image.
    """

    def __init__(self, image, program_tables, image_text=None):
        """
        Read the function tables of an image.

        Args:
            image (Image): The image whose functions to read.
            program_tables (ProgramTables): The program tables of that image.
            image_text (ImageText|None): Reader of the image's strings, which gives names their text.

        Raises:
            ImageError: When a table does not fit its counts or is out of order.
        """
        fixed = program_tables.fixed
        self.image = image
        self.tables = program_tables
        self.text = image_text
        self.closure_first = fixed.closure_functions_first
        self.closure_end = fixed.closure_functions_end
        self.omitted_word_count = fixed.closure_functions_omitted_word_count
        self.number_of_functions = program_tables.count('functionRecordNumbers')
        self.functions_end = image.header.code.functions_end
        self._check_closure_range()
        self.units = self._read_units()
        self._starts = [unit.start for unit in self.units]
        self._units_of_function = group_rows(
            [(unit.function_id, unit) for unit in self.units], 0, 1
        )
        self._units_by_source = None
        self._function_cache = {}
        self._read_records()
        self._read_sources()
        self._read_names()
        self._read_closures()
        self._read_constructs()
        self._offset_unit = self._detect_offset_unit()

    def _check_closure_range(self):
        """
        Check that the closure range lies within the function IDs.

        Raises:
            ImageError: When the range or its omitted word count does not fit the functions.
        """
        if not 0 <= self.omitted_word_count <= self.closure_first <= self.closure_end <= self.number_of_functions:
            raise ImageError(
                'the closure functions {}..{} with {} omitted words do not fit {} functions'.format(
                    self.closure_first, self.closure_end, self.omitted_word_count, self.number_of_functions
                )
            )

    def _read_units(self):
        """
        Read the units from the `FunctionStarts` and `Functions` sections.

        Returns:
            list: One Unit per compiled function, in address order.

        Raises:
            ImageError: When a FunctionID or side table lies outside its range.
        """
        count = self.image.function_count
        starts = decode_starts(self.image.section('FunctionStarts'), count, self.functions_end)
        function_ids, side_tables = decode_units(self.image.section('Functions'), count)
        if count:
            if max(function_ids) >= self.number_of_functions:
                raise ImageError('a unit has FunctionID {}, past the {} functions'.format(
                    max(function_ids), self.number_of_functions
                ))
            if max(side_tables) >= self.image.section_range('SideTables').size:
                raise ImageError('a unit has a side table past the SideTables section')
        ends = starts[1:] + [self.functions_end]
        return [
            Unit(index, start, end, function_id, side_table)
            for index, (start, end, function_id, side_table)
            in enumerate(zip(starts, ends, function_ids, side_tables))
        ]

    def _read_records(self):
        """
        Read the record numbers and the shared and unshared function records.

        Raises:
            ImageError: When the unshared records do not ascend by FunctionID.
        """
        self._record_numbers = self.tables.raw('functionRecordNumbers', 1)
        self._records = self.tables.records('functionRecords', FUNCTION_RECORD_FORMAT)
        self._unshared = read_sorted_rows(self.tables, 'unsharedFunctionRecords', UNSHARED_RECORD_FORMAT)
        self._unshared_ids = [row[0] for row in self._unshared]

    def _read_sources(self):
        """
        Read the source function of every FunctionID from the closure range on.
        """
        self._source_words = self.tables.words('sourceFunctions')
        self._sources = AscendingNumberTable(self._source_words)

    def _read_names(self):
        """
        Read the name groups and the `u24` string numbers of the names.
        """
        self._name_groups = self.tables.words('functionNameGroups')
        raw = self.tables.raw('functionNames', NUMBER24_SIZE)
        self._names = [
            int.from_bytes(raw[position:position + NUMBER24_SIZE], 'little')
            for position in range(0, len(raw), NUMBER24_SIZE)
        ]

    def _read_closures(self):
        """
        Read the closure words, the closure facts and the overflow counts of closures.

        Raises:
            ImageError: When a closure table does not hold one row per closure.
        """
        closures = self.closure_end - self.closure_first
        self._closure_bytes = self.image.section('ClosureWords')
        if len(self._closure_bytes) != CLOSURE_WORD_SIZE * (self.closure_end - self.omitted_word_count):
            raise ImageError('the closure words hold {} bytes, the closure range needs {}'.format(
                len(self._closure_bytes), CLOSURE_WORD_SIZE * (self.closure_end - self.omitted_word_count)
            ))
        if self.tables.count('closureFactNumbers') != closures:
            raise ImageError('closureFactNumbers does not hold one row per closure')
        self._closure_fact_numbers = struct.unpack_from(
            '<{}H'.format(closures), self.tables.raw('closureFactNumbers', 2), 0
        )
        self._closure_facts = self.tables.records('closureFacts', CLOSURE_FACTS_FORMAT)
        large_rows = [
            (int.from_bytes(row[0], 'little'), LargeCounts(row[1], row[2], row[3]))
            for row in struct.iter_unpack(LARGE_COUNTS_FORMAT, self.tables.raw('functionsWithLargeCounts', 7))
        ]
        if any(later[0] <= earlier[0] for earlier, later in zip(large_rows, large_rows[1:])):
            raise ImageError('program table functionsWithLargeCounts is not sorted')
        self._large_counts = dict(large_rows)

    def _read_constructs(self):
        """
        Read the constructor, construct entry, built-in, async and variable tables.

        Raises:
            ImageError: When a table that holds sorted rows is out of order.
        """
        self._constructors = read_sorted_rows(self.tables, 'constructors', PAIR_FORMAT)
        self._constructor_ids = [row[0] for row in self._constructors]
        self._construct_entries = read_sorted_rows(self.tables, 'constructEntrypoints', PAIR_FORMAT)
        self._construct_keys = [row[0] for row in self._construct_entries]
        self._implemented = dict(read_sorted_rows(self.tables, 'implementedBuiltins', PAIR_FORMAT))
        async_words = self.tables.words('asyncFunctionsWithoutAwait')
        if any(later < earlier for earlier, later in zip(async_words, async_words[1:])):
            raise ImageError('program table asyncFunctionsWithoutAwait is not sorted')
        self._async_without_await = frozenset(async_words)
        self._closure_names = group_rows(
            read_sorted_rows(self.tables, 'closurePropertyNames', PAIR_FORMAT), 0, 1
        )
        self._variables = group_rows(
            read_sorted_rows(self.tables, 'functionVariables', PAIR_FORMAT), 1, 0
        )

    def _detect_offset_unit(self):
        """
        Tell how many bytes one unit of a closure word's code offset counts.

        The offset counts bytes on x86-64 and words on ARM64. Both readings are
        tried against the unit starts, and the one that lands on more starts wins.

        Returns:
            int: 1 or 4.
        """
        starts = set(self._starts)
        closures = self.closure_end - self.closure_first
        raws = [self._closure_raw(number) for number in range(min(closures, 4096))]
        plain = sum(1 for raw in raws if raw in starts)
        scaled = sum(1 for raw in raws if raw * CLOSURE_OFFSET_UNITS[1] in starts)
        return CLOSURE_OFFSET_UNITS[1] if scaled > plain else CLOSURE_OFFSET_UNITS[0]

    def _closure_raw(self, number):
        """
        Read the code offset field of a closure word, before its unit is applied.

        Args:
            number (int): Closure number.

        Returns:
            int: The low 32 bits of the word.
        """
        position = CLOSURE_WORD_SIZE * (self.closure_first - self.omitted_word_count + number)
        return struct.unpack_from('<Q', self._closure_bytes, position)[0] & OFFSET_MASK

    def _check_function_id(self, function_id):
        """
        Check that a FunctionID lies in the table.

        Args:
            function_id (int): The FunctionID.

        Raises:
            IndexError: When the FunctionID is outside the function records.
        """
        if not 0 <= function_id < self.number_of_functions:
            raise IndexError('FunctionID {} is outside the {} functions'.format(function_id, self.number_of_functions))

    def _record_of(self, function_id):
        """
        Find the kind and trace of a function's record.

        Args:
            function_id (int): The FunctionID.

        Returns:
            tuple: (FunctionKind, FunctionTrace) of the function's record.

        Raises:
            ImageError: When the record number points past the records.
        """
        number = self._record_numbers[function_id]
        if number == UNSHARED_FUNCTION_RECORD:
            index = bisect.bisect_left(self._unshared_ids, function_id)
            if index == len(self._unshared_ids) or self._unshared_ids[index] != function_id:
                raise ImageError('FunctionID {} has no unshared record'.format(function_id))
            _function, kind, trace = self._unshared[index]
        elif number < len(self._records):
            kind, trace = self._records[number]
        else:
            raise ImageError('FunctionID {} names record {}, past the records'.format(function_id, number))
        return decode_kind(kind), decode_trace(trace)

    def _closure_facts_of(self, number):
        """
        Read the facts of a closure, taking its counts from the overflow table when they are listed.

        Args:
            number (int): Closure number.

        Returns:
            ClosureFacts: The kind, length, references and captures of the closure.

        Raises:
            ImageError: When a listed count has no overflow row.
        """
        kind, length, counts = self._closure_facts[self._closure_fact_numbers[number]]
        function_id = self.closure_first + number
        listed = length == LENGTH_LISTED or counts == CLOSURE_COUNTS_LISTED
        large = self._large_counts.get(function_id) if listed else None
        if listed and large is None:
            raise ImageError('closure FunctionID {} has listed counts that no row gives'.format(function_id))
        if length == LENGTH_LISTED:
            length = large.length
        if counts == CLOSURE_COUNTS_LISTED:
            references, captures = large.references, large.captures
        else:
            decoded = decode_capture_counts(counts)
            references, captures = decoded.references, decoded.captures
        return ClosureFacts(decode_kind(kind), length, references, captures)

    def _construct_entry_of(self, number):
        """
        Find the construct entry of a closure, if its table row names one.

        Args:
            number (int): Closure number of the generic call entry.

        Returns:
            ConstructEntry|None: The entry, or None when the closure has no construct row.

        Raises:
            ImageError: When the row names a function outside the closure range.
        """
        index = bisect.bisect_left(self._construct_keys, number)
        if index == len(self._construct_keys) or self._construct_keys[index] != number:
            return None
        value = self._construct_entries[index][1]
        if value == CONSTRUCT_ONLY_RETURNS:
            return ConstructEntry(None, False, True)
        function_id = self.closure_first + (value & (CONSTRUCT_ALLOCATES_THIS - 1))
        if not self.closure_first <= function_id < self.closure_end:
            raise ImageError('the construct entry of closure {} is outside the closures'.format(number))
        return ConstructEntry(function_id, bool(value & CONSTRUCT_ALLOCATES_THIS), False)

    def _name_number_of(self, source_function):
        """
        Find the string number of a source function's name.

        Args:
            source_function (int): The source FunctionID, whose name the function shows.

        Returns:
            int|None: The string number, or None when the source function has no name.
        """
        group = source_function // FUNCTIONS_IN_GROUP * 2
        bit = source_function % FUNCTIONS_IN_GROUP
        if group + 1 >= len(self._name_groups) or not self._name_groups[group] >> bit & 1:
            return None
        rank = popcount(self._name_groups[group] & ((1 << bit) - 1))
        return self._names[self._name_groups[group + 1] + rank]

    def _text_of(self, number):
        """
        Read the text of a string number, when an image text reader is at hand.

        Args:
            number (int|None): String number.

        Returns:
            str|None: The text, or None without a number or a text reader.
        """
        if number is None or self.text is None:
            return None
        return self.text.string(number)

    def unit_at(self, code_offset):
        """
        Find the unit that contains a code offset.

        Args:
            code_offset (int): Offset from the start of the code part.

        Returns:
            Unit|None: The unit whose range holds the offset, or None outside the functions.
        """
        index = bisect.bisect_right(self._starts, code_offset) - 1
        if index < 0 or code_offset >= self.functions_end:
            return None
        return self.units[index]

    def closure_entry(self, closure_number):
        """
        Decode the closure word of a closure number.

        Args:
            closure_number (int): Closure number, the FunctionID less the first closure FunctionID.

        Returns:
            ClosureEntry: The decoded closure word.

        Raises:
            IndexError: When the closure number is outside the closure range.
            ImageError: When the word's closure number check does not match.
        """
        if not 0 <= closure_number < self.closure_end - self.closure_first:
            raise IndexError('closure number {} is outside the closure range'.format(closure_number))
        position = CLOSURE_WORD_SIZE * (self.closure_first - self.omitted_word_count + closure_number)
        word = struct.unpack_from('<Q', self._closure_bytes, position)[0]
        entry = decode_closure_word(word, self._offset_unit)
        if entry.closure_number != closure_number:
            raise ImageError('closure word {} checks closure number {}'.format(closure_number, entry.closure_number))
        return entry

    def source_function_of(self, function_id):
        """
        Find the source function that a FunctionID is made from.

        Args:
            function_id (int): The FunctionID.

        Returns:
            int: The source FunctionID, the FunctionID itself below the closure range.

        Raises:
            IndexError: When the FunctionID is outside the function records.
        """
        self._check_function_id(function_id)
        if function_id < self.closure_first or not self._source_words:
            return function_id
        return self._sources.at(function_id - self.closure_first)

    def units_of_source_function(self, source_function):
        """
        List every unit whose FunctionID is made from a source function.

        Args:
            source_function (int): The source FunctionID.

        Returns:
            list: The units, in address order, empty when none is made from it.
        """
        if self._units_by_source is None:
            self._units_by_source = group_rows(
                [(self.source_function_of(unit.function_id), unit) for unit in self.units], 0, 1
            )
        return list(self._units_by_source.get(source_function, ()))

    def closure_facts_of(self, function_id):
        """
        Read the facts of a closure function.

        Args:
            function_id (int): The FunctionID of a closure function.

        Returns:
            ClosureFacts: The kind, length, references and captures of the closure.

        Raises:
            IndexError: When the FunctionID is not a closure function.
        """
        if not self.closure_first <= function_id < self.closure_end:
            raise IndexError('FunctionID {} is not a closure function'.format(function_id))
        return self._closure_facts_of(function_id - self.closure_first)

    def function(self, function_id):
        """
        Collect everything the tables say about one FunctionID.

        Args:
            function_id (int): The FunctionID.

        Returns:
            FunctionInfo: The function's source, kind, trace, name, closure facts and constructor rows.

        Raises:
            IndexError: When the FunctionID is outside the function records.
            ImageError: When a record, closure or construct row of the function is corrupt.
        """
        cached = self._function_cache.get(function_id)
        if cached is None:
            cached = self._function_cache[function_id] = self._collect_function(function_id)
        return cached

    def _collect_function(self, function_id):
        """
        Read everything the tables say about one FunctionID.

        Args:
            function_id (int): The FunctionID.

        Returns:
            FunctionInfo: The function's facts.
        """
        self._check_function_id(function_id)
        source = self.source_function_of(function_id)
        is_closure = self.closure_first <= function_id < self.closure_end
        number = function_id - self.closure_first if is_closure else None
        kind, trace = self._record_of(function_id)
        length = captures = references = closure_word = construct_entry = None
        if is_closure:
            facts = self._closure_facts_of(number)
            kind = facts.kind
            length, references, captures = facts.length, facts.references, facts.captures
            closure_word = self.closure_entry(number)
            construct_entry = self._construct_entry_of(number)
        name_number = self._name_number_of(source)
        index = bisect.bisect_left(self._constructor_ids, function_id)
        layout_index = None
        if index < len(self._constructor_ids) and self._constructor_ids[index] == function_id:
            layout_index = self._constructors[index][1]
        return FunctionInfo(
            function_id=function_id,
            source_function=source,
            kind=kind,
            trace=trace,
            name_number=name_number,
            name=self._text_of(name_number),
            is_closure=is_closure,
            closure_number=number,
            length=length,
            captures=captures,
            references=references,
            closure_word=closure_word,
            construct_entry=construct_entry,
            implemented_builtin=self._implemented.get(function_id),
            layout_index=layout_index,
            async_without_await=source in self._async_without_await,
            closure_property_names=self._closure_names.get(function_id, ()),
            function_variables=self._variables.get(function_id, ()),
            units=tuple(self._units_of_function.get(function_id, ())),
        )
