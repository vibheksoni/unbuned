"""
Names of the property sites of an image, and the dispatch from code to a name.

Every cached property access of the program is a site with a site number,
counted over all of them in the order of the instance's site caches. Compiled
code does not name the number. It passes the byte distance from the start of
the instance to the site's `u16` answers index, which `AOTInstanceLayout.h`
places at

    distance = indices_of_site_answers + 2 * site_number

where `indices_of_site_answers` is `first_page_at(end of the site caches)`.
A site's number is therefore `(distance - indices_of_site_answers) / 2`, and
`SiteNames.site_number_of_distance` makes that conversion. Code that calls a
`ReadAtSite` stub carries the distance as an immediate, in the instruction
that loads it before the call.

`NamesOfSites` holds one `u16` per site number: the identifier number of the
property, as `IdentifierEntry.number` numbers them. Zero means that the site
has no name. An identifier of 0xffff or more is written as the marker 0xffff
followed by the low and the high half of the number in the next two entries.
Those two entries are not site numbers of their own, so the decode skips them.

The layout that places the indices depends on the page size of the target.
`X86_64_LAYOUT` has 16 KiB pages and no distance to the page edge, as every
target but ARM64 Linux has. `ARM64_LINUX_LAYOUT` has 64 KiB pages with a 16 KiB
distance to the edge. The counts that the layout needs come from the
`ProgramTables` fixed part.
"""

import collections
import struct

from .errors import ImageError
from .program_tables import ProgramTables

KIB = 1024
SITE_CACHE_SIZE = 16
INDEX_OF_SITE_ANSWERS_SIZE = 2
STRING_CELL_SIZE = 4
GLOBAL_BINDING_SIZE = 24
GLOBAL_BINDINGS_ALIGNMENT = 8
OFFSET_OF_STRING_CELLS = 384 * KIB
LOOP_POLL_PAGE_BASE = 16 * KIB
NAME_STANDS_BEHIND = 0xFFFF
NUMBERS_OF_NAME_BEHIND = 3

InstanceSizes = collections.namedtuple(
    'InstanceSizes',
    ['number_of_string_cells', 'number_of_global_bindings', 'number_of_site_caches', 'size_of_method_table'],
)


def round_up(value, alignment):
    """
    Round a number up to a multiple of an alignment.

    Args:
        value (int): Number to round.
        alignment (int): Positive multiple to round to.

    Returns:
        int: The smallest multiple of `alignment` that is not below `value`.
    """
    return (value + alignment - 1) // alignment * alignment


class InstanceLayout(object):
    """
    Offsets of the parts of a compiled instance that hold the site answers.
    """

    def __init__(self, page_size, distance_to_page_edge):
        """
        Describe the page layout of one target.

        Args:
            page_size (int): Largest page size of the target, in bytes.
            distance_to_page_edge (int): Bytes between a page edge and the first
                address of the page, 0 unless the target keeps a gap.
        """
        self.page_size = page_size
        self.distance_to_page_edge = distance_to_page_edge
        self.offset_of_string_cells = OFFSET_OF_STRING_CELLS + page_size - LOOP_POLL_PAGE_BASE

    def first_page_at(self, offset):
        """
        Find the first page edge at or above an offset.

        Args:
            offset (int): Offset from the start of the instance.

        Returns:
            int: The offset of the page edge.
        """
        return round_up(offset - self.distance_to_page_edge, self.page_size) + self.distance_to_page_edge

    def offset_of_site_caches(self, sizes):
        """
        Find the first site cache of the instance.

        Args:
            sizes (InstanceSizes): Counts that size the instance.

        Returns:
            int: Offset of site cache 0.
        """
        global_bindings = round_up(
            self.offset_of_string_cells + STRING_CELL_SIZE * sizes.number_of_string_cells,
            GLOBAL_BINDINGS_ALIGNMENT,
        )
        end_of_global_bindings = global_bindings + GLOBAL_BINDING_SIZE * sizes.number_of_global_bindings
        method_table = self.first_page_at(end_of_global_bindings)
        return method_table + round_up(sizes.size_of_method_table, self.page_size)

    def offset_of_indices_of_site_answers(self, sizes):
        """
        Find the `u16` index of the first site answers, which code adds the site number to.

        Args:
            sizes (InstanceSizes): Counts that size the instance.

        Returns:
            int: Offset of the index of site number 0.
        """
        end_of_site_caches = self.offset_of_site_caches(sizes) + SITE_CACHE_SIZE * sizes.number_of_site_caches
        return self.first_page_at(end_of_site_caches)


X86_64_LAYOUT = InstanceLayout(16 * KIB, 0)
ARM64_LINUX_LAYOUT = InstanceLayout(64 * KIB, 16 * KIB)


