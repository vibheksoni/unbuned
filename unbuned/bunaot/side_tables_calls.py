"""
Handler rows, inline frames and call sites of a unit's side table.

Site numbers count from 0, the unit itself. The sites without code come next,
then one site for each inlined call, and the call sites follow in address
order, as `SiteDescription` numbers them. A handler row covers the site
numbers from its start up to, not including, its end.

Call sites come in blocks of 64. Each block opens with the details of the
sites that need them, a `SitesWithDetails` count and then a skip and a detail
word for each. Plain sites take no detail, and the block closes with one
distance for every site, from the offset of the site before. A distance is in
code units, which are bytes on x86-64. A block starts at a byte boundary, and
a checkpoint of 12 bytes for every block after the first records where the
block starts, the offset and the frame before it, which the decode checks.
"""

import collections
import struct

from .errors import ImageError
from .side_tables_stream import CodedStream, SideTableKind, zigzag_decode

HANDLER_KINDS = ('Catch', 'Finally', 'SynthesizedCatch', 'SynthesizedFinally')
CALL_SITE_KINDS = (
    'Plain',
    'Construct',
    'TailCall',
    'TailConstruct',
    'FirstRead',
    'InsideBuiltin',
    'InsideCallee',
    'InsideBuiltinCallee',
    'ConstructInsideBuiltin',
    'ConstructInsideBuiltinCallee',
    'AwaitedCall',
)
FIRST_READ_KIND = 4
BUILTIN_KINDS = frozenset((5, 7, 8, 9))
DETAIL_KIND_MASK = 15
DETAIL_FIELD_SHIFT = 4
SITES_BETWEEN_CHECKPOINTS = 64
CHECKPOINT_FORMAT = '<3I'
CHECKPOINT_SIZE = struct.calcsize(CHECKPOINT_FORMAT)

Handler = collections.namedtuple('Handler', ['start', 'end', 'target', 'kind'])
InlineFrame = collections.namedtuple('InlineFrame', ['frame', 'site', 'parent', 'function', 'is_tail_call', 'is_construct'])
CallSite = collections.namedtuple(
    'CallSite',
    ['site', 'offset', 'kind', 'frame', 'builtin', 'first_read_site', 'first_read_column'],
)


def number_of_checkpoints(number_of_sites):
    """
    Count the checkpoints that stand in front of the blocks of call sites.

    Args:
        number_of_sites (int): Number of call sites of the unit.

    Returns:
        int: One checkpoint for every block after the first.
    """
    return (number_of_sites - 1) // SITES_BETWEEN_CHECKPOINTS if number_of_sites else 0


def read_handlers(codes, data, begin):
    """
    Read the handler rows of a unit.

    Args:
        codes (list): The prefix codes of the section.
        data (bytes): The `SideTables` section.
        begin (int): Offset of the first byte of the handler stream.

    Returns:
        tuple: One Handler per row, in order.

    Raises:
        ImageError: When a row names a handler type that does not exist.
    """
    stream = CodedStream(codes, data, begin)
    rows = stream.varint(SideTableKind.HANDLER_ROWS, SideTableKind.CONTINUATION)
    handlers = []
    end_of_last = 0
    target = 0
    for _ in range(rows):
        skipped = stream.varint(SideTableKind.HANDLER_START, SideTableKind.CONTINUATION)
        further = stream.varint(SideTableKind.HANDLER_SITES, SideTableKind.CONTINUATION)
        word = stream.varint(SideTableKind.HANDLER_TARGET, SideTableKind.HANDLER_TARGET_CONTINUATION)
        start = end_of_last + skipped
        end_of_last = start + further + 1
        target += zigzag_decode(word >> 2)
        handler_type = word & 3
        if handler_type >= len(HANDLER_KINDS):
            raise ImageError('a handler row has type {}'.format(handler_type))
        handlers.append(Handler(start, end_of_last, target, HANDLER_KINDS[handler_type]))
    return tuple(handlers)


def read_inline_frames(codes, data, parents_begin, functions_begin, count, sites_without_code):
    """
    Read the inline frames of a unit, from its parent and function streams.

    Args:
        codes (list): The prefix codes of the section.
        data (bytes): The `SideTables` section.
        parents_begin (int): Offset of the stream of parent words.
        functions_begin (int): Offset of the stream of function numbers.
        count (int): Number of inline frames, not counting the unit itself.
        sites_without_code (int): Number of sites without code, which the
            inlined calls come last among.

    Returns:
        tuple: One InlineFrame per frame, frame 1 first.

    Raises:
        ImageError: When a frame's parent is not an earlier frame.
    """
    parents = CodedStream(codes, data, parents_begin)
    functions = CodedStream(codes, data, functions_begin)
    frames = []
    for frame in range(1, count + 1):
        word = parents.varint(SideTableKind.INLINE_FRAME_PARENT, SideTableKind.CONTINUATION)
        function = functions.varint(SideTableKind.INLINE_FUNCTION, SideTableKind.INLINE_FUNCTION_CONTINUATION)
        parent = word >> 2
        if parent >= frame:
            raise ImageError('inline frame {} has parent {}'.format(frame, parent))
        frames.append(InlineFrame(
            frame,
            sites_without_code - count + frame,
            parent,
            function,
            bool(word & 1),
            bool(word & 2),
        ))
    return tuple(frames)


