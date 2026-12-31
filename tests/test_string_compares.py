import mmap
import os
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.lift.conditions import condition_of
from unbuned.bunaot.lift.ir import Block, Name
from unbuned.bunaot.lift.state import MachineState
from unbuned.bunaot.lift.string_compares import (
    Contract,
    StringCompares,
    pack_text,
    resolve_contract,
    unpack_text,
)
from unbuned.bunaot.text import ImageText

TEST_BINARY_VARIABLE = 'UNBUNED_TEST_BINARY'
DEFAULT_TEST_BINARY = 'C:/Users/win/.local/bin/claude.exe'
VALUES_CODE = bytes.fromhex('4839f0' '7402' 'c3' 'c3')
STRINGS_CODE = bytes.fromhex('4939f9' '7402' 'c3' 'c3')
LITERAL_CODE = bytes.fromhex('4d854d68' '7404' 'c3' '837f0404' '7402' 'c3' '4439d6' 'c3')
CHARACTERS_CODE = bytes.fromhex('4d854d68' '7404' 'c3' '837f0409' '7402' 'c3' '4189fa' 'c3')
UNKNOWN_CODE = bytes.fromhex('90' '90' 'c3')
RECORDING_PLACE = 0x3fd6f
RECORDING = 'recording'
TRUE_WORD = 0x65757274
IN_FORCE_WORD = 0x6563726f665f6e69
LITERAL_ENTRY = 0x110290
CHARACTERS_ENTRY = 0x10cb3e
VALUES_ENTRY = 0x2d2cf
STRINGS_ENTRY = 0x107232
DISTINCT_ENTRY = 0x106e97
LATE_LITERAL_ENTRY = 0x110293
KEY_LITERAL_ENTRY = 0x1102a8


class FakeState(object):
    """
    Register values of a call site for the comparison tests.
    """

    def __init__(self, registers):
        """
        Hold the register values of the fake call site.

        Args:
            registers (dict): Register name to tracked value.
        """
        self.registers = registers

    def get(self, name):
        """
        Read a register of the fake call site.

        Args:
            name (str): Register name.

        Returns:
            object: The tracked value.
        """
        return self.registers[name]


class PackingTests(unittest.TestCase):
    """
    The packed form of short texts that the comparison stubs take in a register.
    """

    def test_every_length_round_trips(self):
        """
        Each text of one to eight characters packs and unpacks to itself.
        """
        texts = ['a', 'ab', 'abc', 'abcd', 'abcde', 'abcdef', 'abcdefg', 'abcdefgh']
        for length, text in enumerate(texts, start=1):
            with self.subTest(length=length):
                self.assertEqual(unpack_text(pack_text(text), length), text)

    def test_seven_characters_repeat_the_fourth_at_byte_four(self):
        """
        The packing of seven characters repeats the fourth one at byte four.
        """
        word = pack_text('abcdefg')
        self.assertEqual(word & 0xFF, ord('a'))
        self.assertEqual((word >> 24) & 0xFF, ord('d'))
        self.assertEqual((word >> 32) & 0xFF, ord('d'))
        self.assertEqual((word >> 40) & 0xFF, ord('e'))

    def test_known_register_values_unpack(self):
        """
        The words that the lifted code loads for `true` and `in_force` unpack to those texts.
        """
        self.assertEqual(unpack_text(TRUE_WORD, 4), 'true')
        self.assertEqual(unpack_text(IN_FORCE_WORD, 8), 'in_force')

    def test_bits_beyond_the_length_reject_the_text(self):
        """
        A word with a byte beyond the compared length is not the packing of any text of that length.
        """
        self.assertIsNone(unpack_text(TRUE_WORD, 3))
        self.assertIsNone(unpack_text(pack_text('abcdefg') ^ (1 << 32), 7))

    def test_narrow_comparison_ignores_the_upper_half(self):
        """
        A comparison of four characters reads the low 32 bits of the register only.
        """
        self.assertEqual(unpack_text(TRUE_WORD | (0xDEAD << 32), 4), 'true')


