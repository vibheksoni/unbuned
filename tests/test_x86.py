"""
Decoder checks: hand-written encodings everywhere, and capstone agreement on claude.exe when it is present.
"""

import mmap
import os
import random
import struct
import time
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.x86 import DecodeError, Immediate, Instruction, Memory, Register, decode, decode_range

try:
    from capstone import CS_ARCH_X86, CS_MODE_64, Cs
except ImportError:
    Cs = None

CLAUDE_BINARY = os.path.join(os.path.expanduser('~'), '.local', 'bin', 'claude.exe')
SAMPLE_FUNCTIONS = 400
LEADING_FUNCTIONS = 100
SIZE_THRESHOLD = 0.9999
TEXT_THRESHOLD = 0.995


def text_of(hex_bytes, address=0x1000):
    """
    Decode one instruction from hex and spell it.

    Args:
        hex_bytes (str): The instruction bytes in hex.
        address (int): Address of the first byte.

    Returns:
        str: The instruction text.
    """
    return decode(bytes.fromhex(hex_bytes), 0, address).text()


def normalize(text):
    """
    Lowercase a disassembly line and collapse its whitespace.

    Args:
        text (str): The line to normalize.

    Returns:
        str: The normalized line.
    """
    return ' '.join(text.split()).lower()


def function_starts(image):
    """
    Read the start offset of every compiled function from the FunctionStarts section.

    Args:
        image (Image): The image whose function starts to read.

    Returns:
        list: Code offsets, strictly ascending, one per function.
    """
    count = image.function_count
    section = image.section('FunctionStarts')
    steps = struct.unpack_from('<{}H'.format(count), section, 0)
    words = struct.unpack_from('<{}I'.format(len(section) // 4), section, 0)
    groups_at = (count + 2) // 2
    starts = []
    for unit in range(count):
        base = words[groups_at + unit // 32]
        if base & 0x80000000:
            starts.append(words[groups_at + (base & 0x7FFFFFFF) + unit % 32])
        else:
            starts.append(base + steps[unit])
    return starts


class SpellingTests(unittest.TestCase):
    """
    Operand text, prefixes and immediate conventions, checked against hand-written bytes.
    """

    def test_memory_forms_spell_base_index_and_displacement(self):
        """
        Base, index, scale and displacement print the way capstone prints them.
        """
        self.assertEqual(text_of('488b442408'), 'mov rax, qword ptr [rsp + 8]')
        self.assertEqual(text_of('488b45f8'), 'mov rax, qword ptr [rbp - 8]')
        self.assertEqual(text_of('488b448d10'), 'mov rax, qword ptr [rbp + rcx*4 + 0x10]')
        self.assertEqual(text_of('488d0c8500000000'), 'lea rcx, [rax*4]')
        self.assertEqual(text_of('488d0420'), 'lea rax, [rax + riz]')
        self.assertEqual(text_of('488d042500000000'), 'lea rax, [0]')
        self.assertEqual(text_of('488b04e500000000'), 'mov rax, qword ptr [riz*8]')

    def test_rip_relative_operand_has_an_absolute_target(self):
        """
        A RIP-relative operand names rip and carries the address it reads, measured past the instruction.
        """
        instruction = decode(bytes.fromhex('488b0510000000'), 0, 0x1000)
        self.assertEqual(instruction.text(), 'mov rax, qword ptr [rip + 0x10]')
        memory = instruction.operands[1]
        self.assertIsInstance(memory, Memory)
        self.assertEqual(memory.base, 'rip')
        self.assertEqual(memory.absolute, 0x1007 + 0x10)

    def test_segment_and_operand_size_prefixes_print(self):
        """
        Segment overrides prefix the address and the operand size follows the 66 prefix.
        """
        self.assertEqual(text_of('64488b042528000000'), 'mov rax, qword ptr fs:[0x28]')
        self.assertEqual(text_of('662e0f1f840000000000'), 'nop word ptr cs:[rax + rax]')
        self.assertEqual(decode(bytes.fromhex('662e0f1f840000000000'), 0, 0).size, 10)

    def test_register_names_follow_rex_and_operand_size(self):
        """
        Byte registers 4 to 7 change to sil and dil under REX, and 16-bit names follow 66.
        """
        self.assertEqual(text_of('88c6'), 'mov dh, al')
        self.assertEqual(text_of('4088c6'), 'mov sil, al')
        self.assertEqual(text_of('6650'), 'push ax')
        self.assertEqual(text_of('4157'), 'push r15')
        self.assertEqual(text_of('4d89e5'), 'mov r13, r12')

    def test_immediates_sign_extend_where_capstone_does(self):
        """
        Sign-extended imm8 and imm32 operands print signed, and logical immediates print masked.
        """
        self.assertEqual(text_of('4883c4f8'), 'add rsp, -8')
        self.assertEqual(text_of('4883ec80'), 'sub rsp, -0x80')
        self.assertEqual(text_of('83f8ff'), 'cmp eax, -1')
        self.assertEqual(text_of('3dffffffff'), 'cmp eax, 0xffffffff')
        self.assertEqual(text_of('48c7c0ffffffff'), 'mov rax, 0xffffffffffffffff')
        self.assertEqual(text_of('4883e0f8'), 'and rax, 0xfffffffffffffff8')
        self.assertEqual(text_of('80f9ff'), 'cmp cl, 0xff')
        self.assertEqual(text_of('d1e0'), 'shl eax, 1')
        self.assertEqual(text_of('c1e003'), 'shl eax, 3')
        self.assertEqual(text_of('48c1f83f'), 'sar rax, 0x3f')

    def test_movabs_takes_a_full_immediate(self):
        """
        A B8 move with REX.W takes a 64-bit immediate and prints as movabs.
        """
        instruction = decode(bytes.fromhex('48b88877665544332211'), 0, 0x1000)
        self.assertEqual(instruction.size, 10)
        self.assertEqual(instruction.text(), 'movabs rax, 0x1122334455667788')
        self.assertEqual(instruction.operands[1], Immediate(0x1122334455667788, 8))

    def test_repeated_and_locked_forms_carry_their_prefix_words(self):
        """
        Rep, repne, repz and lock print in front of the mnemonic as capstone spells them.
        """
        self.assertEqual(text_of('f348ab'), 'rep stosq qword ptr [rdi], rax')
        self.assertEqual(text_of('f2ae'), 'repne scasb al, byte ptr [rdi]')
        self.assertEqual(text_of('f3c3'), 'repz ret')
        self.assertEqual(text_of('f00fb111'), 'lock cmpxchg dword ptr [rcx], edx')

    def test_registers_are_equal_by_name_and_size(self):
        """
        Two Register objects with the same name and size compare equal and hash alike.
        """
        self.assertEqual(Register('rax', 8), Register('rax', 8))
        self.assertNotEqual(Register('rax', 8), Register('eax', 4))
        self.assertEqual(len({Register('rax', 8), Register('rax', 8)}), 1)


class ControlFlowTests(unittest.TestCase):
    """
    Relative targets and the classification of calls, jumps and returns.
    """

    def test_call_and_jump_targets_are_absolute(self):
        """
        A rel32 call and a rel8 backward jump name their absolute targets.
        """
        call = decode(bytes.fromhex('e800000000'), 0, 0x1000)
        self.assertEqual(call.text(), 'call 0x1005')
        self.assertEqual(call.target, 0x1005)
        self.assertTrue(call.is_call)
        self.assertFalse(call.is_jump)
        jump = decode(bytes.fromhex('74fe'), 0, 0x2000)
        self.assertEqual(jump.target, 0x2000)
        self.assertTrue(jump.is_jump)
        self.assertTrue(jump.is_conditional_jump)
        self.assertEqual(jump.mnemonic, 'je')

    def test_indirect_transfers_have_no_static_target(self):
        """
        Calls and jumps through a register or memory report no target and no direct form.
        """
        indirect = decode(bytes.fromhex('ffe0'), 0, 0x1000)
        self.assertEqual(indirect.text(), 'jmp rax')
        self.assertIsNone(indirect.target)
        self.assertTrue(indirect.is_jump)
        table = decode(bytes.fromhex('ff24c500100000'), 0, 0x1000)
        self.assertEqual(table.text(), 'jmp qword ptr [rax*8 + 0x1000]')
        self.assertIsNone(table.target)

    def test_returns_and_conditional_moves_classify(self):
        """
        Returns are recognized, and cmov and setcc are neither jumps nor calls.
        """
        self.assertTrue(decode(bytes.fromhex('c3'), 0, 0).is_return)
        self.assertTrue(decode(bytes.fromhex('c20800'), 0, 0).is_return)
        cmov = decode(bytes.fromhex('0f4cc1'), 0, 0)
        self.assertEqual(cmov.text(), 'cmovl eax, ecx')
        self.assertFalse(cmov.is_jump)
        self.assertEqual(text_of('0f94c0'), 'sete al')


class VectorTests(unittest.TestCase):
    """
    SSE, SSE4 and VEX forms that optimizing compilers emit for doubles and copies.
    """

    def test_scalar_double_moves_and_conversions(self):
        """
        Scalar double moves, conversions and compares print their XMM and GPR operands.
        """
        self.assertEqual(text_of('f20f10442408'), 'movsd xmm0, qword ptr [rsp + 8]')
        self.assertEqual(text_of('f2480f2ac0'), 'cvtsi2sd xmm0, rax')
        self.assertEqual(text_of('f20f2cc0'), 'cvttsd2si eax, xmm0')
        self.assertEqual(text_of('660f2ec1'), 'ucomisd xmm0, xmm1')
        self.assertEqual(text_of('f20fc2c101'), 'cmpltsd xmm0, xmm1')

    def test_sse4_and_packed_forms(self):
        """
        Round, pshufd and movq forms carry their immediates and register sizes.
        """
        self.assertEqual(text_of('660f3a0bc109'), 'roundsd xmm0, xmm1, 9')
        self.assertEqual(text_of('660f70c01b'), 'pshufd xmm0, xmm0, 0x1b')
        self.assertEqual(text_of('66480f6ec0'), 'movq xmm0, rax')
        self.assertEqual(text_of('f30f7ec1'), 'movq xmm0, xmm1')

    def test_vex_forms_follow_vex_l_and_vvvv(self):
        """
        VEX-encoded operations take a ymm register when VEX.L is set and a third source from vvvv.
        """
        self.assertEqual(text_of('c5f9efc0'), 'vpxor xmm0, xmm0, xmm0')
        self.assertEqual(text_of('c5fd74c1'), 'vpcmpeqb ymm0, ymm0, ymm1')
        self.assertEqual(text_of('c4e27918c1'), 'vbroadcastss xmm0, xmm1')
        self.assertEqual(text_of('c5f877'), 'vzeroupper')
        self.assertEqual(decode(bytes.fromhex('c5fb10c1'), 0, 0).size, 4)

    def test_x87_register_and_memory_forms(self):
        """
        x87 loads print their stack slot or their memory operand.
        """
        self.assertEqual(text_of('d9c0'), 'fld st(0)')
        self.assertEqual(text_of('dd00'), 'fld qword ptr [rax]')
        self.assertEqual(text_of('d9ee'), 'fldz')


class LengthTests(unittest.TestCase):
    """
    Lengths and refusals: every instruction that is accepted has the right size, and the rest raise.
    """

    def test_prefixes_and_immediates_count_toward_length(self):
        """
        Legacy prefixes, displacements and immediates all add to the instruction length.
        """
        self.assertEqual(decode(bytes.fromhex('66c745feffff'), 0, 0).size, 6)
        self.assertEqual(decode(bytes.fromhex('c8100000'), 0, 0).size, 4)
        self.assertEqual(decode(bytes.fromhex('0f0b'), 0, 0).size, 2)

    def test_unknown_or_truncated_bytes_raise(self):
        """
        Opcodes without a 64-bit meaning, truncated encodings and too many prefixes raise DecodeError.
        """
        for hex_bytes in ('06', '0f0f', 'd6', 'ea', 'c5', '4883', 'e8000000'):
            with self.subTest(bytes=hex_bytes):
                with self.assertRaises(DecodeError):
                    decode(bytes.fromhex(hex_bytes), 0, 0)
        with self.assertRaises(DecodeError):
            decode(b'\x66' * 15 + b'\x90', 0, 0)

    def test_decode_range_marks_bad_bytes_and_goes_on(self):
        """
        A linear sweep emits one (bad) byte for an undecodable opcode and continues after it.
        """
        code = bytes.fromhex('06c3')
        instructions = decode_range(code, 0, len(code), 0x2000)
        self.assertEqual([item.mnemonic for item in instructions], ['(bad)', 'ret'])
        self.assertEqual(instructions[0].size, 1)
        self.assertEqual(instructions[1].address, 0x2001)
        self.assertIsInstance(instructions[1], Instruction)

    def test_stack_push_and_pop_use_eight_bytes_by_default(self):
        """
        Push and pop address the 64-bit stack unless 66 selects a word.
        """
        self.assertEqual(text_of('55'), 'push rbp')
        self.assertEqual(text_of('5d'), 'pop rbp')
        self.assertEqual(text_of('ff7008'), 'push qword ptr [rax + 8]')


@unittest.skipUnless(Cs is not None, 'capstone is not installed')
class CapstoneSyntheticTests(unittest.TestCase):
    """
    Agreement with capstone on byte strings that cover the common encodings.
    """

    def test_capstone_agrees_on_the_common_encodings(self):
        """
        Every hand-picked encoding decodes to the same size and text as capstone.
        """
        md = Cs(CS_ARCH_X86, CS_MODE_64)
        samples = (
            '4883c4f8', '4883ec80', '83f8ff', '48c7c0ffffffff', 'f348ab', 'f00fb111', '0f94c0',
            '0f4cc1', 'ff24c500100000', 'ffe0', '64488b042528000000', '662e0f1f840000000000',
            'f20f10442408', 'f2480f2ac0', '660f2ec1', 'f20fc2c101', '660f3a0bc109',
            'c5f9efc0', 'c5fd74c1', 'c4e27918c1', 'c5f877', 'd9c0', 'dd00', '48b88877665544332211',
            '488d0420', '488d042500000000', '488b04e500000000', 'c20800',
        )
        for hex_bytes in samples:
            raw = bytes.fromhex(hex_bytes)
            with self.subTest(bytes=hex_bytes):
                expected = list(md.disasm(raw, 0x1000))[0]
                mine = decode(raw, 0, 0x1000)
                self.assertEqual(mine.size, expected.size)
                self.assertEqual(
                    normalize(mine.text()),
                    normalize((expected.mnemonic + ' ' + expected.op_str).strip()),
                )


@unittest.skipUnless(
    Cs is not None and os.path.exists(CLAUDE_BINARY),
    'capstone or the user claude.exe is not installed',
)
class CapstoneBinaryTests(unittest.TestCase):
    """
    Agreement with capstone on sampled functions of the user's claude.exe.
    """

    @classmethod
    def setUpClass(cls):
        """
        Map the executable, read its code, and list its function starts once.
        """
        handle = open(CLAUDE_BINARY, 'rb')
        cls.handle = handle
        cls.data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _stop_at_nul, _error_message = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        cls.image = bunaot.Image(cls.data, location.offset)
        cls.code = cls.image.code()
        cls.starts = function_starts(cls.image)
        cls.ends = cls.starts[1:] + [cls.image.header.code.functions_end]

    @classmethod
    def tearDownClass(cls):
        """
        Release the memory map and the file.
        """
        cls.data.close()
        cls.handle.close()

    def compare(self, start, end, address):
        """
        Compare a span of decoded instructions with capstone, stopping at the first size desync.

        Args:
            start (int): Code offset of the span.
            end (int): Code offset past the span.
            address (int): Address of the span start, the same for both disassemblers.

        Returns:
            tuple: Pairs compared, pairs with the same size, pairs with the same text.
        """
        md = Cs(CS_ARCH_X86, CS_MODE_64)
        mine = decode_range(self.code, start, end, address)
        theirs = list(md.disasm(self.code[start:end], address))
        pairs = size_ok = text_ok = 0
        for ours, expected in zip(mine, theirs):
            if ours.mnemonic == '(bad)' or ours.address != expected.address:
                break
            pairs += 1
            if ours.size == expected.size:
                size_ok += 1
            else:
                break
            if normalize(ours.text()) == normalize((expected.mnemonic + ' ' + expected.op_str).strip()):
                text_ok += 1
        return pairs, size_ok, text_ok

    def test_sampled_functions_agree_with_capstone(self):
        """
        Sizes agree on at least 99.99 percent of sampled instructions, and text on 99.5 percent.
        """
        started = time.time()
        rng = random.Random(20260101)
        indices = list(range(min(LEADING_FUNCTIONS, len(self.starts))))
        indices += rng.sample(range(LEADING_FUNCTIONS, len(self.starts)), SAMPLE_FUNCTIONS - len(indices))
        pairs = size_ok = text_ok = 0
        for index in indices:
            start, end = self.starts[index], self.ends[index]
            counted = self.compare(start, end, start)
            pairs += counted[0]
            size_ok += counted[1]
            text_ok += counted[2]
        self.assertGreater(pairs, 10000)
        self.assertGreaterEqual(size_ok / pairs, SIZE_THRESHOLD)
        self.assertGreaterEqual(text_ok / pairs, TEXT_THRESHOLD)
        self.assertLess(time.time() - started, 20)

    def test_function_starts_ascend_and_end_at_the_code_end(self):
        """
        Function starts ascend strictly and the last function ends at the end of the code.
        """
        self.assertEqual(len(self.starts), self.image.function_count)
        self.assertTrue(all(first < second for first, second in zip(self.starts, self.starts[1:])))
        self.assertGreater(self.ends[-1], self.starts[-1])
        self.assertEqual(self.ends[-1], self.image.header.code.functions_end)

    def test_shared_code_before_the_first_function_agrees(self):
        """
        The shared stubs before the first function decode in step with capstone.
        """
        end = min(self.starts[0], 256 * 1024)
        pairs, size_ok, text_ok = self.compare(0, end, 0)
        self.assertGreater(pairs, 1000)
        self.assertGreaterEqual(size_ok / pairs, SIZE_THRESHOLD)
        self.assertGreaterEqual(text_ok / pairs, TEXT_THRESHOLD)


if __name__ == '__main__':
    unittest.main()
