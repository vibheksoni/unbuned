"""
AArch64 decoder checks: hand-written words with capstone-verified text, operand spelling,
control-flow classification, the error paths, and capstone agreement on random words and on
sampled functions of a Claude Code ARM64 build.
"""

import mmap
import os
import random
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.arm64 import DecodeError, Immediate, Memory, Register, decode, decode_range
from unbuned.bunaot.arm64.bitmasks import expand
from unbuned.bunaot.arm64.fp import expand_constant
from unbuned.bunaot.functions import FunctionTable
from unbuned.bunaot.program_tables import ProgramTables
from unbuned.bunaot.text import ImageText

try:
    from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
except ImportError:
    Cs = None

BUILD_ROOT = os.path.join(os.path.expanduser('~'), '.cache', 'unbuned-ref', 'claude-builds', '2.1.358')
BUILD_PATHS = (
    os.path.join(BUILD_ROOT, 'linux-arm64', 'claude'),
    os.path.join(BUILD_ROOT, 'win32-arm64', 'claude.exe'),
)
ADDRESS = 0x1000
RANDOM_WORDS = 40000
RANDOM_SEED = 7
SAMPLE_FUNCTIONS = 300
SAMPLE_SEED = 11
TEXT_THRESHOLD = 0.999
RANDOM_TEXT_LIMIT = 0.001
VERIFIED_TEXT = (
    ('d503201f', ADDRESS, 'nop'),
    ('d65f03c0', ADDRESS, 'ret'),
    ('94000002', ADDRESS, 'bl #0x1008'),
    ('94000002', 0, 'bl #8'),
    ('54000040', 0, 'b.eq #8'),
    ('a9bf7bfd', ADDRESS, 'stp x29, x30, [sp, #-0x10]!'),
    ('a8c17bfd', ADDRESS, 'ldp x29, x30, [sp], #0x10'),
    ('8b020020', ADDRESS, 'add x0, x1, x2'),
    ('d10083ff', ADDRESS, 'sub sp, sp, #0x20'),
    ('aa0103e0', ADDRESS, 'mov x0, x1'),
    ('6b02003f', ADDRESS, 'cmp w1, w2'),
    ('9a830041', ADDRESS, 'csel x1, x2, x3, eq'),
    ('f9400420', ADDRESS, 'ldr x0, [x1, #8]'),
    ('f8627820', ADDRESS, 'ldr x0, [x1, x2, lsl #3]'),
    ('f8626820', ADDRESS, 'ldr x0, [x1, x2]'),
    ('f8624820', ADDRESS, 'ldr x0, [x1, w2, uxtw]'),
    ('58000040', ADDRESS, 'ldr x0, #0x1008'),
    ('90000000', ADDRESS, 'adrp x0, #0x1000'),
    ('10000040', ADDRESS, 'adr x0, #0x1008'),
    ('1a9f07e0', ADDRESS, 'cset w0, ne'),
    ('b8402c20', ADDRESS, 'ldr w0, [x1, #2]!'),
    ('b8402420', ADDRESS, 'ldr w0, [x1], #2'),
    ('f9000000', ADDRESS, 'str x0, [x0]'),
    ('f81f0fe0', ADDRESS, 'str x0, [sp, #-0x10]!'),
    ('39400020', ADDRESS, 'ldrb w0, [x1]'),
    ('7d400020', ADDRESS, 'ldr h0, [x1]'),
    ('3d400000', ADDRESS, 'ldr b0, [x0]'),
    ('0d40a020', ADDRESS, 'ld3 {v0.s, v1.s, v2.s}[0], [x1]'),
    ('0c408020', ADDRESS, 'ld2 {v0.8b, v1.8b}, [x1]'),
    ('4c407020', ADDRESS, 'ld1 {v0.16b}, [x1]'),
    ('4c40a020', ADDRESS, 'ld1 {v0.16b, v1.16b}, [x1]'),
    ('0c9fac77', ADDRESS, 'st1 {v23.1d, v24.1d}, [x3], #16'),
    ('6e010c20', ADDRESS, 'mov v0.b[0], v1.b[1]'),
    ('4ea01c20', ADDRESS, 'orr v0.16b, v1.16b, v0.16b'),
    ('4e080c20', ADDRESS, 'dup v0.2d, x1'),
    ('0f000420', ADDRESS, 'movi v0.2s, #1'),
    ('6f00e400', ADDRESS, 'movi v0.2d, #0000000000000000'),
    ('2f03e79e', ADDRESS, 'movi d30, #0xffffffffff0000'),
    ('4f10a54e', ADDRESS, 'sshll2 v14.4s, v10.8h, #0'),
    ('4f351170', ADDRESS, 'fmla v16.8h, v11.8h, v5.h[3]'),
    ('4e208400', ADDRESS, 'add v0.16b, v0.16b, v0.16b'),
    ('1e604020', ADDRESS, 'fmov d0, d1'),
    ('1e602020', ADDRESS, 'fcmp d1, d0'),
    ('1e6e1000', ADDRESS, 'fmov d0, #1.00000000'),
    ('1e19e4e0', ADDRESS, 'fcvtzu w0, s7, #7'),
    ('1f000000', ADDRESS, 'fmadd s0, s0, s0, s0'),
    ('9e670020', ADDRESS, 'fmov d0, x1'),
    ('9e660020', ADDRESS, 'fmov x0, d1'),
    ('d2800000', ADDRESS, 'mov x0, #0'),
    ('92800000', ADDRESS, 'mov x0, #-1'),
    ('12800000', ADDRESS, 'mov w0, #-1'),
    ('321053e2', ADDRESS, 'mov w2, #-0xffe1'),
    ('d2ce0001', ADDRESS, 'mov x1, #0x700000000000'),
    ('92e797c2', ADDRESS, 'mov x2, #-0x3cbe000000000001'),
    ('f2868bf0', ADDRESS, 'movk x16, #0x345f'),
    ('f24f381f', ADDRESS, 'tst x0, #-0x2000000000000'),
    ('927cf800', ADDRESS, 'and x0, x0, #0xfffffffffffffff7'),
    ('eb3163ff', ADDRESS, 'cmp sp, x17'),
    ('4b354e93', ADDRESS, 'sub w19, w20, w21, uxtw #3'),
    ('ab3b616e', ADDRESS, 'adds x14, x11, x27, uxtx'),
    ('9bca3cb7', ADDRESS, 'umulh x23, x5, x10'),
    ('9b4951a4', ADDRESS, 'smulh x4, x13, x9'),
    ('b873011f', ADDRESS, 'staddl w19, [x8]'),
    ('d4000001', ADDRESS, 'svc #0'),
    ('d4200000', ADDRESS, 'brk #0'),
    ('d4400000', ADDRESS, 'hlt #0'),
    ('d503309f', ADDRESS, 'ssbb'),
    ('d50330bf', ADDRESS, 'dmb #0'),
    ('d5033bbf', ADDRESS, 'dmb ish'),
    ('d5033f9f', ADDRESS, 'dsb sy'),
    ('d5033fdf', ADDRESS, 'isb'),
    ('d503233f', ADDRESS, 'paciasp'),
    ('d53b4200', ADDRESS, 'mrs x0, nzcv'),
    ('d51b4200', ADDRESS, 'msr nzcv, x0'),
    ('d5184200', ADDRESS, 'msr spsel, x0'),
    ('d5034fdf', ADDRESS, 'msr daifset, #0xf'),
    ('d50b7420', ADDRESS, 'dc zva, x0'),
)
UNALLOCATED_WORDS = ('00010000', 'fa411010', 'a8c10420', '1e27a1c0', '6fa126a8')


