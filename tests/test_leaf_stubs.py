import mmap
import os
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.engine import tables_for
from unbuned.bunaot.functions import FunctionTable
from unbuned.bunaot.lift.leaf_stubs import LeafStubs
from unbuned.bunaot.lift.leaf_stubs_kinds import classify_summary
from unbuned.bunaot.lift.leaf_stubs_summary import BodySummary, read_prologue
from unbuned.bunaot.lift.leaf_stubs_values import evaluate_compare, evaluate_test, immediate_value
from unbuned.bunaot.lift.leaf_stubs_walk import Walker
from unbuned.bunaot.lift.stubs import StubMap
from unbuned.bunaot.program_tables import ProgramTables
from unbuned.bunaot.text import ImageText
from unbuned.bunaot.x86 import decode

TEST_BINARY_VARIABLE = 'UNBUNED_TEST_BINARY'
DEFAULT_TEST_BINARY = 'C:/Users/win/.local/bin/claude.exe'
TRUTHINESS_CODE = bytes.fromhex('4883f80a' '7702' 'a801' 'c3')
TO_BOOLEAN_CODE = bytes.fromhex('4883f80a' '7704' '83e001' 'c3' 'c3')
STRING_CONSTANT_CODE = bytes.fromhex('458b9cbd00000600' '4585db' '7405' '4b8d3cde' 'c3' 'c3')
WRITE_BARRIER_CODE = bytes.fromhex('440fb65007' '453b5538' '7601' 'c3' 'c3')
THROW_AT_SITE_CODE = bytes.fromhex('41bb10000000' '4d8b5500' '41ff9288070000' 'c3')
MOVE_THEN_CODE = bytes.fromhex('4889d8' + 'e908000000' + 'cc' * 8 + '4883f80a' + '7702' + 'a801' + 'c3')
FOLDED_CODE = bytes.fromhex('b805000000' '83c003' 'c3')
JUMP_ON_CONSTANT_CODE = bytes.fromhex('b801000000' '83f801' '7401' 'cc' 'c3')
BAD_CODE = bytes.fromhex('0f0b' 'c3')


class FakeLayout(object):
    """
    Names for the synthetic instance offsets the tests use, as the engine layout gives them.
    """

    MEMBERS = {
        0x38: 'barrierThreshold',
        0x60000: 'stringCells',
        0x68: 'notCellMask',
        -0x18: 'builtinCells',
    }

    def member_of(self, offset):
        """
        Name a synthetic instance offset.

        Args:
            offset (int): Offset from the instance pointer.

        Returns:
            str: The member's name, or `instance+<hex>` for an offset the fake does not name.
        """
        return self.MEMBERS.get(offset, 'instance+{:x}'.format(offset))

    def runtime_name(self, index):
        """
        Name a synthetic runtime entry.

        Args:
            index (int): Runtime table entry number.

        Returns:
            str: The operation name.
        """
        return {241: 'ThrowAtSite'}.get(index, 'runtime{}'.format(index))

    def constant(self, name):
        """
        Give a synthetic layout constant.

        Args:
            name (str): The constant's name.

        Returns:
            int: The constant's value.
        """
        return {'offsetOfSiteAnswers': -0x94000}[name]


def walker_for(code):
    """
    Build a walker over synthetic code, which is shared throughout.

    Args:
        code (bytes): The machine code.

    Returns:
        Walker: A walker whose shared code is the whole buffer.
    """
    return Walker(code, len(code))


def classify_at(code, entry=0):
    """
    Classify a synthetic body the way `LeafStubs` does, without an image.

    Args:
        code (bytes): The machine code.
        entry (int): Offset of the body.

    Returns:
        LeafSemantics|None: The meaning of the body.
    """
    leaves = LeafStubs.__new__(LeafStubs)
    leaves.walker = walker_for(code)
    leaves.layout = FakeLayout()
    leaves.cache = {}
    leaves.bodies = {}
    leaves.summaries = {}
    return leaves.classify(entry)


class WalkerTests(unittest.TestCase):
    """
    The symbolic walk over synthetic bodies.
    """

    def test_constants_fold_through_moves_and_adds(self):
        """
        Constant arithmetic on registers is folded, so the return value is known.
        """
        paths = walker_for(FOLDED_CODE).paths(0)
        self.assertEqual([path.end for path in paths], ['ret'])
        self.assertEqual(paths[0].regs['rax'], immediate_value(8))

    def test_branch_on_known_flags_follows_one_side(self):
        """
        A branch whose flags are known constants is followed without a guard.
        """
        paths = walker_for(JUMP_ON_CONSTANT_CODE).paths(0)
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].guards, ())
        self.assertEqual(paths[0].end, 'ret')

    def test_ud2_ends_the_path_as_a_trap(self):
        """
        An undefined instruction ends its path as a trap, and the bytes after it are not walked.
        """
        paths = walker_for(BAD_CODE).paths(0)
        self.assertEqual([path.end for path in paths], ['trap'])

    def test_comparison_helpers_decide_known_operands(self):
        """
        Compare and test conditions decide on constants and stay open on symbols.
        """
        self.assertTrue(evaluate_compare('a', immediate_value(7), immediate_value(3), 8))
        self.assertFalse(evaluate_compare('be', immediate_value(7), immediate_value(3), 8))
        self.assertIsNone(evaluate_compare('a', ('in', 'rax'), immediate_value(3), 8))
        self.assertFalse(evaluate_test('b', ('in', 'rax'), immediate_value(1), 8))
        self.assertIsNone(evaluate_test('e', ('in', 'rax'), immediate_value(1), 8))


