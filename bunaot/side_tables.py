"""
The `SideTables` section: the frame, handlers, inline frames and call sites of each unit.

Each unit starts at the offset that its record in the `Functions` section
gives. The unit's first byte holds the flags, and the flags say which parts
follow, in this order:

* the frame changes, a count of coded bytes, the changes as offsets in code
  units, and the frame number that the `Frames` section holds;
* the start and size of the unit's frame maps, if any;
* the constructed callees, pairs of a site and a function, if any;
* the call-site head, with its prologue checks, its count of sites without
  code and its count of inline frames, if the unit has call sites;
* the handler rows, in a part that a plain varint sizes, if the unit has
  handlers, after the head and aligned to a byte;
* the inline frame parents and functions, two parts with their sizes, if the
  head counts inline frames;
* the call sites, which `read_call_sites` reads, after the checkpoints.

The prefix codes are the 38 that open the section. A flag of 64 is one the
loader rejects, and the decode refuses it too. A decoded unit carries its raw
flags as well as the parts they name.
"""

import collections

from .errors import ImageError
from .prefix_code import read_codes
from .side_tables_calls import (
    CHECKPOINT_SIZE,
    number_of_checkpoints,
    read_call_sites,
    read_handlers,
    read_inline_frames,
)
from .side_tables_faults import FaultSites
from .side_tables_stream import CodedStream, SideTableKind, plain_varint

HAS_INLINE_FRAMES = 1 << 0
HAS_HANDLERS = 1 << 1
HAS_FRAME_MAPS = 1 << 2
HAS_CALL_SITES = 1 << 3
HAS_POSITIONS = 1 << 4
SPILLS_ARGUMENT_REGISTERS = 1 << 5
REJECTED_BY_LOADER = 1 << 6
HAS_CONSTRUCTED_CALLEES = 1 << 7
FLAG_NAMES = {
    HAS_INLINE_FRAMES: 'HasInlineFrames',
    HAS_HANDLERS: 'HasHandlers',
    HAS_FRAME_MAPS: 'HasFrameMaps',
    HAS_CALL_SITES: 'HasCallSites',
    HAS_POSITIONS: 'HasPositions',
    SPILLS_ARGUMENT_REGISTERS: 'SpillsArgumentRegisters',
    REJECTED_BY_LOADER: 'RejectedByLoader',
    HAS_CONSTRUCTED_CALLEES: 'HasConstructedCallees',
}
DEFAULT_CODE_OFFSET_UNIT = 1

CallHead = collections.namedtuple(
    'CallHead',
    ['number_of_sites', 'has_inline_frames', 'prologue_checks', 'sites_without_code', 'number_of_inline_frames'],
)
UnitSideTable = collections.namedtuple(
    'UnitSideTable',
    [
        'flags',
        'frame_changes',
        'frame',
        'frame_maps',
        'constructed_callees',
        'prologue_checks',
        'sites_without_code',
        'handlers',
        'inline_frames',
        'call_sites',
    ],
)


def flag_names(flags):
    """
    Name the flags of a unit's side table.

    Args:
        flags (int): The flags byte.

    Returns:
        tuple: Names of the flags that are set, in bit order, with unknown bits as `Bit<n>`.
    """
    return tuple(
        FLAG_NAMES.get(1 << bit, 'Bit{}'.format(bit))
        for bit in range(8)
        if flags & (1 << bit)
    )