def word_bytes(hex_word):
    """
    Turn a hex word into the four little-endian bytes of an instruction.

    Args:
        hex_word (str): The 32-bit word in hex.

    Returns:
        bytes: The instruction's bytes.
    """
    return int(hex_word, 16).to_bytes(4, 'little')


def text_of(hex_word, address=ADDRESS):
    """
    Decode one instruction from hex and spell it.

    Args:
        hex_word (str): The 32-bit word in hex.
        address (int): Address of the instruction.

    Returns:
        str: The instruction text.
    """
    return decode(word_bytes(hex_word), 0, address).text()


def normalize(text):
    """
    Lowercase a disassembly line and collapse its whitespace.

    Args:
        text (str): The line to normalize.

    Returns:
        str: The normalized line.
    """
    return ' '.join(text.split()).lower()


def capstone_text(decoder, word, address):
    """
    Spell one word with capstone, or None when capstone does not decode it.

    Args:
        decoder (Cs): The capstone disassembler in ARM mode.
        word (int): The 32-bit instruction word.
        address (int): Address of the instruction.

    Returns:
        str|None: The capstone text, or None when it refuses the word.
    """
    listing = list(decoder.disasm(word.to_bytes(4, 'little'), address))
    if not listing:
        return None
    instruction = listing[0]
    return instruction.mnemonic + (' ' + instruction.op_str if instruction.op_str else '')