class PrologueTests(unittest.TestCase):
    """
    The register moves that enter a shared body.
    """

    def test_move_then_jump_is_read_as_a_prologue(self):
        """
        A move followed by a direct jump into shared code is a prologue with that target.
        """
        code = MOVE_THEN_CODE
        prologue = read_prologue(walker_for(code), 0)
        self.assertEqual(prologue.moves, (('rax', 'rbx'),))
        self.assertEqual(prologue.target, 3 + 5 + 8)
        self.assertTrue(prologue.is_move_then)


class StructuralBodyTests(unittest.TestCase):
    """
    The recognizers on synthetic bodies that have the engine's shapes.
    """

    def test_truthiness_answers_in_flags(self):
        """
        The undefined bound followed by the low bit is the ValueIsTruthy body, which answers in flags.
        """
        meaning = classify_at(TRUTHINESS_CODE)
        self.assertEqual(meaning.kind, 'value_is_truthy')
        self.assertEqual(meaning.inputs, {'value': 'rax'})
        self.assertEqual(meaning.result, 'flags')
        self.assertEqual(meaning.details['boundary'], 0xa)

    def test_to_boolean_answers_in_the_result_register(self):
        """
        The undefined bound followed by an and with one is the ToBoolean body, which answers in rax.
        """
        meaning = classify_at(TO_BOOLEAN_CODE)
        self.assertEqual(meaning.kind, 'to_boolean')
        self.assertEqual(meaning.inputs, {'value': 'rax'})
        self.assertEqual(meaning.result, 'rax')

    def test_string_constant_loads_from_the_string_cells(self):
        """
        A load of the string cell indexed by the number, then a cage reference, is a string constant.
        """
        meaning = classify_at(STRING_CONSTANT_CODE)
        self.assertEqual(meaning.kind, 'string_constant')
        self.assertEqual(meaning.inputs, {'number': 'rdi'})
        self.assertEqual(meaning.result, 'rdi')

    def test_write_barrier_compares_the_owner_cell_state(self):
        """
        The owner's cell state byte compared with the barrier threshold is the write barrier.
        """
        meaning = classify_at(WRITE_BARRIER_CODE)
        self.assertEqual(meaning.kind, 'write_barrier')
        self.assertEqual(meaning.inputs, {'object': 'rax'})
        self.assertIsNone(meaning.result)

    def test_throw_at_site_reads_the_site_from_r11(self):
        """
        A runtime call to ThrowAtSite carries the site number that the entry put in r11d.
        """
        meaning = classify_at(THROW_AT_SITE_CODE)
        self.assertEqual(meaning.kind, 'throw_at_site')
        self.assertEqual(meaning.details['site'], 0x10)

    def test_move_then_translates_operands_to_the_entry_registers(self):
        """
        A move into the body's operand register reports the source register at the entry.
        """
        leaves = LeafStubs.__new__(LeafStubs)
        leaves.walker = walker_for(MOVE_THEN_CODE)
        leaves.layout = FakeLayout()
        leaves.cache = {}
        leaves.bodies = {}
        leaves.summaries = {}
        meaning = leaves.classify(0)
        self.assertEqual(meaning.kind, 'move_then')
        self.assertEqual(meaning.inputs, {'value': 'rbx'})
        self.assertEqual(meaning.result, 'flags')
        self.assertEqual(meaning.details['target'], 16)
        self.assertEqual(meaning.details['body'].kind, 'value_is_truthy')

    def test_unrecognized_body_is_none(self):
        """
        A body with no runtime call and no known shape is not named.
        """
        self.assertIsNone(classify_at(BAD_CODE))

    def test_summary_collects_no_operations_for_plain_bodies(self):
        """
        A body without runtime calls has an empty operation list.
        """
        summary = BodySummary(walker_for(TRUTHINESS_CODE), FakeLayout(), 0)
        self.assertEqual(summary.operations, ())
        self.assertEqual(classify_summary(summary).kind, 'value_is_truthy')


class CoverageTests(unittest.TestCase):
    """
    Counting calls by the kind of their target.
    """

    def test_coverage_sums_calls_by_kind(self):
        """
        Calls to entries of one kind add up, and entries no recognizer names are unclassified.
        """
        leaves = LeafStubs.__new__(LeafStubs)
        leaves.walker = walker_for(TRUTHINESS_CODE + STRING_CONSTANT_CODE + BAD_CODE)
        leaves.layout = FakeLayout()
        leaves.cache = {}
        leaves.bodies = {}
        leaves.summaries = {}
        length = len(TRUTHINESS_CODE)
        totals = leaves.coverage({0: 5, length: 3, length + len(STRING_CONSTANT_CODE): 2})
        self.assertEqual(totals.get('value_is_truthy'), 5)
        self.assertEqual(totals.get('string_constant'), 3)
        self.assertEqual(totals.get('unclassified'), 2)


