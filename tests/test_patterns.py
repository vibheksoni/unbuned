"""
Recognizers of the inline sequences of compiled code: operands, guards, constants, field accesses and closure captures.

The synthetic checks encode the instructions by hand and decode them with the real decoder. The binary checks read a sample of the user's Claude Code executable and run only when it is installed.
"""

import mmap
import time
import unittest
from pathlib import Path

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.engine import InstanceSizes, tables_for
from unbuned.bunaot.errors import ImageError
from unbuned.bunaot.functions import FunctionTable
from unbuned.bunaot.lift.patterns import Patterns
from unbuned.bunaot.lift.patterns_guards import GuardContext, classify_guard, flags_taken, intervals_of
from unbuned.bunaot.lift.patterns_layout import InstanceMap, read_named_variables
from unbuned.bunaot.lift.patterns_types import canonical_register
from unbuned.bunaot.lift.patterns_values import (
    capture_index,
    classify_constant,
    field_access,
    shape_of_word,
)
from unbuned.bunaot.objects import ObjectTable
from unbuned.bunaot.program_tables import ProgramTables
from unbuned.bunaot.x86 import DecodeError, Memory, decode

CLAUDE_EXECUTABLE = Path.home() / '.local' / 'bin' / 'claude.exe'
ENGINE = tables_for(6)
SIZES = InstanceSizes(0x1000, 5, 3, 4, 0x4000)
NUMBER_OF_SHAPES = 72906
POLL_OFFSET = -0x100000
CALLEE = 0x1000


def assemble(hex_text, address=0):
    """
    Decode a hex dump into instructions, the way the real decoder reads code.

    Args:
        hex_text (str): Space-separated hex bytes of consecutive instructions.
        address (int): Address of the first byte.

    Returns:
        list: The decoded instructions, in order.
    """
    code = bytes.fromhex(hex_text.replace(' ', ''))
    instructions = []
    offset = 0
    while offset < len(code):
        instruction = decode(code, offset, address + offset)
        instructions.append(instruction)
        offset += instruction.size
    return instructions


def context_with(number_of_shapes=NUMBER_OF_SHAPES):
    """
    Build the guard context of an image with the engine's instance members.

    Args:
        number_of_shapes (int): Shapes the image has.

    Returns:
        GuardContext: The context for the recognizers.
    """
    return GuardContext(ENGINE.instance_members, ENGINE.constant('offsetOfLoopPollPage'), number_of_shapes, 0x10)


def synthetic_map(names=None):
    """
    Lay out the instance of a small synthetic image.

    Args:
        names (dict|None): Name callables for string, identifier, site and statics elements.

    Returns:
        InstanceMap: The instance layout.
    """
    if names is None:
        names = {
            'string': lambda number: 's{}'.format(number),
            'identifier': lambda number: 'g{}'.format(number),
            'site': lambda number: 'site{}'.format(number),
            'statics': lambda offset, word: 'v{}'.format(word),
        }
    return InstanceMap(ENGINE, SIZES, names)


class CanonicalRegisterTest(unittest.TestCase):
    """
    Sub-register names fold onto their 64-bit register.
    """

    def test_families_and_numbered_registers_fold(self):
        """
        Every sub-register of a family and the numbered r8 to r15 forms name the 64-bit register.
        """
        self.assertEqual(canonical_register('eax'), 'rax')
        self.assertEqual(canonical_register('al'), 'rax')
        self.assertEqual(canonical_register('sil'), 'rsi')
        self.assertEqual(canonical_register('r8d'), 'r8')
        self.assertEqual(canonical_register('r15b'), 'r15')
        self.assertEqual(canonical_register('rdi'), 'rdi')
        self.assertIsNone(canonical_register(None))


