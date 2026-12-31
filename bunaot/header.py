"""
Parse the `ImageHeader` that opens every Bun ahead-of-time compiled image.
"""

import collections
import struct

from .errors import ImageError
from .layout import (
    CODE_RANGES_FIELDS,
    CODE_RANGES_OFFSET,
    COUNTS_FORMAT,
    COUNTS_OFFSET,
    FLAGS_OFFSET,
    HEADER_FIXED_FORMAT,
    HEAP_FORMAT,
    HEAP_OFFSET,
    IMAGE_MAGIC,
    NUMBER_RANGES_FIELDS,
    NUMBER_RANGES_OFFSETS,
    NUMBER_RANGES_SIZE,
    OPTIONS_OFFSET,
    OPTIONS_SIZE,
    OTHER_IDENTIFIER_SIZE,
    SECTION_NAMES,
    SECTION_RANGE_SIZE,
    SECTIONS_OFFSET,
    STRING_HEADER_SIZE,
    STRING_RECORD_SIZE,
    SUPPORTED_FORMAT_VERSIONS,
)

SectionRange = collections.namedtuple('SectionRange', ['offset', 'size'])
HeapOptions = collections.namedtuple(
    'HeapOptions',
    ['size_class_progression', 'marked_block_cage_shift', 'reserved'],
)
CodeRanges = collections.namedtuple('CodeRanges', CODE_RANGES_FIELDS)
NumberRanges = collections.namedtuple('NumberRanges', NUMBER_RANGES_FIELDS)
ImageHeader = collections.namedtuple(
    'ImageHeader',
    [
        'magic',
        'stamp',
        'identity',
        'size',
        'code_offset',
        'code_size',
        'address',
        'executable_size',
        'format_version',
        'size_of_code_of_start',
        'options',
        'heap',
        'sections',
        'function_count',
        'max_regexp_output_size',
        'code',
        'flags',
        'numbers',
        'numbers_offset',
        'string_record_size',
    ],
)


def align_up(value, alignment):
    """
    Round a value up to a multiple of an alignment.

    Args:
        value (int): Value to round.
        alignment (int): Power-of-two alignment.

    Returns:
        int: The smallest multiple of `alignment` not below `value`.
    """
    return (value + alignment - 1) // alignment * alignment


def string_record_size_for(numbers, sections):
    """
    Tell which string header layout the image uses.

    A position-independent image keeps 8 byte `ImageStringRecord`s, any other
    image keeps 24 byte `ImageStringHeader`s, one per string header number.

    Args:
        numbers (NumberRanges): Candidate number ranges.
        sections (dict): Section name to SectionRange.

    Returns:
        int|None: 8 or 24, or None when neither layout fits the section size.
    """
    size = sections['StringHeaders'].size
    count = numbers.end_of_string_headers
    if not count:
        return None
    if size == count * STRING_RECORD_SIZE:
        return STRING_RECORD_SIZE
    if size == count * STRING_HEADER_SIZE:
        return STRING_HEADER_SIZE
    return None


def number_ranges_fit(numbers, sections):
    """
    Check candidate number ranges against the sections that they size.

    Args:
        numbers (NumberRanges): Candidate number ranges.
        sections (dict): Section name to SectionRange.

    Returns:
        bool: True when every range is consistent with its section.
    """
    identifiers = sections['Identifiers'].size
    listed_bytes = identifiers - align_up(numbers.end_of_identifiers, 4)
    strings_bytes = numbers.number_of_string_words * 4
    return (
        string_record_size_for(numbers, sections) is not None
        and 0 < numbers.end_of_identifiers <= numbers.end_of_string_headers
        and listed_bytes >= 0
        and not listed_bytes % OTHER_IDENTIFIER_SIZE
        and strings_bytes <= sections['Strings'].size
        and (not numbers.number_of_coded_texts or strings_bytes < sections['Strings'].size)
        and numbers.number_of_placed_constants * 4 <= sections['StringConstants'].size
    )