class StringTextTests(unittest.TestCase):
    """
    Resolving a string constant number to the image's text.
    """

    class FakeText(object):
        """
        A reader of string words that records the word it was asked for.
        """

        placed_hashes = ()

        def __init__(self, words):
            """
            Hold the constant words.

            Args:
                words (tuple): Words of the StringConstants section.
            """
            self.constant_words = words
            self.asked = []

        def view(self, word):
            """
            Read the text of a word.

            Args:
                word (int): The string word.

            Returns:
                str: The word spelled out, so the test can see which word was used.
            """
            self.asked.append(word)
            return 'word{:x}'.format(word)

    def test_unplaced_constant_uses_its_own_word(self):
        """
        A constant past the placed ones reads the word the StringConstants section holds at its number.
        """
        leaves = LeafStubs.__new__(LeafStubs)
        text = self.FakeText((0x1234, 0x5678))
        self.assertEqual(leaves.string_constant_text(1, text), 'word5678')

    def test_out_of_range_constant_has_no_text(self):
        """
        A number past the constants has no text.
        """
        leaves = LeafStubs.__new__(LeafStubs)
        self.assertIsNone(leaves.string_constant_text(5, self.FakeText((0x1234,))))


@unittest.skipUnless(os.path.exists(os.environ.get(TEST_BINARY_VARIABLE, DEFAULT_TEST_BINARY)), 'claude.exe is not present')
class RealBinaryLeafTests(unittest.TestCase):
    """
    The classifier on the shared stubs of a real Bun ahead-of-time executable.
    """

    @classmethod
    def setUpClass(cls):
        """
        Open the image of the test binary and prepare the classifier.
        """
        path = os.environ.get(TEST_BINARY_VARIABLE, DEFAULT_TEST_BINARY)
        cls.handle = open(path, 'rb')
        cls.data = mmap.mmap(cls.handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        cls.image = bunaot.Image(cls.data, location.offset)
        tables = ProgramTables(cls.image)
        cls.text = ImageText(cls.image)
        functions = FunctionTable(cls.image, tables, cls.text)
        cls.code = cls.image.code()
        cls.stubs = StubMap(cls.image, cls.code, functions.units[0].start)
        cls.functions = functions
        cls.leaves = LeafStubs(cls.image, cls.code, cls.stubs)

    @classmethod
    def tearDownClass(cls):
        """
        Release the mapping and the file of the test binary.
        """
        cls.data.close()
        cls.handle.close()

    def test_engine_tables_match_the_image_format(self):
        """
        The image is format 6, for which the engine tables exist.
        """
        self.assertEqual(self.image.format_version, 6)
        self.assertIsNotNone(tables_for(6))

    def test_known_shared_entries_have_their_meaning(self):
        """
        The entries whose machine code is known from the engine name the kinds the engine generates.
        """
        self.assertEqual(self.leaves.classify(0x2775c).kind, 'string_constant')
        self.assertEqual(self.leaves.classify(0x2bd9a).kind, 'value_is_truthy')
        self.assertEqual(self.leaves.classify(0x2b78f).kind, 'to_boolean')
        self.assertEqual(self.leaves.classify(0x509e).kind, 'write_barrier')
        self.assertEqual(self.leaves.classify(0x45e9).kind, 'poll_at_prologue')
        throw = self.leaves.classify(0x151bb0)
        self.assertEqual(throw.kind, 'throw_at_site')
        self.assertEqual(throw.details['site'], 0x441c0)
        get = self.leaves.classify(0xada32)
        self.assertEqual(get.kind, 'get_by_id')
        self.assertEqual(get.inputs, {'object': 'rdx', 'site': 'rdi'})
        self.assertEqual(get.result, 'rax')

    def test_string_constant_numbers_resolve_to_program_text(self):
        """
        String constant numbers that compiled code loads resolve to the text the program uses.
        """
        self.assertEqual(self.leaves.string_constant_text(137454, self.text), 'settings_policy_helpers_per_os')
        self.assertEqual(self.leaves.string_constant_text(1029, self.text), '.defaultSettings')

    def test_hot_shared_entries_are_mostly_classified(self):
        """
        Most calls to the hottest shared entries of a sampled stretch of code go to classified entries.
        """
        counts = {}
        for unit in self.functions.units[::600]:
            offset = unit.start
            while offset < unit.end:
                try:
                    instruction = decode(self.code, offset, offset)
                except Exception:
                    break
                if instruction.is_call and instruction.target is not None and self.stubs.is_shared(instruction.target):
                    counts[instruction.target] = counts.get(instruction.target, 0) + 1
                offset += instruction.size
        totals = self.leaves.coverage(counts)
        classified = sum(calls for kind, calls in totals.items() if kind != 'unclassified')
        self.assertGreater(classified, 0.9 * sum(counts.values()))