class VerifiedSpellingTests(unittest.TestCase):
    """
    Words whose text was checked against capstone, and the operand forms they exercise.
    """

    def test_verified_words_spell_as_capstone_does(self):
        """
        Every hand-picked word decodes to the text capstone prints for it.
        """
        for hex_word, address, expected in VERIFIED_TEXT:
            with self.subTest(word=hex_word, address=hex(address)):
                self.assertEqual(normalize(decode(word_bytes(hex_word), 0, address).text()), normalize(expected))

    def test_register_operands_keep_their_views(self):
        """
        General registers print as x or w, and register 31 prints as sp, wsp, xzr or wzr by context.
        """
        self.assertEqual(text_of('9100001f'), 'mov sp, x0')
        self.assertEqual(text_of('aa1f03e0'), 'mov x0, xzr')
        self.assertEqual(text_of('2a1f03e0'), 'mov w0, wzr')
        self.assertEqual(text_of('910003e0'), 'mov x0, sp')

    def test_immediates_print_decimal_up_to_nine_and_hex_above(self):
        """
        Immediates follow the capstone rule: decimal to nine, hex above, a minus for negatives.
        """
        self.assertEqual(text_of('d28000e0'), 'mov x0, #7')
        self.assertEqual(text_of('d2800000'), 'mov x0, #0')
        self.assertEqual(text_of('d10083ff'), 'sub sp, sp, #0x20')

    def test_memory_operands_spell_offsets_and_write_back(self):
        """
        Offsets, pre-index and post-index forms print the way capstone prints them.
        """
        self.assertEqual(text_of('f9400420'), 'ldr x0, [x1, #8]')
        self.assertEqual(text_of('b8402c20'), 'ldr w0, [x1, #2]!')
        self.assertEqual(text_of('b8402420'), 'ldr w0, [x1], #2')
        self.assertEqual(text_of('f8400420'), 'ldr x0, [x1], #0')

    def test_memory_operand_objects_carry_their_fields(self):
        """
        A decoded load exposes its base, displacement and access size on the Memory operand.
        """
        instruction = decode(word_bytes('f9400420'), 0, ADDRESS)
        memory = instruction.operands[1]
        self.assertIsInstance(memory, Memory)
        self.assertEqual((memory.base, memory.displacement, memory.size, memory.mode), ('x1', 8, 8, None))
        self.assertIsInstance(instruction.operands[0], Register)
        self.assertEqual(instruction.operands[0].name, 'x0')

    def test_immediate_operands_hold_the_printed_value(self):
        """
        An immediate operand keeps the number capstone prints, so a movn result is negative.
        """
        instruction = decode(word_bytes('92800000'), 0, ADDRESS)
        self.assertIsInstance(instruction.operands[1], Immediate)
        self.assertEqual(instruction.operands[1].value, -1)

    def test_logical_immediates_expand_from_their_fields(self):
        """
        The bitmask expansion reproduces the constants that capstone prints.
        """
        self.assertEqual(expand(1, 62, 60, True), 0xFFFFFFFFFFFFFFF7)
        self.assertEqual(expand(0, 0, 0, False), 0x00000001)

    def test_float_constants_expand_as_the_vfp_rule_says(self):
        """
        FMOV's eight-bit constant expands to the single and double values it names.
        """
        self.assertEqual(expand_constant(0x70, 8), 1.0)
        self.assertEqual(expand_constant(0x00, 4), 2.0)
        self.assertEqual(expand_constant(0x70, 4), 1.0)
        self.assertEqual(expand_constant(0xF0, 8), -1.0)