def decode_site_names(words):
    """
    Read the identifier number of every site number of an image.

    Args:
        words (tuple): The `u16` elements of `NamesOfSites`.

    Returns:
        list: One entry per site number. An identifier number, 0 for a site
        without a name, or None for a number that a marker's name takes.

    Raises:
        ImageError: When a marker's name runs past the end of the section.
    """
    numbers = [None] * len(words)
    index = 0
    while index < len(words):
        if words[index] == NAME_STANDS_BEHIND:
            if index + NUMBERS_OF_NAME_BEHIND > len(words):
                raise ImageError('a site name behind a marker runs past the end of NamesOfSites')
            numbers[index] = words[index + 1] | words[index + 2] << 16
            index += NUMBERS_OF_NAME_BEHIND
        else:
            numbers[index] = words[index]
            index += 1
    return numbers


class SiteNames(object):
    """
    The property name of every site number, and the code-to-site dispatch.
    """

    def __init__(self, image, image_text, layout=X86_64_LAYOUT):
        """
        Read the names of the sites of an image.

        Args:
            image (Image): The image whose `NamesOfSites` section to read.
            image_text (ImageText): Resolves identifier numbers to text.
            layout (InstanceLayout): Page layout of the target that built the image.

        Raises:
            ImageError: When the section does not hold one name per site cache.
        """
        fixed = ProgramTables(image).fixed
        sizes = InstanceSizes(
            fixed.number_of_string_cells,
            fixed.number_of_global_bindings,
            fixed.number_of_site_caches,
            fixed.size_of_method_table,
        )
        data = image.section('NamesOfSites')
        words = struct.unpack('<{}H'.format(len(data) // 2), data[:len(data) // 2 * 2])
        self._setup(words, sizes, image_text, layout)

    @classmethod
    def from_words(cls, words, sizes, image_text, layout=X86_64_LAYOUT):
        """
        Build the names from their words, without an image.

        Args:
            words (tuple): The `u16` elements of `NamesOfSites`.
            sizes (InstanceSizes): Counts that size the instance.
            image_text (ImageText): Resolves identifier numbers to text.
            layout (InstanceLayout): Page layout of the target.

        Returns:
            SiteNames: The names of the sites.
        """
        names = cls.__new__(cls)
        names._setup(words, sizes, image_text, layout)
        return names

    def _setup(self, words, sizes, image_text, layout):
        """
        Decode the words and keep what the lookups need.

        Args:
            words (tuple): The `u16` elements of `NamesOfSites`.
            sizes (InstanceSizes): Counts that size the instance.
            image_text (ImageText): Resolves identifier numbers to text.
            layout (InstanceLayout): Page layout of the target.

        Raises:
            ImageError: When the words do not match the number of site caches.
        """
        if len(words) != sizes.number_of_site_caches:
            raise ImageError('NamesOfSites has {} names for {} site caches'.format(len(words), sizes.number_of_site_caches))
        self.layout = layout
        self.sizes = sizes
        self.base = layout.offset_of_indices_of_site_answers(sizes)
        self._numbers = decode_site_names(words)
        self._image_text = image_text
        self._entries = None

    @property
    def count(self):
        """
        Number of site numbers of the program.

        Returns:
            int: The number of site caches.
        """
        return len(self._numbers)

    def distance_of_site(self, site_number):
        """
        Find the code immediate that names a site.

        Args:
            site_number (int): Site number, an index into `NamesOfSites`.

        Returns:
            int: The byte distance from the start of the instance.
        """
        return self.base + INDEX_OF_SITE_ANSWERS_SIZE * site_number

    def site_number_of_distance(self, distance):
        """
        Find the site number that a code immediate names.

        Args:
            distance (int): Byte distance from the start of the instance, as code carries it.

        Returns:
            int|None: The site number, or None when the distance names no site.
        """
        offset = distance - self.base
        if offset < 0 or offset % INDEX_OF_SITE_ANSWERS_SIZE:
            return None
        number = offset // INDEX_OF_SITE_ANSWERS_SIZE
        return number if number < self.count else None

    def identifier_number(self, site_number):
        """
        Find the identifier number that a site's property has.

        Args:
            site_number (int): Site number.

        Returns:
            int|None: The identifier number, 0 for a site without a name, or None
            for a number that is not a site of its own.
        """
        if not 0 <= site_number < self.count:
            return None
        return self._numbers[site_number]

    def identifier_of(self, site_number):
        """
        Read the identifier that a site's property is named by.

        Args:
            site_number (int): Site number.

        Returns:
            IdentifierEntry|None: The identifier with its kind and text, or None
            for a site without a name.
        """
        number = self.identifier_number(site_number)
        if not number:
            return None
        if self._entries is None:
            self._entries = self._image_text.identifier_entries()
        return self._entries[number] if number < len(self._entries) else None

    def name_of(self, site_number):
        """
        Read the property name of a site.

        Args:
            site_number (int): Site number.

        Returns:
            str|None: The property name, or None for a site without a name.
        """
        entry = self.identifier_of(site_number)
        return entry.text if entry else None

    def named_sites(self):
        """
        Read every site that has a property name.

        Returns:
            generator: (site number, IdentifierEntry) per named site, in order.
        """
        for site_number in range(self.count):
            entry = self.identifier_of(site_number)
            if entry is not None:
                yield site_number, entry