class ResolutionTests(unittest.TestCase):
    """
    The operand convention of entries, read from their synthetic machine code.
    """

    def test_strict_equality_opens_with_rax_and_rsi(self):
        """
        `cmp rax, rsi` followed by `je` is the strict equality of two values.
        """
        self.assertEqual(resolve_contract(VALUES_CODE, 0, 'StringImplsAreEqual'), Contract('values', None, None))

    def test_string_equality_opens_with_r9_and_rdi(self):
        """
        `cmp r9, rdi` followed by `je` is the equality of two strings.
        """
        self.assertEqual(resolve_contract(STRINGS_CODE, 0, 'StringImplsAreEqual'), Contract('strings', None, None))

    def test_text_comparison_takes_its_subject_from_the_cell_test(self):
        """
        A text body that tests r9 for a cell takes r9 as its subject and its length from the body.
        """
        self.assertEqual(resolve_contract(LITERAL_CODE, 0, 'StringEqualsLiteralInRegister'), Contract('literal', 4, 'r9'))

    def test_characters_comparison_needs_the_place_in_rdi(self):
        """
        A characters body copies rdi into r10 and compares the length it reads from the subject.
        """
        self.assertEqual(resolve_contract(CHARACTERS_CODE, 0, 'StringEqualsCharacters'), Contract('characters', 9, 'r9'))

    def test_operation_must_match_the_body(self):
        """
        A literal body is not read as a characters body, and the reverse.
        """
        self.assertIsNone(resolve_contract(LITERAL_CODE, 0, 'StringEqualsCharacters'))
        self.assertIsNone(resolve_contract(CHARACTERS_CODE, 0, 'StringEqualsLiteralInRegister'))

    def test_unrecognized_body_has_no_contract(self):
        """
        A body that does not open with one of the known shapes has no contract.
        """
        self.assertIsNone(resolve_contract(UNKNOWN_CODE, 0, 'StringImplsAreEqual'))


class ExpressionTests(unittest.TestCase):
    """
    The JavaScript comparisons built from the registers at a call site.
    """

    def setUp(self):
        """
        Make a comparison builder without a program behind it.
        """
        self.builder = StringCompares(None)

    def test_values_compare_rax_with_rsi(self):
        """
        The strict equality compares the two values in rax and rsi.
        """
        state = FakeState({'rax': 6, 'rsi': 7})
        node = self.builder.expression(Contract('values', None, None), state)
        self.assertEqual(node.render(0), 'false === true')

    def test_strings_compare_r9_with_rdi(self):
        """
        The equality of two strings compares the cells in r9 and rdi.
        """
        state = FakeState({'r9': 6, 'rdi': 6})
        node = self.builder.expression(Contract('strings', None, None), state)
        self.assertEqual(node.render(0), 'false === false')

    def test_literal_compares_the_subject_with_the_unpacked_text(self):
        """
        A packed text in r10 becomes the string literal the subject is compared with.
        """
        state = FakeState({'r10': TRUE_WORD, 'rax': 6})
        node = self.builder.expression(Contract('literal', 4, 'rax'), state)
        self.assertEqual(node.render(0), 'false === "true"')

    def test_literal_without_a_constant_text_is_left_alone(self):
        """
        A text register that holds no known value gives no comparison.
        """
        state = FakeState({'r10': 'unknown', 'rax': 6})
        self.assertIsNone(self.builder.expression(Contract('literal', 4, 'rax'), state))

    def test_literal_that_does_not_pack_is_left_alone(self):
        """
        A text register whose value is not the packing of the length is left alone.
        """
        state = FakeState({'r10': TRUE_WORD, 'rax': 6})
        self.assertIsNone(self.builder.expression(Contract('literal', 3, 'rax'), state))

    def test_characters_read_the_image_text_at_the_place(self):
        """
        A comparison by characters reads the characters at the place the caller passes in rdi.
        """
        builder = StringCompares(FakeContext(b'xx' + RECORDING.encode('latin-1') + b'yy'))
        state = FakeState({'rdi': 2, 'rax': 6})
        node = builder.expression(Contract('characters', 9, 'rax'), state)
        self.assertEqual(node.render(0), 'false === "recording"')

    def test_characters_beyond_the_text_are_left_alone(self):
        """
        A place that runs past the end of the image text gives no comparison.
        """
        builder = StringCompares(FakeContext(b'abc'))
        state = FakeState({'rdi': 0, 'rax': 6})
        self.assertIsNone(builder.expression(Contract('characters', 9, 'rax'), state))


class FakeText(object):
    """
    The text section of a fake image.
    """

    def __init__(self, text):
        """
        Hold the bytes of the fake text section.

        Args:
            text (bytes): The section's bytes.
        """
        self.text = text


class FakeContext(object):
    """
    The part of a program context that the comparison builder reads.
    """

    def __init__(self, text):
        """
        Hold a fake image text.

        Args:
            text (bytes): The section's bytes.
        """
        self.text = FakeText(text)