class FlagModelTest(unittest.TestCase):
    """
    The flag model decides the jumps that the guards read.
    """

    def test_equality_and_ordering_follow_the_flags(self):
        """
        Equal and unequal compares, and unsigned and signed orderings, take the jumps that the flags of x86 give them.
        """
        self.assertTrue(flags_taken('cmp', 'e', 5, 5, 64))
        self.assertFalse(flags_taken('cmp', 'ne', 5, 5, 64))
        self.assertTrue(flags_taken('cmp', 'b', 1, 2, 64))
        self.assertFalse(flags_taken('cmp', 'b', 0xFF, 2, 64))
        self.assertTrue(flags_taken('cmp', 'l', 0xFF, 2, 8))
        self.assertFalse(flags_taken('cmp', 'l', 0x7F, 0x40, 8))
        self.assertTrue(flags_taken('test', 'e', 0xFFFE000000000000, 0x0000000000000001, 64))
        self.assertTrue(flags_taken('test', 'ne', 0x10, 0x30, 64))

    def test_intervals_spell_the_sets(self):
        """
        Byte sets come out as the closed intervals they cover.
        """
        self.assertEqual(intervals_of({0, 1, 2, 9, 10, 255}), [(0, 2), (9, 10), (255, 255)])
        self.assertEqual(intervals_of(set()), [])


class InstanceLayoutTest(unittest.TestCase):
    """
    Instance-relative offsets are named by the part they lie in.
    """

    def setUp(self):
        """
        Build the synthetic instance layout for every test.
        """
        self.map = synthetic_map()

    def test_fixed_members_are_named_by_their_offsets(self):
        """
        The number tag, the not-cell mask, the barrier threshold and the stack limit word are named.
        """
        self.assertEqual(self.map.describe(0x60).name, 'numberTag')
        self.assertEqual(self.map.describe(0x68).name, 'notCellMask')
        self.assertEqual(self.map.describe(0x38).name, 'barrierThreshold')
        stack_limit = self.map.describe(0x28)
        self.assertEqual((stack_limit.name, stack_limit.details['member_offset']), ('stackMirror', 0x10))
        self.assertEqual(self.map.describe(-0x8).name, 'emptyString')

    def test_poll_page_and_statics_words_are_named(self):
        """
        The poll page is at the engine's offset, and a statics word takes its word number as its name.
        """
        self.assertEqual(self.map.describe(POLL_OFFSET).kind, 'poll_page')
        statics = self.map.describe(self.map.statics_base + 24)
        self.assertEqual((statics.kind, statics.index, statics.name), ('statics', 3, 'v3'))
        self.assertEqual(statics.details['byte_offset'], 24)

    def test_string_cells_and_global_bindings_take_their_numbers(self):
        """
        A string cell is numbered from its offset, and a global binding reports the field its offset reaches.
        """
        string_cell = self.map.describe(ENGINE.constant('offsetOfStringCells') + 4 * 2)
        self.assertEqual((string_cell.kind, string_cell.index, string_cell.name), ('string_cell', 2, 's2'))
        binding = self.map.describe(ENGINE.global_bindings_offset(SIZES) + 24 * 1 + 16)
        self.assertEqual((binding.kind, binding.index, binding.name), ('global_binding', 1, 'g1'))
        self.assertEqual(binding.details['field'], 'location')

    def test_site_caches_and_builtin_cells_take_their_numbers(self):
        """
        Site caches are numbered in order, and builtin cells by their slot.
        """
        site = self.map.describe(ENGINE.site_caches_offset(SIZES) + 16 * 3)
        self.assertEqual((site.kind, site.index, site.name), ('site_cache', 3, 'site3'))
        builtin = self.map.describe(ENGINE.constant('offsetOfBuiltinCells') + 8 * 7)
        self.assertEqual((builtin.kind, builtin.index), ('builtin_cells', 7))

    def test_cards_and_unknown_parts_are_reported(self):
        """
        A card covers 256 bytes of statics, and an offset in no part is reported as an instance part.
        """
        card = self.map.describe(ENGINE.cards_offset(SIZES) + 2)
        self.assertEqual((card.kind, card.index, card.details['statics_bytes']), ('cards', 2, 512))
        self.assertEqual(self.map.describe(0x32A8).kind, 'instance_part')