def read_frame(stream, unit):
    """
    Read the frame changes and the frame number of a unit.

    Args:
        stream (CodedStream): The unit, positioned after its flags.
        unit (int): Bytes in one code unit of the target.

    Returns:
        tuple: (frame changes as byte offsets, frame number or None when the unit has no frame).

    Raises:
        ImageError: When a change is cut short by the end of its bytes.
    """
    size = stream.varint(SideTableKind.FRAME_CHANGES_SIZE, SideTableKind.CONTINUATION)
    if not size:
        return (), None
    changes = []
    cumulative = 0
    distance = 0
    shift = 0
    kind = SideTableKind.FIRST_FRAME_CHANGE
    for _ in range(size):
        byte = stream.symbol(kind)
        kind = SideTableKind.LATER_FRAME_CHANGE
        distance |= (byte & 0x7F) << shift
        if byte & 0x80:
            shift += 7
            continue
        cumulative += distance
        changes.append(cumulative * unit)
        distance = 0
        shift = 0
    if shift:
        raise ImageError('a frame change is cut short at the end of its bytes')
    frame = stream.varint(SideTableKind.FRAME, SideTableKind.CONTINUATION)
    return tuple(changes), frame


def read_constructed_callees(stream):
    """
    Read the constructed callees of a unit, which are pairs of a site and a function.

    Args:
        stream (CodedStream): The unit, positioned at the size of the pairs.

    Returns:
        tuple: (site, function) pairs, with the site numbers counted cumulatively.
    """
    size = stream.varint(SideTableKind.CONTINUATION, SideTableKind.CONTINUATION)
    raw = bytes(stream.symbol(SideTableKind.CONSTRUCTED_CALLEE) for _ in range(size))
    pairs = []
    site = 0
    cursor = 0
    while cursor < len(raw):
        delta, cursor = plain_varint(raw, cursor)
        function, cursor = plain_varint(raw, cursor)
        site += delta
        pairs.append((site, function))
    return tuple(pairs)


def read_head(stream, unit):
    """
    Read the call-site head of a unit.

    Args:
        stream (CodedStream): The unit, positioned at the head.
        unit (int): Bytes in one code unit of the target.

    Returns:
        CallHead: The head, with prologue checks as byte offsets.
    """
    bits = stream.varint(SideTableKind.CALL_SITE_HEAD, SideTableKind.CALL_SITE_HEAD_CONTINUATION)
    has_inline_frames = bool(bits & 1)
    has_prologue_checks = bool(bits & 2)
    number_of_sites = bits >> 2
    prologue_checks = []
    if has_prologue_checks:
        count = stream.varint(SideTableKind.PROLOGUE_CHECK_COUNT, SideTableKind.CONTINUATION)
        for _ in range(count):
            call = stream.varint(SideTableKind.PROLOGUE_CALL, SideTableKind.PROLOGUE_CALL_CONTINUATION)
            resume = stream.varint(SideTableKind.PROLOGUE_RESUME, SideTableKind.CONTINUATION)
            prologue_checks.append((call * unit, resume * unit))
    sites_without_code = stream.varint(SideTableKind.SITES_WITHOUT_CODE, SideTableKind.CONTINUATION)
    number_of_inline_frames = 0
    if has_inline_frames:
        number_of_inline_frames = stream.varint(SideTableKind.INLINE_FRAME_COUNT, SideTableKind.CONTINUATION)
    return CallHead(
        number_of_sites,
        has_inline_frames,
        tuple(prologue_checks),
        sites_without_code,
        number_of_inline_frames,
    )