@unittest.skipUnless(os.path.exists(os.environ.get(TEST_BINARY_VARIABLE, DEFAULT_TEST_BINARY)), 'claude.exe is not present')
class RealBinaryTests(unittest.TestCase):
    """
    Comparison entries of the installed claude.exe, read from its machine code.
    """

    @classmethod
    def setUpClass(cls):
        """
        Open the image of the test binary and read its code and text.
        """
        path = os.environ.get(TEST_BINARY_VARIABLE, DEFAULT_TEST_BINARY)
        cls.handle = open(path, 'rb')
        cls.data = mmap.mmap(cls.handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        cls.image = bunaot.Image(cls.data, location.offset)
        cls.code = cls.image.code()
        cls.text = ImageText(cls.image)

    @classmethod
    def tearDownClass(cls):
        """
        Release the mapping and the file of the test binary.
        """
        cls.data.close()
        cls.handle.close()

    def test_literal_entry_has_a_four_character_text(self):
        """
        The literal entry that the lifted code calls for `true` has four characters and takes its subject in rax.
        """
        self.assertEqual(resolve_contract(self.code, LITERAL_ENTRY, 'StringEqualsLiteralInRegister'), Contract('literal', 4, 'rax'))

    def test_entries_into_the_middle_of_a_text_body_are_recognized(self):
        """
        Entries that enter a text body after its cell test or at its fiber load take r9 as the subject.
        """
        late = resolve_contract(self.code, LATE_LITERAL_ENTRY, 'StringEqualsLiteralInRegister')
        key = resolve_contract(self.code, KEY_LITERAL_ENTRY, 'StringEqualsLiteralInRegister')
        self.assertEqual(late, Contract('literal', 4, 'r9'))
        self.assertEqual(key, Contract('literal', 4, 'r9'))

    def test_characters_entry_has_nine_characters(self):
        """
        The characters entry reads nine characters and takes its place from rdi.
        """
        self.assertEqual(resolve_contract(self.code, CHARACTERS_ENTRY, 'StringEqualsCharacters'), Contract('characters', 9, 'rax'))

    def test_value_strings_and_distinct_entries_are_recognized(self):
        """
        The strict equality, the string equality and the distinct string equality read their operands in their registers.
        """
        self.assertEqual(resolve_contract(self.code, VALUES_ENTRY, 'StringImplsAreEqual'), Contract('values', None, None))
        self.assertEqual(resolve_contract(self.code, STRINGS_ENTRY, 'StringImplsAreEqual'), Contract('strings', None, None))
        self.assertEqual(resolve_contract(self.code, DISTINCT_ENTRY, 'StringImplsAreEqual'), Contract('distinct', None, None))

    def test_characters_text_is_read_from_the_image(self):
        """
        The characters that a comparison by characters names are the image text at its place.
        """
        builder = StringCompares(FakeRealContext(self.code, self.text))
        state = FakeState({'rdi': RECORDING_PLACE, 'rax': 6})
        node = builder.expression(Contract('characters', 9, 'rax'), state)
        self.assertEqual(node.render(0), 'false === "{}"'.format(RECORDING))


class FakeRealContext(object):
    """
    A program context that gives the code and the image text of the test binary.
    """

    def __init__(self, code, text):
        """
        Hold the code and the text of the test binary.

        Args:
            code (bytes): The image's code.
            text (ImageText): The image's text reader.
        """
        self.text = text
        self.leaves = FakeLeaves(code)


class FakeLeaves(object):
    """
    The part of the leaf classifier that the comparison builder reads.
    """

    def __init__(self, code):
        """
        Hold the code of the image.

        Args:
            code (bytes): The image's code.
        """
        self.code = code



class FakeLeaf(object):
    """
    Classification of a comparison entry for the call tests.
    """

    def __init__(self, operation):
        """
        Hold the operation the entry calls first.

        Args:
            operation (str): Runtime operation name.
        """
        self.details = {'operation': operation}


class FlagAnswerTests(unittest.TestCase):
    """
    Comparisons by characters answer in the flags alone and keep rax.
    """

    def setUp(self):
        """
        Make a builder whose entry is known to compare by characters, with the subject in r9.
        """
        self.builder = StringCompares(FakeContext(b'xx' + RECORDING.encode('latin-1') + b'yy'))
        self.builder.contracts[(CHARACTERS_ENTRY, 'StringEqualsCharacters')] = Contract('characters', 9, 'r9')
        self.state = MachineState({'rax': Name('door'), 'r9': Name('code'), 'rdi': 2})
        self.out = Block()
        self.builder.call(None, CHARACTERS_ENTRY, FakeLeaf('StringEqualsCharacters'), self.state, self.out, False)

    def test_rax_keeps_its_value(self):
        """
        The comparison does not write rax, so the value the caller kept there survives.
        """
        self.assertEqual(self.state.get('rax').render(0), 'door')
        self.assertEqual(self.out.statements, [])

    def test_zero_flag_means_equal(self):
        """
        A jump on zero is taken when the strings are equal, and on not zero when they differ.
        """
        self.assertEqual(condition_of(self.state.flags, 'je').render(0), 'code === "recording"')
        self.assertEqual(condition_of(self.state.flags, 'jne').render(0), '!(code === "recording")')

if __name__ == '__main__':
    unittest.main()