class ConstantTest(unittest.TestCase):
    """
    Integers in registers are read as the boxed values of the engine's encoding, or as raw integers.
    """

    def test_small_tags_map_to_their_values(self):
        """
        The tags 2, 6, 7 and 10 are null, false, true and undefined.
        """
        self.assertEqual(classify_constant(2).kind, 'null')
        self.assertEqual(classify_constant(6).value, False)
        self.assertEqual(classify_constant(7).value, True)
        self.assertEqual(classify_constant(10).kind, 'undefined')

    def test_int32_and_double_boxes_decode(self):
        """
        An int32 box carries the tag 0xfffe on top, and a double is offset by 2^49.
        """
        self.assertEqual(classify_constant(0xFFFE000000000005).value, 5)
        self.assertEqual(classify_constant(0xFFFE0000FFFFFFFE).value, -2)
        self.assertEqual(classify_constant((1 << 49) + 0x3FF8000000000000).value, 1.5)
        self.assertEqual(classify_constant(0x12345).kind, 'raw')
        self.assertEqual(classify_constant(0x12345).value, 0x12345)
        self.assertIsNone(classify_constant(None))


class ShapeWordTest(unittest.TestCase):
    """
    Shape words are the negated shape numbers, compared with or without the mark bit.
    """

    def test_negated_words_give_their_shapes(self):
        """
        The unmarked and marked forms of a shape word give the same shape number.
        """
        self.assertEqual(shape_of_word(0xFFFFA8CA), 0x5736)
        self.assertEqual(shape_of_word(0xFF7FA8CA), 0x5736)


class MemoryOperandTest(unittest.TestCase):
    """
    Instance-relative and closure operands are classified from the decoded operand.
    """

    def setUp(self):
        """
        Build the recognizers over a synthetic image with no program tables.
        """
        self.patterns = Patterns.__new__(Patterns)
        self.patterns.instance = synthetic_map()
        self.patterns._function_variables = {24: 77}
        self.patterns.guards = context_with()
        self.patterns.number_of_shapes = NUMBER_OF_SHAPES
        self.patterns.objects = None

    def test_r13_operands_are_named_and_others_are_refused(self):
        """
        Memory operands based on r13 are classified, and operands on other bases are not.
        """
        self.assertEqual(self.patterns.classify_memory(Memory('r13', None, 1, 0x60, 8)).name, 'numberTag')
        self.assertIsNone(self.patterns.classify_memory(Memory('rbx', None, 1, 0x60, 8)))
        statics = self.patterns.classify_memory(Memory('r13', None, 1, self.patterns.instance.statics_base + 24, 8))
        self.assertEqual((statics.kind, statics.name, statics.details['function']), ('statics', 'v3', 77))

    def test_indexed_operands_keep_their_index(self):
        """
        An indexed operand reports the index register and its scale, and no element number.
        """
        slot = self.patterns.classify_memory(Memory('r13', 'rax', 8, ENGINE.constant('offsetOfSiteAnswers') + 8, 8))
        self.assertIsNone(slot.index)
        self.assertEqual((slot.details['index'], slot.details['scale']), ('rax', 8))

    def test_closure_captures_read_both_layouts(self):
        """
        A full closure keeps its captures from 40 on and a slim closure from 16 on.
        """
        self.assertEqual(capture_index(0x28), 0)
        self.assertEqual(capture_index(0x30), 1)
        self.assertEqual(capture_index(0x10), 0)
        self.assertEqual(capture_index(0x30, 'slim'), 4)
        self.assertEqual(capture_index(0x20), 2)
        self.assertIsNone(capture_index(0x20, 'full'))
        self.assertIsNone(capture_index(0x29))
        self.assertEqual(self.patterns.capture_of(Memory('r8', None, 1, 0x28, 8)), 0)
        self.assertIsNone(self.patterns.capture_of(Memory('rdi', None, 1, 0x28, 8)))