def decode_unit(data, codes, offset, unit):
    """
    Decode the side table of one unit.

    Args:
        data (bytes): The `SideTables` section.
        codes (list): The prefix codes of the section.
        offset (int): Offset of the unit's side table in the section.
        unit (int): Bytes in one code unit of the target.

    Returns:
        UnitSideTable: The unit's frame, handlers, inline frames and call sites.

    Raises:
        ImageError: When the flags are rejected or a part does not decode.
    """
    stream = CodedStream(codes, data, offset)
    flags = stream.symbol(SideTableKind.FLAGS)
    if flags & REJECTED_BY_LOADER:
        raise ImageError('side table at {} has flags {:#x} that the loader rejects'.format(offset, flags))
    frame_changes, frame = read_frame(stream, unit)
    frame_maps = None
    if flags & HAS_FRAME_MAPS:
        first = stream.varint(SideTableKind.FRAME_MAP_START, SideTableKind.FRAME_MAP_START_CONTINUATION)
        frame_maps = (first, stream.varint(SideTableKind.FRAME_MAP_SIZE, SideTableKind.CONTINUATION))
    constructed_callees = read_constructed_callees(stream) if flags & HAS_CONSTRUCTED_CALLEES else ()
    head = read_head(stream, unit) if flags & HAS_CALL_SITES else None
    cursor = stream.align()
    handlers = ()
    if flags & HAS_HANDLERS:
        size, begin = plain_varint(data, cursor)
        handlers = read_handlers(codes, data, begin)
        cursor = begin + size
    inline_frames = ()
    calls = ()
    if head is not None:
        if head.has_inline_frames:
            parents_size, parents_begin = plain_varint(data, cursor)
            functions_size, functions_begin = plain_varint(data, parents_begin + parents_size)
            inline_frames = read_inline_frames(
                codes,
                data,
                parents_begin,
                functions_begin,
                head.number_of_inline_frames,
                head.sites_without_code,
            )
            cursor = functions_begin + functions_size
        checkpoints_at = cursor
        first_block = checkpoints_at + number_of_checkpoints(head.number_of_sites) * CHECKPOINT_SIZE
        calls = read_call_sites(
            codes,
            data,
            first_block,
            checkpoints_at,
            head.number_of_sites,
            head.sites_without_code,
            unit,
        )
    return UnitSideTable(
        flags=flags,
        frame_changes=frame_changes,
        frame=frame,
        frame_maps=frame_maps,
        constructed_callees=constructed_callees,
        prologue_checks=head.prologue_checks if head is not None else (),
        sites_without_code=head.sites_without_code if head is not None else 0,
        handlers=handlers,
        inline_frames=inline_frames,
        call_sites=calls,
    )


class SideTables(object):
    """
    The side tables of an image, decoded unit by unit.
    """

    def __init__(self, image, code_offset_unit=DEFAULT_CODE_OFFSET_UNIT):
        """
        Open the `SideTables` section of an image.

        Args:
            image (Image): The image whose side tables to read.
            code_offset_unit (int): Bytes in one code unit, 1 on x86-64 and 4 on ARM64.
        """
        self._setup(image.section('SideTables'), code_offset_unit)

    @classmethod
    def from_bytes(cls, data, code_offset_unit=DEFAULT_CODE_OFFSET_UNIT):
        """
        Open a `SideTables` section that is already in memory.

        Args:
            data (bytes): The section.
            code_offset_unit (int): Bytes in one code unit, 1 on x86-64 and 4 on ARM64.

        Returns:
            SideTables: The side tables of the section.
        """
        tables = cls.__new__(cls)
        tables._setup(data, code_offset_unit)
        return tables

    def _setup(self, data, code_offset_unit):
        """
        Read the prefix codes that open the section.

        Args:
            data (bytes): The section.
            code_offset_unit (int): Bytes in one code unit.
        """
        self.data = data
        self.code_offset_unit = code_offset_unit
        self.codes = read_codes(data, SideTableKind.COUNT)

    def at(self, offset):
        """
        Decode the side table of the unit at an offset.

        Args:
            offset (int): Offset of the unit's side table in the section.

        Returns:
            UnitSideTable: The unit's frame, handlers, inline frames and call sites.

        Raises:
            ImageError: When the offset is outside the section or the table does not decode.
        """
        if not 0 <= offset < len(self.data):
            raise ImageError('side table offset {} is outside the section'.format(offset))
        return decode_unit(self.data, self.codes, offset, self.code_offset_unit)


__all__ = [
    'FLAG_NAMES',
    'FaultSites',
    'HAS_CALL_SITES',
    'HAS_CONSTRUCTED_CALLEES',
    'HAS_FRAME_MAPS',
    'HAS_HANDLERS',
    'HAS_INLINE_FRAMES',
    'HAS_POSITIONS',
    'REJECTED_BY_LOADER',
    'SPILLS_ARGUMENT_REGISTERS',
    'SideTables',
    'UnitSideTable',
    'flag_names',
]
