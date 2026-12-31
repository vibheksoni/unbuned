"""
Where an instance-relative offset lands in a compiled image, and what it is called.

The instance is the register r13 at run time. Its fixed members sit near zero
and its variable parts (statics, cards, string cells, global bindings, method
table, site caches and the tables around them) follow from the program tables.
The boundaries come from `InstanceLayout` in `runtime/AOTInstanceLayout.h` for
x86-64 with 16 KB pages, through the engine tables of `bunaot.engine`, and the
counts come from the `ProgramTables` fixed part. `InstanceMap.describe` names an
offset by the part it lies in, the index of the element inside that part, and
the name the image keeps for it when there is one.

The statics are the module variables and the closure captures of the program,
one word of eight bytes per slot. The build keeps no variable names, so a
statics word is named `v<n>` by its word number, unless the `namedVariables`
stream carries a name for its byte offset.
"""

import bisect

from ..errors import ImageError
from .patterns_types import InstanceSlot

LARGEST_PAGE_SIZE = 16 * 1024
BYTES_RESERVED_FOR_PROTOTYPE_CHAIN_FILTERS = 16 * 1024
BYTES_RESERVED_FOR_MISSES_OF_PLACES = 1 << 16
BYTES_RESERVED_FOR_SITE_ANSWERS = 8 << 16
BYTES_RESERVED_FOR_KEYED_VALUE_PLACES = 32 * 1024
BYTES_RESERVED_FOR_COPIES_WITHOUT_FRAME = 16 * 1024
SIZE_OF_STRING_CELL = 4
SIZE_OF_GLOBAL_BINDING = 24
SIZE_OF_SITE_ANSWER_INDEX = 2
SIZE_OF_STATICS_WORD = 8
BYTES_PER_CARD_SHIFT = 8
GLOBAL_BINDING_FIELDS = {0: 'constant', 8: 'structureID', 12: 'lexicalBindingEpoch', 16: 'location'}
NAMED_VARIABLE_UNIT = 4
REGION_STATICS = 'statics'
REGION_CARDS = 'cards'
REGION_POLL_PAGE = 'poll_page'
REGION_PROTOTYPE_CHAIN_FILTERS = 'prototype_chain_filters'
REGION_MISSES_OF_PLACES = 'misses_of_places'
REGION_SITE_ANSWERS = 'site_answers'
REGION_KEYED_VALUE_PLACES = 'keyed_value_places'
REGION_COPIES_WITHOUT_FRAME = 'copies_without_frame'
REGION_TABLES_ABOVE = 'tables_above_instance'
REGION_BUILTIN_CELLS = 'builtin_cells'
REGION_BUILTIN_VALUES = 'builtin_values'
REGION_STRING_CELLS = 'string_cell'
REGION_GLOBAL_BINDINGS = 'global_binding'
REGION_METHOD_TABLE = 'method_table'
REGION_SITE_CACHES = 'site_cache'
REGION_SITE_ANSWER_INDICES = 'site_answer_index'
KIND_MEMBER = 'member'
KIND_INSTANCE_PART = 'instance_part'
KIND_PREFIX_PART = 'prefix_part'


def round_up(value, multiple):
    """
    Round a number up to a multiple.

    Args:
        value (int): The number to round.
        multiple (int): Positive multiple to round to.

    Returns:
        int: The smallest multiple of `multiple` that is at least `value`.
    """
    return (value + multiple - 1) // multiple * multiple


class Region(object):
    """
    One variable part of the instance, with the size of the elements it holds.
    """

    def __init__(self, kind, start, size, element):
        """
        Describe one part of the instance.

        Args:
            kind (str): Name of the part, such as `statics` or `string_cell`.
            start (int): Offset of the first byte of the part from the instance pointer.
            size (int): Bytes the part occupies.
            element (int|None): Size of one element in bytes, or None when the elements have no fixed size.
        """
        self.kind = kind
        self.start = start
        self.size = size
        self.element = element

    def contains(self, displacement):
        """
        Test whether an offset lies in the part.

        Args:
            displacement (int): Offset from the instance pointer.

        Returns:
            bool: True when the offset is at or after the start and before the end.
        """
        return self.start <= displacement < self.start + self.size