def read_details(stream):
    """
    Read the details of the sites of one block that need them.

    Args:
        stream (CodedStream): The block, positioned at its `SitesWithDetails` count.

    Returns:
        dict: Site index within the block to (kind index, field, builtin or None).

    Raises:
        ImageError: When a detail names a kind that does not exist.
    """
    count = stream.varint(SideTableKind.SITES_WITH_DETAILS, SideTableKind.CONTINUATION)
    details = {}
    site = 0
    follows_inlined = False
    for _ in range(count):
        site += stream.varint(SideTableKind.SITES_SKIPPED, SideTableKind.CONTINUATION)
        if follows_inlined:
            word = stream.varint(SideTableKind.SITE_DETAILS_AFTER_INLINED, SideTableKind.SITE_DETAILS_AFTER_INLINED_CONTINUATION)
        else:
            word = stream.varint(SideTableKind.SITE_DETAILS, SideTableKind.SITE_DETAILS_CONTINUATION)
        kind = word & DETAIL_KIND_MASK
        if kind >= len(CALL_SITE_KINDS):
            raise ImageError('a call site detail has kind {}'.format(kind))
        field = word >> DETAIL_FIELD_SHIFT
        follows_inlined = field != 0
        builtin = None
        if kind in BUILTIN_KINDS:
            builtin = stream.varint(SideTableKind.CALLED_BUILTIN, SideTableKind.CALLED_BUILTIN_CONTINUATION)
        details[site] = (kind, field, builtin)
        site += 1
    return details


def check_checkpoint(data, checkpoints_at, index, position, offset, frame):
    """
    Compare a checkpoint with the decode that reached its block.

    Args:
        data (bytes): The `SideTables` section.
        checkpoints_at (int): Offset of the first checkpoint.
        index (int): Index of the checkpoint, which describes block index + 1.
        position (int): Offset of the block from the first block.
        offset (int): Offset in code units of the site before the block.
        frame (int): Inline frame of the site before the block.

    Raises:
        ImageError: When the checkpoint and the decode disagree.
    """
    stored = struct.unpack_from(CHECKPOINT_FORMAT, data, checkpoints_at + index * CHECKPOINT_SIZE)
    if stored != (offset, position, frame):
        raise ImageError(
            'call-site checkpoint {} is {}, the decode reached {}'.format(index, stored, (offset, position, frame))
        )


def read_call_sites(codes, data, first_block, checkpoints_at, number_of_sites, number_without_code, unit):
    """
    Decode the call sites of a unit, block by block.

    Args:
        codes (list): The prefix codes of the section.
        data (bytes): The `SideTables` section.
        first_block (int): Offset of the first block of call sites.
        checkpoints_at (int): Offset of the checkpoints in front of the blocks.
        number_of_sites (int): Number of call sites, as the head counts them.
        number_without_code (int): Number of sites without code, the last of
            which the first call site follows.
        unit (int): Bytes in one code unit of the target.

    Returns:
        tuple: One CallSite per site, in address order.

    Raises:
        ImageError: When a block disagrees with its checkpoint or a site is malformed.
    """
    sites = []
    offset = 0
    frame = 0
    number = number_without_code
    pending = None
    cursor = first_block
    blocks = (number_of_sites + SITES_BETWEEN_CHECKPOINTS - 1) // SITES_BETWEEN_CHECKPOINTS
    for block in range(blocks):
        if block:
            check_checkpoint(data, checkpoints_at, block - 1, cursor - first_block, offset // unit, frame)
        stream = CodedStream(codes, data, cursor)
        details = read_details(stream)
        block_size = min(SITES_BETWEEN_CHECKPOINTS, number_of_sites - block * SITES_BETWEEN_CHECKPOINTS)
        previous_detailed = False
        for index in range(block_size):
            if previous_detailed:
                kind_of_distance = (SideTableKind.DISTANCE_AFTER_DETAILS, SideTableKind.DISTANCE_AFTER_DETAILS_CONTINUATION)
            else:
                kind_of_distance = (SideTableKind.DISTANCE, SideTableKind.DISTANCE_CONTINUATION)
            offset += stream.varint(kind_of_distance[0], kind_of_distance[1]) * unit
            number += 1
            detail = details.get(index)
            previous_detailed = detail is not None
            if detail is None:
                sites.append(CallSite(number, offset, 'Plain', frame, None, pending, None))
                pending = None
                continue
            kind, field, builtin = detail
            if kind == FIRST_READ_KIND and not field & 1:
                frame = field >> 1
                sites.append(CallSite(number, offset, 'FirstRead', frame, None, None, None))
                pending = number
                continue
            if kind == FIRST_READ_KIND:
                sites.append(CallSite(number, offset, 'Plain', frame, None, pending, field >> 1))
                pending = None
                continue
            frame = field
            sites.append(CallSite(number, offset, CALL_SITE_KINDS[kind], frame, builtin, pending, None))
            pending = None
        cursor = stream.align()
    return tuple(sites)
