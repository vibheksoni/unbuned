"""
The instance layout an AArch64 build uses, and the names of its words.

`runtime/AOTInstanceLayout.h` sizes the instance by the largest page of the
target: 64 KiB pages with a 16 KiB distance to the page edge on ARM64 Linux,
16 KiB pages and no distance everywhere else. The page moves the parts above
the loop poll page by `shiftAboveLoopPollPage`, which is the page size less
16 KiB, and on ARM64 without `BUN_HARDENED` the loop poll page lies right below
`offsetOfTablesAboveInstance` instead of below the prefix. The engine tables
of `bunaot.engine` hold the x86-64 values; `engine_tables_for` derives the ones
of an AArch64 target from the same formulas, and `InstanceNames` names an
instance word through them.
"""

import copy

from ..ir import Name, Raw
from ..patterns_layout import InstanceMap

KIB = 1024
MIB = 1024 * KIB
LINUX_PAGE_SIZE = 64 * KIB
LINUX_DISTANCE_TO_PAGE_EDGE = 16 * KIB
OTHER_PAGE_SIZE = 16 * KIB


def arm64_constants(constants, linux):
    """
    The instance layout constants of an AArch64 target.

    Args:
        constants (dict): The engine's x86-64 constants, by name.
        linux (bool): Whether the target is Linux, which uses 64 KiB pages.

    Returns:
        dict: The constants with the page-dependent ones recomputed.
    """
    page = LINUX_PAGE_SIZE if linux else OTHER_PAGE_SIZE
    edge = LINUX_DISTANCE_TO_PAGE_EDGE if linux else 0
    shift = page - 16 * KIB
    result = dict(constants)
    result['largestPageSize'] = page
    result['distanceToPageEdge'] = edge
    result['bytesReservedForPrefixAndPollPage'] = MIB + (page - edge if edge else 0)
    result['offsetOfStringCells'] = 384 * KIB + shift
    result['offsetOfTablesAboveInstance'] = 32 * KIB + shift
    result['offsetOfBuiltinCells'] = 128 * KIB + shift
    result['offsetOfBuiltinValues'] = 256 * KIB + shift
    result['offsetOfLoopPollPage'] = result['offsetOfTablesAboveInstance'] - page
    return result


def engine_tables_for(tables, linux):
    """
    Engine tables whose instance layout is the one of an AArch64 target.

    Args:
        tables (EngineTables): The engine tables of the image's format version.
        linux (bool): Whether the target is Linux.

    Returns:
        EngineTables: A copy with the AArch64 instance constants.
    """
    adjusted = copy.copy(tables)
    adjusted.instance_constants = arm64_constants(tables.instance_constants, linux)
    return adjusted


class InstanceNames(object):
    """
    Names of the words of an AArch64 instance.
    """

    def __init__(self, tables, patterns, sites):
        """
        Lay out the instance of one image.

        Args:
            tables (EngineTables): Engine tables with the AArch64 instance constants.
            patterns (Patterns): The image's recognizers, whose namers name strings, identifiers and statics.
            sites (SiteNames): The site names, read with the target's page layout.
        """
        self.tables = tables
        names = dict(patterns.instance.names)
        names['site'] = self.site_name
        self.sites = sites
        self.map = InstanceMap(tables, patterns.sizes, names)

    def site_name(self, number):
        """
        Property name of a site number.

        Args:
            number (int): Site number.

        Returns:
            str: The name, or None.
        """
        if not 0 <= number < self.sites.count:
            return None
        return self.sites.name_of(number)

    def constant(self, name):
        """
        One layout constant of the target.

        Args:
            name (str): The constant's name as `InstanceLayout` spells it.

        Returns:
            int: Its value.
        """
        return self.tables.constant(name)

    def slot(self, displacement):
        """
        The part of the instance a byte offset lies in.

        Args:
            displacement (int): Signed offset from the instance.

        Returns:
            InstanceSlot: Kind, element index, name and details.
        """
        return self.map.describe(displacement)

    def name(self, displacement, indexed=False):
        """
        JavaScript for the instance word at an offset.

        Args:
            displacement (int): Signed offset from the instance.
            indexed (bool): Whether a register indexes the access, so the element is not known.

        Returns:
            Node: A name for statics and global bindings, else a `$instance` expression.
        """
        slot = self.slot(displacement)
        if indexed:
            if slot.kind == 'member' and slot.name:
                return Raw('$instance.{}'.format(slot.name), pure=True)
            return Raw('$instance.{}'.format(slot.kind), pure=True)
        if slot.kind == 'statics' and slot.name:
            return Name(slot.name)
        if slot.kind == 'global_binding':
            return Name(slot.name or 'global{}'.format(slot.index))
        if slot.name:
            return Raw('$instance.{}'.format(slot.name), pure=True)
        if slot.index is not None:
            return Raw('$instance.{}[{}]'.format(slot.kind, slot.index), pure=True)
        return Raw('$instance.{}'.format(slot.kind), pure=True)