class GuardTest(unittest.TestCase):
    """
    Each guard kind is recognized from its real encoding, with the pass and fail paths its flags give.
    """

    def guard(self, hex_text, index=None, number_of_shapes=NUMBER_OF_SHAPES):
        """
        Recognize the guard in a hex dump, at the index given or at the first instruction.

        Args:
            hex_text (str): Hex bytes of the instructions.
            index (int|None): Index of the instruction to judge, or None for the first.
            number_of_shapes (int): Shapes the image has.

        Returns:
            Guard|None: The guard found there.
        """
        instructions = assemble(hex_text, CALLEE)
        return classify_guard(context_with(number_of_shapes), instructions, 0 if index is None else index)

    def test_cell_check_passes_on_the_jump_when_taken_by_equal(self):
        """
        A `test` against the not-cell mask with `je` passes on the jump, and with `jne` the fall-through passes.
        """
        jump_when_cell = self.guard('49 85 7D 68 74 10')
        self.assertEqual(jump_when_cell.kind, 'is_cell')
        self.assertEqual(jump_when_cell.register, 'rdi')
        self.assertEqual(jump_when_cell.pass_target, CALLEE + 6 + 0x10)
        jump_when_other = self.guard('49 85 7D 68 75 10')
        self.assertEqual(jump_when_other.pass_target, CALLEE + 6)
        self.assertEqual(jump_when_other.fail_target, CALLEE + 6 + 0x10)

    def test_int32_and_number_checks(self):
        """
        An unsigned compare against the number tag is the int32 check, and a test against it is the number check.
        """
        int32 = self.guard('49 3B 55 60 72 10')
        self.assertEqual((int32.kind, int32.register), ('is_int32', 'rdx'))
        self.assertEqual(int32.pass_target, CALLEE + 4 + 2)
        number = self.guard('49 85 55 60 75 10')
        self.assertEqual((number.kind, number.register), ('is_number', 'rdx'))
        self.assertEqual(number.pass_target, CALLEE + 4 + 0x10 + 2)

    def test_shape_guard_names_its_shape_and_fails_when_unequal(self):
        """
        A dword shape compare against an unmarked shape word is the shape of the object, and `jne` is the failure path.
        """
        guard = self.guard('81 7B 0C CA A8 FF FF 75 10')
        self.assertEqual(guard.kind, 'shape_is')
        self.assertEqual(guard.register, 'rbx')
        self.assertEqual(guard.details['shape'], 0x5736)
        self.assertEqual(guard.fail_target, CALLEE + 7 + 2 + 0x10)
        self.assertEqual(guard.pass_target, CALLEE + 7 + 2)

    def test_shape_outside_the_image_is_not_a_shape_guard(self):
        """
        A shape word whose shape lies past the image's shapes is not a shape guard.
        """
        self.assertIsNone(self.guard('81 7B 0C CA A8 FF FF 75 10', number_of_shapes=100))

    def test_type_byte_range_reports_its_fall_through_as_the_pass(self):
        """
        A cell type compared with `je` leaves the other types on the fall-through, and the matching type on the jump.
        """
        guard = self.guard('80 7F 05 02 74 10')
        self.assertEqual(guard.kind, 'type_range')
        self.assertEqual(guard.register, 'rdi')
        self.assertEqual(guard.details['fallthrough'], [(0, 1), (3, 255)])
        self.assertEqual(guard.fail_target, CALLEE + 4 + 2 + 0x10)
        self.assertEqual(guard.pass_target, CALLEE + 4 + 2)

    def test_shape_high_byte_marks_a_slim_closure_word(self):
        """
        The top byte of a shape word compared with `jge` against 0x40 is the slim closure marker.
        """
        guard = self.guard('41 80 78 0F 40 7D 10')
        self.assertEqual(guard.kind, 'type_range')
        self.assertEqual(guard.details['word'], 'shape_high_byte')
        self.assertEqual(guard.details['taken'], [(0x40, 0x7F)])
        self.assertEqual(guard.details['meaning'], 'slim_closure_word')

    def test_undefined_compare_and_truthy_split(self):
        """
        Comparing a register with undefined is `is_undefined`, and the `jbe` against 10 is the truthy split.
        """
        undefined = self.guard('48 83 F8 0A 74 10')
        self.assertEqual((undefined.kind, undefined.register), ('is_undefined', 'rax'))
        truthy = self.guard('48 83 F8 0A 76 10')
        self.assertEqual((truthy.kind, truthy.register, truthy.details['of']), ('truthy', 'rax', 'small_value'))
        self.assertEqual(truthy.pass_target, CALLEE + 4 + 2 + 0x10)

    def test_stack_limit_fails_on_the_jump_when_below(self):
        """
        A stack check compares rsp with the limit word and `jb` is its failure path.
        """
        guard = self.guard('49 3B 65 28 72 10')
        self.assertEqual((guard.kind, guard.register), ('stack_limit', 'rsp'))
        self.assertEqual(guard.fail_target, CALLEE + 4 + 2 + 0x10)
        self.assertEqual(guard.pass_target, CALLEE + 4 + 2)

    def test_barrier_names_the_cell_whose_state_byte_was_loaded(self):
        """
        A barrier is the threshold compare, and its owner is the cell that the state byte was loaded from.
        """
        guard = self.guard('0F B6 43 07 41 39 45 38 73 10', index=1)
        self.assertEqual((guard.kind, guard.register), ('barrier', 'rbx'))
        self.assertEqual(guard.fail_target, CALLEE + 4 + 4 + 2 + 0x10)
        self.assertEqual(guard.pass_target, CALLEE + 4 + 4 + 2)

    def test_undefined_or_null_mask_test_with_the_register_form(self):
        """
        A test of a value against the undefined-or-null mask in the instance is the undefined-or-null check.
        """
        guard = self.guard('49 85 75 D8 74 10')
        self.assertEqual((guard.kind, guard.register), ('is_undefined_or_null', 'rsi'))

    def test_poll_has_no_branch_and_no_targets(self):
        """
        An access to the loop poll page is a poll, with no targets.
        """
        guard = self.guard('41 85 85 00 00 F0 FF')
        self.assertEqual(guard.kind, 'poll')
        self.assertIsNone(guard.pass_target)
        self.assertIsNone(guard.fail_target)

    def test_unknown_pairs_are_not_guards(self):
        """
        A compare of two registers with a jump is not one of the recognized guards.
        """
        self.assertIsNone(self.guard('48 39 D1 72 10'))