def read_number_ranges(data, offset, version, sections, first_section):
    """
    Read `ImageHeader::numbers`, which follows arrays whose length varies by engine build.

    The offset known for the format version is tried first. Any other offset
    that lies between the flags and the first section is tried after it, and
    the first whose ranges fit their sections wins.

    Args:
        data (bytes|mmap): Buffer that holds the image.
        offset (int): Absolute offset of the image header.
        version (int): Image format version.
        sections (dict): Section name to SectionRange.
        first_section (int): Offset of the first section within the image.

    Returns:
        tuple: (NumberRanges, offset of the ranges within the header)

    Raises:
        ImageError: When no offset yields ranges that fit the sections.
    """
    known = NUMBER_RANGES_OFFSETS.get(version)
    candidates = [] if known is None else [known]
    candidates.extend(
        place for place in range(FLAGS_OFFSET + 4, first_section - NUMBER_RANGES_SIZE + 1, 4)
        if place != known
    )
    for place in candidates:
        numbers = NumberRanges(*struct.unpack_from('<7I', data, offset + place))
        if number_ranges_fit(numbers, sections):
            return numbers, place
    raise ImageError('the header of format {} holds no number ranges that fit its sections; supported formats: {}'.format(
        version, ', '.join(str(known_version) for known_version in sorted(SUPPORTED_FORMAT_VERSIONS))))


def parse_header(data, offset=0):
    """
    Parse the image header at an offset.

    Args:
        data (bytes|mmap): Buffer that holds the image.
        offset (int): Absolute offset of the image header.

    Returns:
        ImageHeader: The parsed header, with section offsets relative to the image start.

    Raises:
        ImageError: When the bytes are no readable image header.
    """
    if offset + SECTIONS_OFFSET > len(data):
        raise ImageError('the buffer ends inside the image header')
    fixed = struct.unpack_from(HEADER_FIXED_FORMAT, data, offset)
    magic, stamp, identity, size, code_offset, code_size, address, executable_size, version, start_code = fixed
    if magic != IMAGE_MAGIC:
        raise ImageError('no BUNAOT01 magic at offset {}'.format(offset))
    if offset + size > len(data):
        raise ImageError('the image claims {} bytes but the buffer holds {}'.format(size, len(data) - offset))

    sections = collections.OrderedDict()
    for index, name in enumerate(SECTION_NAMES):
        section_offset, section_size = struct.unpack_from(
            '<II', data, offset + SECTIONS_OFFSET + index * SECTION_RANGE_SIZE
        )
        if section_offset + section_size > size:
            raise ImageError('section {} reaches past the end of the image'.format(name))
        sections[name] = SectionRange(section_offset, section_size)

    first_section = min(section.offset for section in sections.values())
    numbers, numbers_offset = read_number_ranges(data, offset, version, sections, first_section)
    function_count, max_regexp_output_size = struct.unpack_from(COUNTS_FORMAT, data, offset + COUNTS_OFFSET)
    code = CodeRanges(*struct.unpack_from(
        '<{}I'.format(len(CODE_RANGES_FIELDS)), data, offset + CODE_RANGES_OFFSET
    ))
    flags, = struct.unpack_from('<I', data, offset + FLAGS_OFFSET)

    return ImageHeader(
        magic=magic,
        stamp=stamp,
        identity=bytes(identity),
        size=size,
        code_offset=code_offset,
        code_size=code_size,
        address=address,
        executable_size=executable_size,
        format_version=version,
        size_of_code_of_start=start_code,
        options=bytes(data[offset + OPTIONS_OFFSET:offset + OPTIONS_OFFSET + OPTIONS_SIZE]),
        heap=HeapOptions(*struct.unpack_from(HEAP_FORMAT, data, offset + HEAP_OFFSET)),
        sections=sections,
        function_count=function_count,
        max_regexp_output_size=max_regexp_output_size,
        code=code,
        flags=flags,
        numbers=numbers,
        numbers_offset=numbers_offset,
        string_record_size=string_record_size_for(numbers, sections),
    )
