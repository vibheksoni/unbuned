"""
Recognizers for the inline sequences that the code generator emits, as one entry point.

`Patterns` reads an image once, then answers for single operands and single
instructions: what an instance-relative operand refers to, whether a compare
and jump is a guard and of what kind, what a constant means, which property a
load or a store reaches through a checked shape, and which capture a closure
callee load reads. The recognizers live in `patterns_layout`, `patterns_guards`
and `patterns_values`, and the result records in `patterns_types`.
"""

from ..engine import InstanceSizes, tables_for
from ..sites import SiteNames
from ..x86 import Memory
from .patterns_guards import GuardContext, classify_guard
from .patterns_layout import InstanceMap, read_named_variables
from .patterns_types import InstanceSlot, canonical_register
from .patterns_values import capture_index, classify_constant, field_access

STACK_LIMIT_IN_MIRROR = 0x10
INSTANCE_REGISTER = 'r13'
CLOSURE_REGISTER = 'r8'
IDENTIFIER_MASK = (1 << 28) - 1
STATICS_NAME_PREFIX = 'v'


class Patterns(object):
    """
    The recognizers of one image, with the tables that name what they find.
    """

    def __init__(self, image, program_tables, image_text, objects=None):
        """
        Read the tables that the recognizers need from an image.

        Args:
            image (Image): The image whose instance layout and tables to read.
            program_tables (ProgramTables): The program tables of the image.
            image_text (ImageText): The string tables of the image, which name the strings, identifiers and sites.
            objects (ObjectTable|None): The object tables of the image, which name the fields of a shape, or None to leave field names out.
        """
        fixed = program_tables.fixed
        self.image = image
        self.tables = program_tables
        self.text = image_text
        self.objects = objects
        self.engine = tables_for(image.format_version)
        self.sizes = InstanceSizes(
            fixed.size_of_statics,
            fixed.number_of_string_cells,
            fixed.number_of_global_bindings,
            fixed.number_of_site_caches,
            fixed.size_of_method_table,
        )
        self.number_of_shapes = fixed.number_of_shapes
        self.global_words = program_tables.words('globalBindings') if 'globalBindings' in program_tables else ()
        self._identifiers = None
        self._site_names = None
        self._named_variables = self._read_named_variables()
        self._function_variables = self._read_function_variables()
        self.instance = InstanceMap(
            self.engine,
            self.sizes,
            {
                'string': self._string_name,
                'identifier': self._global_name,
                'site': self._site_name,
                'statics': self._statics_name,
            },
        )
        self.guards = GuardContext(
            self.engine.instance_members,
            self.engine.constant('offsetOfLoopPollPage'),
            self.number_of_shapes,
            STACK_LIMIT_IN_MIRROR,
        )

    def _read_named_variables(self):
        """
        Read the names of the statics, when the image keeps them.

        Returns:
            dict: Statics byte offset to the variable's name, empty when the image keeps no names.
        """
        if 'namedVariables' not in self.tables or not self.tables.count('namedVariables'):
            return {}
        return read_named_variables(self.tables.raw('namedVariables', 1), self._identifier_text)

    def _read_function_variables(self):
        """
        Read which function owns each statics word that a function variable occupies.

        Returns:
            dict: Statics byte offset to the FunctionID that owns the variable.
        """
        if 'functionVariables' not in self.tables or not self.tables.count('functionVariables'):
            return {}
        return {offset: function for offset, function in self.tables.records('functionVariables', '<II')}

    def _identifier_text(self, number):
        """
        Read the text of an identifier number.

        Args:
            number (int): Identifier number.

        Returns:
            str|None: The identifier's text, or None when the number names none.
        """
        if self._identifiers is None:
            self._identifiers = self.text.identifier_entries()
        if 0 <= number < len(self._identifiers):
            return self._identifiers[number].text
        return None

    def _string_name(self, number):
        """
        Read the text of a string cell.

        Args:
            number (int): String number.

        Returns:
            str|None: The string's text, or None when the number names none.
        """
        return self.text.string(number)

    def _global_name(self, number):
        """
        Read the name of a global binding, from the identifier its word holds.

        Args:
            number (int): Global binding number.

        Returns:
            str|None: The name, or None when the binding has no word.
        """
        if not 0 <= number < len(self.global_words):
            return None
        return self._identifier_text(self.global_words[number] & IDENTIFIER_MASK)

    def _site_name(self, number):
        """
        Read the property name of a site number.

        Args:
            number (int): Site number, which is the index of its site cache.

        Returns:
            str|None: The property name, or None for a site without one.
        """
        if self._site_names is None:
            self._site_names = SiteNames(self.image, self.text)
        if not 0 <= number < self._site_names.count:
            return None
        return self._site_names.name_of(number)

    def _statics_name(self, byte_offset, word):
        """
        Name a statics word, by the name the image keeps for it or by its word number.

        Args:
            byte_offset (int): Byte offset of the word from the start of the statics.
            word (int): Word number of the statics slot.

        Returns:
            str: The kept name, or `v<word>` when the image keeps none.
        """
        return self._named_variables.get(byte_offset, STATICS_NAME_PREFIX + str(word))

    def classify_memory(self, memory):
        """
        Name what an instance-relative memory operand refers to.

        Args:
            memory (Memory): A memory operand whose base is r13, with or without an index.

        Returns:
            InstanceSlot|None: The part of the instance (kind), the element index (None for an indexed operand, whose index is in the details), the name when the image keeps one, and the details; None for an operand that is not instance-relative.
        """
        if not isinstance(memory, Memory) or memory.base != INSTANCE_REGISTER:
            return None
        slot = self.instance.describe(memory.displacement)
        details = dict(slot.details)
        if slot.kind == 'statics':
            details['function'] = self._function_variables.get(details['byte_offset'])
        if memory.index is not None:
            details.update({'index': canonical_register(memory.index), 'scale': memory.scale, 'base_offset': memory.displacement})
            name = slot.name if slot.kind == 'member' else None
            return InstanceSlot(slot.kind, None, name, details)
        return InstanceSlot(slot.kind, slot.index, slot.name, details)

    def classify_guard(self, instructions, index):
        """
        Recognize the guard that a compare, a test, a jump or a poll forms at an index.

        Args:
            instructions (list): Decoded instructions of one function, in address order.
            index (int): Index of the instruction to judge.

        Returns:
            Guard|None: The guard's kind, the tested register, the fail and pass addresses, and details, or None.
        """
        return classify_guard(self.guards, instructions, index)

    def classify_constant(self, value):
        """
        Classify an integer loaded into a register.

        Args:
            value (int): The integer.

        Returns:
            JsConstant|None: The boxed value, or a raw integer, or None for no integer.
        """
        return classify_constant(value)

    def field_access(self, instructions, index):
        """
        Resolve the property that a load or a store reaches through a checked shape.

        Args:
            instructions (list): Decoded instructions of one function, in address order.
            index (int): Index of the load or the store.

        Returns:
            FieldAccess|None: The register, shape, offset, property name, whether it stores and the value register, or None.
        """
        return field_access(instructions, index, self.objects, self.number_of_shapes)

    def capture_of(self, memory, form='auto'):
        """
        Give the capture index that a closure callee load reads.

        Args:
            memory (Memory): A memory operand based on r8.
            form (str): `auto`, `full` or `slim`, which closure layout to read.

        Returns:
            int|None: The capture index, or None when the operand is not a capture slot.
        """
        if not isinstance(memory, Memory) or memory.base != CLOSURE_REGISTER or memory.index is not None:
            return None
        return capture_index(memory.displacement, form)