class ControlFlowTests(unittest.TestCase):
    """
    The control-flow properties and the absolute targets of the PC-relative instructions.
    """

    def test_direct_branch_targets_are_absolute(self):
        """
        Branches, compare-and-branch, adr and adrp report the absolute address they reach.
        """
        self.assertEqual(decode(word_bytes('94000002'), 0, ADDRESS).target, ADDRESS + 8)
        self.assertEqual(decode(word_bytes('54000040'), 0, 0).target, 8)
        self.assertEqual(decode(word_bytes('10000040'), 0, ADDRESS).target, ADDRESS + 8)
        self.assertEqual(decode(word_bytes('90000000'), 0, ADDRESS).target, 0x1000)
        self.assertEqual(decode(word_bytes('b4000040'), 0, ADDRESS).target, ADDRESS + 8)
        self.assertEqual(decode(word_bytes('36000040'), 0, ADDRESS).target, ADDRESS + 8)

    def test_calls_jumps_and_returns_classify(self):
        """
        BL and BLR are calls; B, BR and the conditional forms are jumps; RET is a return.
        """
        call = decode(word_bytes('94000002'), 0, ADDRESS)
        self.assertTrue(call.is_call)
        self.assertFalse(call.is_jump)
        self.assertTrue(decode(word_bytes('d63f0000'), 0, ADDRESS).is_call)
        jump = decode(word_bytes('14000002'), 0, ADDRESS)
        self.assertTrue(jump.is_jump)
        self.assertFalse(jump.is_conditional_jump)
        conditional = decode(word_bytes('54000040'), 0, ADDRESS)
        self.assertTrue(conditional.is_jump)
        self.assertTrue(conditional.is_conditional_jump)
        self.assertTrue(decode(word_bytes('b4000040'), 0, ADDRESS).is_conditional_jump)
        self.assertTrue(decode(word_bytes('36000040'), 0, ADDRESS).is_conditional_jump)
        self.assertTrue(decode(word_bytes('d65f03c0'), 0, ADDRESS).is_return)
        self.assertTrue(decode(word_bytes('d65f0000'), 0, ADDRESS).is_return)

    def test_indirect_transfers_have_no_static_target(self):
        """
        BR, BLR and RET through a register carry no target address.
        """
        self.assertIsNone(decode(word_bytes('d61f0000'), 0, ADDRESS).target)
        self.assertIsNone(decode(word_bytes('d63f0000'), 0, ADDRESS).target)
        self.assertIsNone(decode(word_bytes('d65f0000'), 0, ADDRESS).target)
        self.assertTrue(decode(word_bytes('d61f0000'), 0, ADDRESS).is_jump)

    def test_non_branches_have_no_target(self):
        """
        Arithmetic and loads of ordinary registers have no branch target.
        """
        self.assertIsNone(decode(word_bytes('8b020020'), 0, ADDRESS).target)
        self.assertIsNone(decode(word_bytes('f9400420'), 0, ADDRESS).target)


class ErrorTests(unittest.TestCase):
    """
    Undecodable words, truncated buffers and the sweep's (bad) placeholder.
    """

    def test_unallocated_words_raise_decode_error(self):
        """
        Words the architecture leaves unallocated, or that the decoder refuses, raise DecodeError.
        """
        for hex_word in UNALLOCATED_WORDS:
            with self.subTest(word=hex_word):
                with self.assertRaises(DecodeError):
                    decode(word_bytes(hex_word), 0, ADDRESS)

    def test_truncated_buffer_raises_decode_error(self):
        """
        An instruction that runs past the end of the buffer raises DecodeError.
        """
        with self.assertRaises(DecodeError):
            decode(bytes([0x20, 0x04]), 0, ADDRESS)
        with self.assertRaises(DecodeError):
            decode(word_bytes('d503201f'), 2, ADDRESS)

    def test_undefined_word_prints_its_immediate(self):
        """
        The permanently undefined form prints `udf` with its sixteen-bit immediate.
        """
        self.assertEqual(text_of('00000000'), 'udf #0')
        self.assertEqual(text_of('0000beef'), 'udf #0xbeef')

    def test_decode_range_marks_bad_words_and_goes_on(self):
        """
        A sweep emits `(bad)` of size four for an undecodable word and continues with the next one.
        """
        code = word_bytes('d503201f') + word_bytes('00010000') + word_bytes('d65f03c0')
        listing = decode_range(code, 0, len(code), ADDRESS)
        self.assertEqual([instruction.size for instruction in listing], [4, 4, 4])
        self.assertEqual([instruction.mnemonic for instruction in listing], ['nop', '(bad)', 'ret'])
        self.assertEqual([instruction.address for instruction in listing], [ADDRESS, ADDRESS + 4, ADDRESS + 8])

    def test_decode_range_addresses_follow_the_start(self):
        """
        Addresses of a sweep count from the address given for the first byte of the span.
        """
        code = word_bytes('d503201f') * 3
        listing = decode_range(code, 4, 12, 0x4000)
        self.assertEqual([instruction.address for instruction in listing], [0x4000, 0x4004])