class InstanceMap(object):
    """
    The parts of one image's instance, and the names of the offsets that fall in them.
    """

    def __init__(self, tables, sizes, names):
        """
        Lay out the parts of the instance for one image.

        Args:
            tables (EngineTables): The engine tables of the image's format version.
            sizes (InstanceSizes): The counts that size the instance, from the program tables.
            names (dict): Callables under `string`, `identifier`, `site` and `statics` that name an element index, each returning a name or None.
        """
        self.tables = tables
        self.sizes = sizes
        self.names = names
        self.members = sorted(
            ((offset, name) for name, offset in tables.instance_members.items()),
            key=lambda pair: pair[0],
        )
        self.member_offsets = [offset for offset, _ in self.members]
        self.member_zone_end = self.members[-1][0] + 8 if self.members else 0
        self.regions = self._layout()
        self.described = {}
        self.card_base = tables.cards_offset(sizes)
        self.statics_base = tables.statics_offset(sizes)

    def _layout(self):
        """
        Compute the start and size of every variable part.

        Returns:
            list: The regions, sorted by start.
        """
        t = self.tables
        s = self.sizes
        c = t.constant
        reserved = t.bytes_reserved_for_statics(s)
        statics = t.statics_offset(s)
        string_cells = c('offsetOfStringCells')
        global_bindings = t.global_bindings_offset(s)
        method_table = t.method_table_offset(s)
        site_caches = t.site_caches_offset(s)
        site_indices = t.indices_of_site_answers_offset(s)
        regions = [
            Region(REGION_POLL_PAGE, c('offsetOfLoopPollPage'), c('largestPageSize'), None),
            Region(REGION_STATICS, statics, reserved, SIZE_OF_STATICS_WORD),
            Region(REGION_CARDS, t.cards_offset(s), reserved >> c('cardShift'), 1),
            Region(REGION_PROTOTYPE_CHAIN_FILTERS, c('offsetOfPrototypeChainFilters'), BYTES_RESERVED_FOR_PROTOTYPE_CHAIN_FILTERS, None),
            Region(REGION_MISSES_OF_PLACES, c('offsetOfMissesOfPlaces'), BYTES_RESERVED_FOR_MISSES_OF_PLACES, None),
            Region(REGION_SITE_ANSWERS, c('offsetOfSiteAnswers'), BYTES_RESERVED_FOR_SITE_ANSWERS, None),
            Region(REGION_KEYED_VALUE_PLACES, c('offsetOfKeyedValuePlaces'), BYTES_RESERVED_FOR_KEYED_VALUE_PLACES, None),
            Region(REGION_COPIES_WITHOUT_FRAME, c('offsetOfCopiesWithoutFrame'), BYTES_RESERVED_FOR_COPIES_WITHOUT_FRAME, None),
            Region(REGION_TABLES_ABOVE, c('offsetOfTablesAboveInstance'), c('offsetOfBuiltinCells') - c('offsetOfTablesAboveInstance'), None),
            Region(REGION_BUILTIN_CELLS, c('offsetOfBuiltinCells'), c('offsetOfBuiltinValues') - c('offsetOfBuiltinCells'), 8),
            Region(REGION_BUILTIN_VALUES, c('offsetOfBuiltinValues'), string_cells - c('offsetOfBuiltinValues'), 8),
            Region(REGION_STRING_CELLS, string_cells, s.number_of_string_cells * SIZE_OF_STRING_CELL, SIZE_OF_STRING_CELL),
            Region(REGION_GLOBAL_BINDINGS, global_bindings, s.number_of_global_bindings * SIZE_OF_GLOBAL_BINDING, SIZE_OF_GLOBAL_BINDING),
            Region(REGION_METHOD_TABLE, method_table, round_up(s.size_of_method_table, LARGEST_PAGE_SIZE), None),
            Region(REGION_SITE_CACHES, site_caches, s.number_of_site_caches * c('sizeOfSiteCache'), c('sizeOfSiteCache')),
            Region(REGION_SITE_ANSWER_INDICES, site_indices, s.number_of_site_caches * SIZE_OF_SITE_ANSWER_INDEX, SIZE_OF_SITE_ANSWER_INDEX),
        ]
        return sorted(regions, key=lambda region: region.start)

    def describe(self, displacement):
        """
        Name an instance-relative offset.

        Args:
            displacement (int): Signed offset from the instance pointer, as the memory operand carries it.

        Returns:
            InstanceSlot: The kind of part, the element index, the name the image keeps and the details of the offset.
        """
        slot = self.described.get(displacement)
        if slot is None:
            slot = self.described[displacement] = self._describe(displacement)
        return slot

    def _describe(self, displacement):
        """
        Name an instance-relative offset the first time it is asked for.

        Names of string cells and sites are read from the image's coded texts,
        so each offset is named once and kept; callers copy the details before
        changing them.

        Args:
            displacement (int): Signed offset from the instance pointer.

        Returns:
            InstanceSlot: The kind of part, the element index, the name the image keeps and the details of the offset.
        """
        if self.members and self.member_offsets[0] <= displacement < self.member_zone_end:
            return self._member(displacement)
        region = self._region_of(displacement)
        if region is not None:
            return self._in_region(region, displacement)
        kind = KIND_INSTANCE_PART if displacement >= 0 else KIND_PREFIX_PART
        return InstanceSlot(kind, displacement, None, {'offset': displacement})

    def _member(self, displacement):
        """
        Name an offset that falls in the fixed members, or inside a member's bytes.

        Args:
            displacement (int): Offset inside the member zone.

        Returns:
            InstanceSlot: The member's name, with the offset inside it when it is not the member's first byte.
        """
        base, name = self.members[bisect.bisect_right(self.member_offsets, displacement) - 1]
        return InstanceSlot(KIND_MEMBER, displacement, name, {'member_offset': displacement - base})

    def _region_of(self, displacement):
        """
        Find the variable part that holds an offset.

        Args:
            displacement (int): Offset from the instance pointer.

        Returns:
            Region|None: The part, or None when no part holds the offset.
        """
        for region in self.regions:
            if region.contains(displacement):
                return region
        return None

    def _in_region(self, region, displacement):
        """
        Name an offset inside a variable part.

        Args:
            region (Region): The part that holds the offset.
            displacement (int): Offset from the instance pointer.

        Returns:
            InstanceSlot: The part's kind, the element index, the name and the byte position in the element.
        """
        relative = displacement - region.start
        if region.kind == REGION_STATICS:
            return self._statics(displacement, relative)
        if region.kind == REGION_CARDS:
            return InstanceSlot(region.kind, relative, None, {'statics_bytes': relative << BYTES_PER_CARD_SHIFT})
        if region.kind == REGION_STRING_CELLS:
            number = relative // SIZE_OF_STRING_CELL
            return InstanceSlot(region.kind, number, self.names['string'](number), {'byte': relative % SIZE_OF_STRING_CELL})
        if region.kind == REGION_GLOBAL_BINDINGS:
            return self._global_binding(region, relative)
        if region.kind in (REGION_SITE_CACHES, REGION_SITE_ANSWER_INDICES):
            number = relative // region.element
            return InstanceSlot(region.kind, number, self.names['site'](number), {'byte': relative % region.element})
        if region.kind in (REGION_BUILTIN_CELLS, REGION_BUILTIN_VALUES):
            return InstanceSlot(region.kind, relative // 8, None, {'byte': relative % 8})
        return InstanceSlot(region.kind, relative, None, {'offset': relative})

    def _statics(self, displacement, relative):
        """
        Name a statics word, by its word number and any name the image keeps for its byte offset.

        Args:
            displacement (int): Offset from the instance pointer.
            relative (int): Byte offset from the start of the statics.

        Returns:
            InstanceSlot: The statics kind, the word number, the name and the byte position in the word.
        """
        word = relative // SIZE_OF_STATICS_WORD
        name = self.names['statics'](relative, word)
        return InstanceSlot(REGION_STATICS, word, name, {'byte_offset': relative, 'byte_in_word': relative % SIZE_OF_STATICS_WORD})

    def _global_binding(self, region, relative):
        """
        Name a global binding record, by its number and the field that the offset reaches.

        Args:
            region (Region): The global bindings part.
            relative (int): Byte offset from the start of the global bindings.

        Returns:
            InstanceSlot: The binding's number, the name of its identifier, and the field.
        """
        number = relative // SIZE_OF_GLOBAL_BINDING
        field = relative % SIZE_OF_GLOBAL_BINDING
        return InstanceSlot(
            REGION_GLOBAL_BINDINGS,
            number,
            self.names['identifier'](number),
            {'field': GLOBAL_BINDING_FIELDS.get(field, 'byte{}'.format(field))},
        )


def read_named_variables(raw, identifier_text):
    """
    Decode the `namedVariables` stream into names for the statics of each module.

    The stream holds, for each module, a varint delta to the module number, the variable count, one entry per variable (the name as a delta of identifier numbers, the place as a zigzag delta in 4-byte units with a flag for a representation change, and the representation when it changes) and then the closure number runs that end the module.

    Args:
        raw (bytes): The table's bytes.
        identifier_text (callable): Maps an identifier number to its text, or None.

    Returns:
        dict: Statics byte offset to the variable's name, for every variable that has a name.

    Raises:
        ImageError: When the stream ends in the middle of a module.
    """
    names = {}
    position = 0
    module = 0
    while position < len(raw):
        delta, position = _read_varint(raw, position)
        module += delta
        count, position = _read_varint(raw, position)
        identifier = 0
        place = 0
        for _ in range(count):
            name_delta, position = _read_varint(raw, position)
            identifier += name_delta
            packed, position = _read_varint(raw, position)
            place += _unzigzag(packed >> 1)
            if packed & 1:
                _, position = _read_varint(raw, position)
            names[place * NAMED_VARIABLE_UNIT] = identifier_text(identifier) or 'n{}'.format(identifier)
        runs, position = _read_varint(raw, position)
        for _ in range(runs):
            _, position = _read_varint(raw, position)
            _, position = _read_varint(raw, position)
    return names


def _read_varint(raw, position):
    """
    Read one unsigned LEB128 value.

    Args:
        raw (bytes): The bytes to read.
        position (int): Offset of the first byte of the value.

    Returns:
        tuple: (the value, the offset just past it).

    Raises:
        ImageError: When the bytes end before the value does.
    """
    value = 0
    shift = 0
    while True:
        if position >= len(raw):
            raise ImageError('the named variables end inside a varint')
        byte = raw[position]
        position += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, position


def _unzigzag(value):
    """
    Undo the zigzag encoding of a signed value.

    Args:
        value (int): The zigzag-encoded value.

    Returns:
        int: The signed value.
    """
    return (value >> 1) ^ -(value & 1)
