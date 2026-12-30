"""
Read access to one Bun ahead-of-time compiled image.
"""

from .header import parse_header
from .layout import IMAGE_FLAG_NAMES, STRING_RECORD_SIZE, SUPPORTED_FORMAT_VERSIONS


class Image(object):
    """
    A `BUNAOT01` image inside a larger buffer.

    The buffer is never copied whole: each section is sliced out on request,
    which keeps an image inside a memory-mapped executable cheap to open.
    """

    def __init__(self, data, offset=0):
        """
        Parse the header of the image at an offset.

        Args:
            data (bytes|mmap): Buffer that holds the image.
            offset (int): Absolute offset of the image header.

        Raises:
            ImageError: When the bytes are no readable image.
        """
        self.data = data
        self.offset = offset
        self.header = parse_header(data, offset)

    @property
    def size(self):
        """
        Size of the image in bytes.

        Returns:
            int: `ImageHeader::size`.
        """
        return self.header.size

    @property
    def format_version(self):
        """
        Format version the image was written in.

        Returns:
            int: `ImageHeader::formatVersion`.
        """
        return self.header.format_version

    @property
    def is_supported_version(self):
        """
        Whether this reader was written against the image's format version.

        Returns:
            bool: True for a version whose layout was checked against the engine source.
        """
        return self.header.format_version in SUPPORTED_FORMAT_VERSIONS

    @property
    def is_position_independent(self):
        """
        Whether the image keeps string records instead of absolute string headers.

        Returns:
            bool: True for an image written with `ENABLE(AOT_POSITION_INDEPENDENT_IMAGE)`.
        """
        return self.header.string_record_size == STRING_RECORD_SIZE

    @property
    def function_count(self):
        """
        Number of compiled functions in the image.

        Returns:
            int: `ImageCounts::functions`.
        """
        return self.header.function_count

    def has_flag(self, name):
        """
        Test one `ImageFlag` by name.

        Args:
            name (str): Flag name as `AOTImageFormat.h` spells it.

        Returns:
            bool: True when the flag is set.
        """
        return bool(self.header.flags & (1 << IMAGE_FLAG_NAMES.index(name)))

    def flag_names(self):
        """
        List the names of every flag the image sets.

        Returns:
            list: Flag names in bit order, with unknown bits as `Bit<n>`.
        """
        names = []
        for bit in range(32):
            if self.header.flags & (1 << bit):
                names.append(IMAGE_FLAG_NAMES[bit] if bit < len(IMAGE_FLAG_NAMES) else 'Bit{}'.format(bit))
        return names

    def section_range(self, name):
        """
        Look up where a section lies.

        Args:
            name (str): Section name as `FOR_EACH_AOT_IMAGE_SECTION` spells it.

        Returns:
            SectionRange: Offset relative to the image start, and size.
        """
        return self.header.sections[name]

    def section(self, name):
        """
        Copy one section out of the buffer.

        Args:
            name (str): Section name as `FOR_EACH_AOT_IMAGE_SECTION` spells it.

        Returns:
            bytes: The section's bytes.
        """
        section = self.header.sections[name]
        start = self.offset + section.offset
        return bytes(self.data[start:start + section.size])

    def code(self):
        """
        Copy the image's code part, which starts at `ImageHeader::codeOffset`.

        Returns:
            bytes: The machine code and the data that the code reads.
        """
        start = self.offset + self.header.code_offset
        return bytes(self.data[start:start + self.header.code_size])
