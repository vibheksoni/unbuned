"""
Everything the lifter knows about one image, read once and shared.

The tables are built lazily: lifting one function only reads the tables that
function touches, and lifting a whole program reuses them.
"""

from ..architecture import ARM64, detect_architecture
from ..functions import FunctionTable
from ..modules import ModuleTable
from ..objects import ObjectTable
from ..program_tables import ProgramTables
from ..sites import SiteNames
from ..text import ImageText
from .arm64.context import configure as configure_arm64
from .leaf_stubs import LeafStubs
from .patterns import Patterns
from .stubs import StubMap


class ProgramContext(object):
    """
    The decoded tables of an image, for lifting its functions.
    """

    def __init__(self, image):
        """
        Read the tables every lift needs.

        Args:
            image (Image): The image to lift.
        """
        self.image = image
        self.code = image.code()
        self.program_tables = ProgramTables(image)
        self.text = ImageText(image)
        self.functions = FunctionTable(image, self.program_tables, self.text)
        self.architecture = detect_architecture(image.data)
        self.unit_starts = {unit.start: unit for unit in self.functions.units}
        self.cached = {}
        if self.architecture == ARM64:
            configure_arm64(self)
            return
        self.end_of_shared_code = self.functions.units[0].start if self.functions.units else len(self.code)
        self.stubs = StubMap(image, self.code, self.end_of_shared_code)
        self.sites = SiteNames(image, self.text)

    def lazy(self, name, build):
        """
        Build a table on first use and keep it.

        Args:
            name (str): Cache key.
            build (callable): Builds the table.

        Returns:
            object: The table.
        """
        if name not in self.cached:
            self.cached[name] = build()
        return self.cached[name]

    @property
    def objects(self):
        """
        The object layouts and classes.

        Returns:
            ObjectTable: The table.
        """
        return self.lazy('objects', lambda: ObjectTable(self.image, self.program_tables, self.text))

    @property
    def modules(self):
        """
        The modules of the program.

        Returns:
            ModuleTable: The table.
        """
        return self.lazy('modules', lambda: ModuleTable(self.image, self.program_tables, self.text))

    @property
    def patterns(self):
        """
        The recognizers of inline code patterns.

        Returns:
            Patterns: The recognizers.
        """
        return self.lazy('patterns', lambda: Patterns(self.image, self.program_tables, self.text, self.objects))

    @property
    def leaves(self):
        """
        The classifier of stubs the image does not list.

        Returns:
            LeafStubs: The classifier.
        """
        return self.lazy('leaves', lambda: LeafStubs(self.image, self.code, self.stubs))

    def site_name(self, distance):
        """
        Property name of a site from the distance code carries.

        Args:
            distance (int): The site distance.

        Returns:
            str: The name, or None.
        """
        try:
            number = self.sites.site_number_of_distance(distance)
        except (ValueError, IndexError):
            return None
        if number is None:
            return None
        return self.sites.name_of(number)

    def function_name(self, function_id):
        """
        Printed name of a function.

        Args:
            function_id (int): FunctionID.

        Returns:
            str: Its source name when it has one, else `f<id>`.
        """
        info = self.functions.function(function_id)
        name = info.name if info is not None else None
        if name and name.replace('_', 'a').replace('$', 'a').isalnum() and not name[0].isdigit():
            return name
        return 'f{}'.format(function_id)

    def unit_at_start(self, offset):
        """
        The unit starting at a code offset.

        Args:
            offset (int): Code offset.

        Returns:
            Unit: The unit, or None when no unit starts there.
        """
        return self.unit_starts.get(offset)