class FieldAccessTest(unittest.TestCase):
    """
    Loads and stores that reach an object through a shape guard resolve to its property.
    """

    class Objects(object):
        """
        A stand-in for the object tables, naming the one offset of one shape.
        """

        def field_name(self, shape, offset, out_of_line=False):
            """
            Name the offset of the stand-in shape.

            Args:
                shape (int): Shape number.
                offset (int): Offset of the field.
                out_of_line (bool): Whether the offset is in the extension.

            Returns:
                str|None: The property name for the offset of the shape 0x5736, or None.
            """
            if shape == 0x5736 and offset == 0x18 and not out_of_line:
                return 'settings'
            return None

    def test_load_after_shape_guard_resolves_the_name(self):
        """
        A load of a field after the shape guard on its object names the field, and the destination is its value register.
        """
        instructions = assemble('81 7B 0C CA A8 FF FF 75 10 48 8B 4B 18', CALLEE)
        access = field_access(instructions, 2, self.Objects(), NUMBER_OF_SHAPES)
        self.assertEqual((access.register, access.shape, access.offset), ('rbx', 0x5736, 0x18))
        self.assertEqual((access.name, access.is_store, access.value_register), ('settings', False, 'rcx'))

    def test_store_after_shape_guard_names_the_field_and_its_source(self):
        """
        A store into a guarded field names the field, and its source register is the value register.
        """
        instructions = assemble('81 7B 0C CA A8 FF FF 75 10 48 89 4B 18', CALLEE)
        access = field_access(instructions, 2, self.Objects(), NUMBER_OF_SHAPES)
        self.assertTrue(access.is_store)
        self.assertEqual((access.name, access.value_register), ('settings', 'rcx'))

    def test_access_without_a_guard_is_not_resolved(self):
        """
        A field access with no shape guard before it resolves to nothing.
        """
        instructions = assemble('48 8B 48 18', CALLEE)
        self.assertIsNone(field_access(instructions, 0, self.Objects(), NUMBER_OF_SHAPES))

    def test_without_objects_the_shape_and_offset_are_still_reported(self):
        """
        With no object tables, the access is reported with its shape and offset and no name.
        """
        instructions = assemble('81 7B 0C CA A8 FF FF 75 10 48 8B 4B 18', CALLEE)
        access = field_access(instructions, 2, None, NUMBER_OF_SHAPES)
        self.assertEqual((access.shape, access.offset, access.name), (0x5736, 0x18, None))


