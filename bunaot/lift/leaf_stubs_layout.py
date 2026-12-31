"""
Names for the instance offsets and runtime entries that shared stub bodies touch.

The fixed members of the instance prefix come from `runtime/AOTInstance.h` through
the generated engine tables, and the table bases follow `runtime/AOTInstanceLayout.h`
with the sizes that the program's `ProgramTables` fixed part gives. An offset that
no name covers keeps its number, spelled `instance+<hex>`, so that a body can
still be compared with another body that reads the same table.
"""

from ..engine import InstanceSizes, tables_for
from ..program_tables import ProgramTables

RUNTIME_PREFIX = 'operationAOT'
STRING_CELL_BYTES = 4
SITE_ANSWER_INDEX_BYTES = 2
SITE_CACHE_BYTES = 16
STACK_MIRROR_SPAN = 0x40
TABLE_BASES = (
    'offsetOfStringCells',
    'offsetOfBuiltinCells',
    'offsetOfBuiltinValues',
    'offsetOfSiteAnswers',
    'offsetOfKeyedValuePlaces',
    'offsetOfMissesOfPlaces',
    'offsetOfPrototypeChainFilters',
    'offsetOfCopiesWithoutFrame',
    'offsetOfTablesAboveInstance',
    'offsetOfLoopPollPage',
)


def base_name(constant):
    """
    Name a table base by dropping the `offsetOf` prefix from its constant's name.

    Args:
        constant (str): The layout constant, such as `offsetOfStringCells`.

    Returns:
        str: The table's name, such as `stringCells`.
    """
    stem = constant[len('offsetOf'):]
    return stem[:1].lower() + stem[1:]


class InstanceLayout(object):
    """
    Names of the offsets that a stub body reads from the instance, and of its runtime entries.
    """

    def __init__(self, image):
        """
        Read the layout that the image's engine and program tables give.

        Args:
            image (Image): The image whose instance layout to name.
        """
        self.tables = tables_for(image.format_version)
        fixed = ProgramTables(image).fixed
        self.sizes = InstanceSizes(
            fixed.size_of_statics,
            fixed.number_of_string_cells,
            fixed.number_of_global_bindings,
            fixed.number_of_site_caches,
            fixed.size_of_method_table,
        )
        self.members = {}
        for name, offset in self.tables.instance_members.items():
            self.members.setdefault(offset, name)
        self.bases = {}
        constants = self.tables.instance_constants
        for name in TABLE_BASES:
            self.bases.setdefault(constants[name], base_name(name))
        self.bases.setdefault(self.tables.statics_offset(self.sizes), 'statics')
        self.bases.setdefault(self.tables.global_bindings_offset(self.sizes), 'globalBindings')
        self.bases.setdefault(self.tables.method_table_offset(self.sizes), 'methodTable')
        self.bases.setdefault(self.tables.site_caches_offset(self.sizes), 'siteCaches')
        self.bases.setdefault(self.tables.indices_of_site_answers_offset(self.sizes), 'siteAnswerIndices')
        self.string_cells_end = (
            constants['offsetOfStringCells'] + self.sizes.number_of_string_cells * STRING_CELL_BYTES
        )

    def member_of(self, offset):
        """
        Name the instance offset that a stub body reads.

        Args:
            offset (int): Offset from the instance pointer.

        Returns:
            str: The engine member or table name, or `instance+<hex>` for an offset no name covers.
        """
        if offset in self.members:
            return self.members[offset]
        if offset in self.bases:
            return self.bases[offset]
        if offset in self.mirror_span():
            return 'stackMirror+{:x}'.format(offset - self.tables.instance_members['stackMirror'])
        if self.tables.instance_constants['offsetOfStringCells'] <= offset < self.string_cells_end:
            return 'stringCells+{:x}'.format(offset - self.tables.instance_constants['offsetOfStringCells'])
        sign = '+' if offset >= 0 else '-'
        return 'instance{}{:x}'.format(sign, abs(offset))

    def mirror_span(self):
        """
        Give the offsets that lie inside the stack mirror, which the engine writes as its soft and trap-aware limits.

        Returns:
            range: The offsets from the stack mirror member up to the next fixed member after it.
        """
        start = self.tables.instance_members['stackMirror']
        following = [offset for offset in self.members if offset > start]
        end = min(following) if following else start + STACK_MIRROR_SPAN
        return range(start, end)

    def runtime_name(self, index):
        """
        Name the runtime operation at a runtime table index.

        Args:
            index (int): The entry number, which is the table offset divided by eight.

        Returns:
            str: The operation name without its `operationAOT` prefix, or `runtime<index>`.
        """
        entries = self.tables.runtime_entries
        if 0 <= index < len(entries) and entries[index].startswith(RUNTIME_PREFIX):
            return entries[index][len(RUNTIME_PREFIX):]
        return 'runtime{}'.format(index)

    def constant(self, name):
        """
        Give a layout constant of the instance by name.

        Args:
            name (str): The constant's name, such as `offsetOfStringCells`.

        Returns:
            int: The constant's value.
        """
        return self.tables.instance_constants[name]