@unittest.skipIf(Cs is None, 'capstone is not installed')
class CapstoneSyntheticTests(unittest.TestCase):
    """
    Random words, checked against capstone wherever both decoders accept them.
    """

    def test_random_words_agree_with_capstone(self):
        """
        Where both decoders name a word, they print the same text for all but a small fraction.
        """
        decoder = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        generator = random.Random(RANDOM_SEED)
        both = mismatches = only_ours = 0
        for _ in range(RANDOM_WORDS):
            word = generator.getrandbits(32)
            expected = capstone_text(decoder, word, ADDRESS)
            try:
                ours = decode(word.to_bytes(4, 'little'), 0, ADDRESS).text()
            except DecodeError:
                continue
            if expected is None:
                only_ours += 1
                continue
            both += 1
            if normalize(expected) != normalize(ours):
                mismatches += 1
        self.assertGreater(both, RANDOM_WORDS // 10)
        self.assertLessEqual(mismatches, both * RANDOM_TEXT_LIMIT)
        self.assertLessEqual(only_ours, RANDOM_WORDS * RANDOM_TEXT_LIMIT)


@unittest.skipIf(Cs is None, 'capstone is not installed')
class CapstoneBinaryTests(unittest.TestCase):
    """
    Sampled functions of a Claude Code ARM64 build, compared with capstone instruction by instruction.
    """

    @classmethod
    def setUpClass(cls):
        """
        Map the first ARM64 build that is present and read its function table.
        """
        path = next((candidate for candidate in BUILD_PATHS if os.path.exists(candidate)), None)
        if path is None:
            raise unittest.SkipTest('no ARM64 Claude Code build is available under {}'.format(BUILD_ROOT))
        cls.handle = open(path, 'rb')
        cls.data = mmap.mmap(cls.handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        cls.image = bunaot.Image(cls.data, location.offset)
        cls.code = bytes(cls.image.code())
        cls.units = FunctionTable(cls.image, ProgramTables(cls.image), ImageText(cls.image)).units

    @classmethod
    def tearDownClass(cls):
        """
        Release the memory map and the file.
        """
        cls.data.close()
        cls.handle.close()

    def compare(self, start, end, decoder):
        """
        Compare a span of decoded instructions with capstone, stopping at the first desynchronization.

        Args:
            start (int): Code offset of the span, which is also its address.
            end (int): Code offset past the span.
            decoder (Cs): The capstone disassembler in ARM mode.

        Returns:
            tuple: Instructions compared and instructions whose text agrees.
        """
        mine = decode_range(self.code, start, end, start)
        theirs = list(decoder.disasm(self.code[start:end], start))
        compared = agreed = 0
        for index, ours in enumerate(mine):
            if index >= len(theirs):
                if ours.mnemonic == '(bad)':
                    compared += 1
                    agreed += 1
                break
            expected = theirs[index]
            if ours.address != expected.address:
                break
            compared += 1
            expected_text = expected.mnemonic + (' ' + expected.op_str if expected.op_str else '')
            if ours.mnemonic != '(bad)' and normalize(ours.text()) == normalize(expected_text):
                agreed += 1
        return compared, agreed

    def test_sampled_functions_agree_with_capstone(self):
        """
        Sampled functions and the shared code before the first one agree with capstone almost everywhere.
        """
        decoder = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        generator = random.Random(SAMPLE_SEED)
        picks = generator.sample(self.units[1:], min(SAMPLE_FUNCTIONS, len(self.units) - 1))
        spans = [(0, self.units[0].start)] + [(unit.start, unit.end) for unit in picks]
        compared = agreed = 0
        for start, end in spans:
            span_compared, span_agreed = self.compare(start, end, decoder)
            compared += span_compared
            agreed += span_agreed
        self.assertGreater(compared, SAMPLE_FUNCTIONS)
        self.assertGreaterEqual(agreed / compared, TEXT_THRESHOLD)


if __name__ == '__main__':
    unittest.main()