class NamedVariablesTest(unittest.TestCase):
    """
    The `namedVariables` stream gives names to the statics of each module.
    """

    def test_names_come_out_at_their_byte_offsets(self):
        """
        Two variables of one module give their names at the byte offsets their places name.
        """
        raw = bytes([0x00, 0x02, 0x01, 0x0C, 0x01, 0x08, 0x01, 0x00, 0x01])
        names = read_named_variables(raw, lambda number: 'name{}'.format(number))
        self.assertEqual(names, {12: 'name1', 20: 'name2'})

    def test_truncated_stream_is_refused(self):
        """
        A stream that ends inside a variable is refused as an image error.
        """
        with self.assertRaises(ImageError):
            read_named_variables(bytes([0x00, 0x02, 0x01]), lambda number: None)


@unittest.skipUnless(CLAUDE_EXECUTABLE.exists(), 'claude.exe is not installed')
class ClaudeBinaryPatternsTest(unittest.TestCase):
    """
    The recognizers over a sample of functions of the user's Claude Code executable.
    """

    @classmethod
    def setUpClass(cls):
        """
        Open the image of the executable and build the recognizers once.
        """
        handle = open(CLAUDE_EXECUTABLE, 'rb')
        cls.handle = handle
        cls.data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        image = bunaot.Image(cls.data, location.offset)
        tables = ProgramTables(image)
        text = bunaot.ImageText(image)
        objects = ObjectTable(image, tables, text)
        cls.patterns = Patterns(image, tables, text, objects=objects)
        cls.code = image.code()
        cls.units = FunctionTable(image, tables, text).units

    @classmethod
    def tearDownClass(cls):
        """
        Release the image of the executable.
        """
        cls.data.close()
        cls.handle.close()

    def sample(self, count):
        """
        Decode the instructions of evenly spaced functions.

        Args:
            count (int): Number of functions to take.

        Returns:
            list: One list of decoded instructions per function.
        """
        step = max(1, len(self.units) // count)
        functions = []
        for unit in self.units[::step][:count]:
            instructions = []
            offset = unit.start
            while offset < unit.end:
                try:
                    instruction = decode(self.code, offset, offset)
                except DecodeError:
                    break
                instructions.append(instruction)
                offset += instruction.size
            functions.append(instructions)
        return functions

    def test_every_instance_operand_is_classified_and_guards_are_found(self):
        """
        Every r13-relative operand of a sample of functions is named, and the sample holds every guard kind the recognizers report.
        """
        started = time.time()
        kinds = set()
        operands = 0
        for instructions in self.sample(400):
            for index, instruction in enumerate(instructions):
                for operand in instruction.operands:
                    if isinstance(operand, Memory) and operand.base == 'r13':
                        operands += 1
                        self.assertIsNotNone(self.patterns.classify_memory(operand), instruction.text())
                if instruction.is_conditional_jump:
                    guard = self.patterns.classify_guard(instructions, index)
                    if guard is not None:
                        kinds.add(guard.kind)
        self.assertGreater(operands, 1000)
        self.assertTrue({'is_cell', 'shape_is', 'type_range', 'stack_limit', 'barrier'} <= kinds, kinds)
        self.assertLess(time.time() - started, 30)

    def test_shape_guards_resolve_real_property_names(self):
        """
        Field accesses after shape guards resolve to property names of the program.
        """
        names = set()
        for instructions in self.sample(400):
            for index in range(len(instructions)):
                access = self.patterns.field_access(instructions, index)
                if access is not None and access.name:
                    names.add(access.name)
        self.assertGreater(len(names), 50)

    def test_the_statics_and_global_bindings_name_themselves(self):
        """
        A statics word is named `v<n>` and a global binding takes the name of its identifier.
        """
        statics = self.patterns.instance.describe(self.patterns.instance.statics_base)
        self.assertEqual((statics.kind, statics.name), ('statics', 'v0'))
        binding = self.patterns.instance.describe(ENGINE.global_bindings_offset(self.patterns.sizes))
        self.assertEqual(binding.kind, 'global_binding')
        self.assertIsNotNone(binding.name)


if __name__ == '__main__':
    unittest.main()
