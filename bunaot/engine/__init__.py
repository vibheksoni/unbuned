"""
Engine tables of Bun ahead-of-time compiled images, one generated module per format version.

`tables_for` gives the stub families, the runtime table entries and the
instance layout of the engine that wrote a format version. The data lives in
`v<version>.py`, which `tools/generate_engine_tables.py` writes from the engine
source. `StubKey` decodes the 64-bit keys that name shared stubs against those
families.

The offsets of the variable parts of the instance follow `runtime/AOTInstanceLayout.h`
for x86-64 with 16 KB pages, where the statics, string cells, global bindings,
method table and site caches come after the fixed members.
"""

import collections

from . import v6, v8
from .stub_key import StubKey

StubFamily = collections.namedtuple(
    'StubFamily',
    ['name', 'kind', 'forms', 'axes', 'min_count', 'max_count', 'isa', 'columns'],
)
InstanceSizes = collections.namedtuple(
    'InstanceSizes',
    [
        'size_of_statics',
        'number_of_string_cells',
        'number_of_global_bindings',
        'number_of_site_caches',
        'size_of_method_table',
    ],
)

GENERATED_MODULES = {6: v6, 8: v8}
POINTER_ALIGNMENT = 8
_TABLES = {}

__all__ = [
    'EngineTables',
    'InstanceSizes',
    'StubFamily',
    'StubKey',
    'tables_for',
]


def round_up(value, multiple):
    """
    Round a non-negative number up to a multiple.

    Args:
        value (int): The number to round.
        multiple (int): The multiple to round to.

    Returns:
        int: The smallest multiple of `multiple` that is at least `value`.
    """
    return (value + multiple - 1) // multiple * multiple


class EngineTables(object):
    """
    The tables of one engine build: stub families, runtime entries and instance layout.
    """

    def __init__(self, format_version, module):
        """
        Read the tables out of a generated module.

        Args:
            format_version (int): Image format version the module describes.
            module (module): The generated module, such as `v6`.
        """
        self.format_version = format_version
        self.commit = module.ENGINE_COMMIT
        self.stub_families = tuple(StubFamily(*row) for row in module.STUB_FAMILIES)
        self.front_end_rows = tuple(module.FRONT_END_ROWS)
        self.runtime_entries = tuple(module.RUNTIME_ENTRIES)
        self.instance_members = dict(module.INSTANCE_MEMBERS)
        self.instance_constants = dict(module.INSTANCE_CONSTANTS)

    def constant(self, name):
        """
        Read one layout constant of the instance.

        Args:
            name (str): The constant's name as `InstanceLayout` spells it.

        Returns:
            int: The constant's value.
        """
        return self.instance_constants[name]

    def first_page_at(self, offset):
        """
        Give the first offset at or after a point that begins a page, as `InstanceLayout::firstPageAt` does.

        Args:
            offset (int): The offset to round.

        Returns:
            int: The offset of the page, which lies `distanceToPageEdge` behind a page multiple.
        """
        edge = self.constant('distanceToPageEdge')
        page = self.constant('largestPageSize')
        return round_up(offset - edge, page) + edge

    def bytes_reserved_for_statics(self, sizes):
        """
        Give the bytes that the statics reserve, rounded to the granule below the instance.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The reserved bytes, at least one granule.
        """
        return round_up(max(sizes.size_of_statics, 1), self.constant('granuleBelowInstance'))

    def statics_offset(self, sizes):
        """
        Give the offset of the statics from the instance pointer.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset, which is negative.
        """
        reserved = self.bytes_reserved_for_statics(sizes)
        return -(self.constant('bytesReservedForPrefixAndPollPage') + reserved)

    def cards_offset(self, sizes):
        """
        Give the offset of the cards, one byte for each 256 bytes of statics, in front of the statics.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset, which is negative.
        """
        reserved = self.bytes_reserved_for_statics(sizes)
        return self.statics_offset(sizes) - (reserved >> self.constant('cardShift'))

    def string_cell_offset(self, number):
        """
        Give the offset of one string cell.

        Args:
            number (int): The string cell's number.

        Returns:
            int: The offset from the instance pointer.
        """
        return self.constant('offsetOfStringCells') + number * self.constant('sizeOfStringCell')

    def global_bindings_offset(self, sizes):
        """
        Give the offset of the global bindings, which follow the string cells aligned to eight bytes.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset from the instance pointer.
        """
        return round_up(self.string_cell_offset(sizes.number_of_string_cells), POINTER_ALIGNMENT)

    def end_of_global_bindings(self, sizes):
        """
        Give the offset just past the last global binding.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset from the instance pointer.
        """
        size = sizes.number_of_global_bindings * self.constant('sizeOfGlobalBinding')
        return self.global_bindings_offset(sizes) + size

    def method_table_offset(self, sizes):
        """
        Give the offset of the method table, which starts on the next page.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset from the instance pointer.
        """
        return self.first_page_at(self.end_of_global_bindings(sizes))

    def site_caches_offset(self, sizes):
        """
        Give the offset of the site caches, which follow the method table's reserved pages.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset from the instance pointer.
        """
        page = self.constant('largestPageSize')
        return self.method_table_offset(sizes) + round_up(sizes.size_of_method_table, page)

    def site_cache_offset(self, sizes, number):
        """
        Give the offset of one site cache.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.
            number (int): The site cache's number.

        Returns:
            int: The offset from the instance pointer.
        """
        return self.site_caches_offset(sizes) + number * self.constant('sizeOfSiteCache')

    def indices_of_site_answers_offset(self, sizes):
        """
        Give the offset of the indices of site answers, which start on the next page after the site caches.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset from the instance pointer.
        """
        return self.first_page_at(self.site_cache_offset(sizes, sizes.number_of_site_caches))

    def index_of_site_answers_offset(self, sizes, number):
        """
        Give the offset of one index of a site answer.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.
            number (int): The index's number.

        Returns:
            int: The offset from the instance pointer.
        """
        start = self.indices_of_site_answers_offset(sizes)
        return start + number * self.constant('sizeOfIndexOfSiteAnswers')

    def bytes_reserved_from_instance(self, sizes):
        """
        Give the bytes of the instance area above its pointer that the program needs.

        Args:
            sizes (InstanceSizes): The sizes of the program's instance parts.

        Returns:
            int: The offset just past the last reserved page.
        """
        return self.first_page_at(self.index_of_site_answers_offset(sizes, sizes.number_of_site_caches))


def tables_for(format_version):
    """
    Give the engine tables of one image format version.

    Args:
        format_version (int): Image format version, such as 6.

    Returns:
        EngineTables: The tables, built once per version.

    Raises:
        KeyError: When no generated tables exist for the format version.
    """
    if format_version not in GENERATED_MODULES:
        raise KeyError('no engine tables exist for image format {}'.format(format_version))
    if format_version not in _TABLES:
        _TABLES[format_version] = EngineTables(format_version, GENERATED_MODULES[format_version])
    return _TABLES[format_version]
