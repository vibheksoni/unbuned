"""
Locate the ahead-of-time compiled image inside a Bun standalone module graph.

Bun writes the image into the graph blob and records where it lies as one
`StringPointer` in the compiled-program record, which follows the module
table in the graph's tail. Every pointer in the graph is relative to the
blob start plus its eight byte length header.
"""

import collections
import struct

from .layout import IMAGE_MAGIC

GRAPH_TRAILER = b'\n---- Bun! ----\n'
GRAPH_OFFSETS_SIZE = 32
GRAPH_POINTER_BASE = 8
MAX_TAIL_SCAN = 16 * 1024 * 1024

ImageLocation = collections.namedtuple('ImageLocation', ['offset', 'size', 'found_by'])


def image_size_at(data, offset, end):
    """
    Read the size an image header claims, if a plausible header lies there.

    Args:
        data (bytes|mmap): Buffer that holds the image.
        offset (int): Absolute offset of the candidate header.
        end (int): Absolute offset past which the image may not reach.

    Returns:
        int|None: The image size, or None when no plausible header lies at `offset`.
    """
    if offset < 0 or offset + 80 > end or data[offset:offset + 8] != IMAGE_MAGIC:
        return None
    size, code_offset = struct.unpack_from('<QQ', data, offset + 32)
    version, = struct.unpack_from('<I', data, offset + 72)
    if not 0 < code_offset < size or offset + size > end or not 0 < version < 256:
        return None
    return size


def find_magic_offsets(data, start, end):
    """
    List every eight byte aligned occurrence of the image magic in a range.

    Args:
        data (bytes|mmap): Buffer to scan.
        start (int): Absolute offset where the scan begins.
        end (int): Absolute offset where the scan stops.

    Returns:
        list: Absolute offsets of the aligned occurrences.
    """
    offsets = []
    position = data.find(IMAGE_MAGIC, start, end)
    while position != -1:
        if not (position - start) % 8:
            offsets.append(position)
        position = data.find(IMAGE_MAGIC, position + 1, end)
    return offsets


def find_pointed_image(data, start, end, magic_offsets):
    """
    Find the image through the pointer that the graph tail records for it.

    Args:
        data (bytes|mmap): Buffer that holds the graph.
        start (int): Absolute offset of the graph blob, its length header included.
        end (int): Absolute offset of the end of the graph blob.
        magic_offsets (list): Absolute offsets of candidate image headers.

    Returns:
        ImageLocation|None: The image the graph points at, or None.
    """
    trailer = data.rfind(GRAPH_TRAILER, start, end)
    if trailer == -1 or trailer - GRAPH_OFFSETS_SIZE < start:
        return None
    header = trailer - GRAPH_OFFSETS_SIZE
    _byte_count, modules_offset, modules_length = struct.unpack_from('<QII', data, header)
    tail = start + GRAPH_POINTER_BASE + modules_offset + modules_length
    if not start <= tail <= header:
        return None
    tail = max(tail, header - MAX_TAIL_SCAN)
    candidates = {}
    for offset in magic_offsets:
        size = image_size_at(data, offset, end)
        if size is not None:
            candidates[offset - start - GRAPH_POINTER_BASE] = (offset, size)
    for position in range(tail, header - 7, 4):
        pointer_offset, pointer_length = struct.unpack_from('<II', data, position)
        found = candidates.get(pointer_offset)
        if found is not None and found[1] == pointer_length:
            return ImageLocation(found[0], found[1], 'graph pointer')
    return None


def find_image(data, start=0, end=None):
    """
    Locate the `BUNAOT01` image inside a Bun graph blob.

    The pointer that the graph records is preferred. A magic scan whose
    header passes the size checks is the fallback, for graphs whose tail
    layout this reader does not know.

    Args:
        data (bytes|mmap): Buffer that holds the graph.
        start (int): Absolute offset of the graph blob, its length header included.
        end (int|None): Absolute offset of the end of the graph blob, default the buffer end.

    Returns:
        ImageLocation|None: Where the image lies, or None when the graph holds none.
    """
    if end is None:
        end = len(data)
    magic_offsets = find_magic_offsets(data, start, end)
    if not magic_offsets:
        return None
    pointed = find_pointed_image(data, start, end, magic_offsets)
    if pointed is not None:
        return pointed
    for offset in magic_offsets:
        size = image_size_at(data, offset, end)
        if size is not None:
            return ImageLocation(offset, size, 'magic scan')
    return None
