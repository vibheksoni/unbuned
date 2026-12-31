"""
Tests for lifting compiled AArch64 units to JavaScript.

The synthetic tests run on hand-assembled words: the machine state and its
32-bit writes, the conditions of compares and of the compare-and-branch forms,
the blocks of a unit, the engine guards whose slow paths are left out, and
small units lifted end to end against a stand-in context. The real-build tests
lift a sample of units of each ARM64 Claude Code build that is present and
check that nothing fails and that recovered names appear.
"""

import mmap
import os
import random
import re
import struct
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.architecture import ARM64
from unbuned.bunaot.engine import EngineTables
from unbuned.bunaot.functions_index import Unit
from unbuned.bunaot.lift.arm64.addresses import InstanceAddress
from unbuned.bunaot.lift.arm64.cfg import Arm64ControlFlow
from unbuned.bunaot.lift.arm64.conditions import compare_branch_condition, condition_of
from unbuned.bunaot.lift.arm64.guards import slow_edges
from unbuned.bunaot.lift.arm64.lifter import Arm64FunctionLifter
from unbuned.bunaot.lift.arm64.state import MachineState, canonical
from unbuned.bunaot.lift.context import ProgramContext
from unbuned.bunaot.lift.function_lifter import render_function
from unbuned.bunaot.lift.ir import Binary, Name, Raw, Unary

BUILD_ROOT = os.path.join(os.path.expanduser('~'), '.cache', 'unbuned-ref', 'claude-builds', '2.1.358')
BUILD_PATHS = {
    'linux-arm64': os.path.join(BUILD_ROOT, 'linux-arm64', 'claude'),
    'darwin-arm64': os.path.join(BUILD_ROOT, 'darwin-arm64', 'claude'),
    'win32-arm64': os.path.join(BUILD_ROOT, 'win32-arm64', 'claude.exe'),
}
SAMPLE_UNITS = 300
SAMPLE_SEED = 7
RET = 0xD65F03C0
ADD_X0_X0_X1 = 0x8B010000
CMP_X0_X1 = 0xEB01001F
B_GE_PLUS_8 = 0x5400004A
MOV_X0_X1 = 0xAA0103E0
TST_X0_X28 = 0xEA1C001F
B_NE_PLUS_12 = 0x54000061
MOV_X0_6 = 0xD28000C0
CBZ_X0_PLUS_8 = 0xB4000040
UDF = 0x00000000
CMP_X0_10 = 0xF100281F
CSEL_X0_X0_X1_NE = 0x9A811000


def assemble(*words):
    """
    Pack instruction words into code bytes.

    Args:
        words (int): Little-endian instruction words, in order.

    Returns:
        bytes: The code.
    """
    return b''.join(struct.pack('<I', word) for word in words)


class StandInStubs(object):
    """
    A stub map for synthetic code, which has no shared code.
    """

    def __init__(self):
        """
        Hold empty engine tables.
        """
        self.tables = EngineTables.__new__(EngineTables)
        self.tables.instance_members = {}
        self.listed = {}

    def is_shared(self, offset):
        """
        Whether an offset is in shared code.

        Args:
            offset (int): Code offset.

        Returns:
            bool: Always False.
        """
        return False


class StandInFunctions(object):
    """
    A function table that knows no functions.
    """

    def function(self, function_id):
        """
        Look up a function.

        Args:
            function_id (int): Function number.

        Returns:
            None: No function is known.
        """
        return None


class StandInContext(object):
    """
    Just enough of a `ProgramContext` to lift synthetic units.
    """

    def __init__(self, code):
        """
        Hold the code.

        Args:
            code (bytes): The synthetic code part.
        """
        self.code = code
        self.stubs = StandInStubs()
        self.functions = StandInFunctions()

    def unit_at_start(self, offset):
        """
        The unit that starts at an offset.

        Args:
            offset (int): Code offset.

        Returns:
            None: Synthetic code has one unit and no calls between units.
        """
        return None


def lift_words(*words):
    """
    Lift hand-assembled words as one unit.

    Args:
        words (int): Instruction words of the unit.

    Returns:
        str: The rendered function.
    """
    code = assemble(*words)
    lifter = Arm64FunctionLifter(StandInContext(code))
    return render_function(lifter.lift_unit(Unit(0, 0, len(code), None, None)))


class StateTests(unittest.TestCase):
    """
    Register reads and writes of the AArch64 machine state.
    """

    def test_canonical_names(self):
        """
        `w` names and `x` names share a register; vector names share a register by number.
        """
        self.assertEqual(canonical('w3'), 'x3')
        self.assertEqual(canonical('d0'), 'v0')
        self.assertEqual(canonical('wzr'), 'xzr')

    def test_word_writes_zero_extend(self):
        """
        Writing a `w` register clears the upper half of the `x` register.
        """
        state = MachineState()
        state.set('w0', 0xFFFFFFFFFFFFFFFF)
        self.assertEqual(state.get('x0'), 0xFFFFFFFF)

    def test_pinned_registers(self):
        """
        The zero register reads zero, x26 is the instance and writes to pinned registers are ignored.
        """
        state = MachineState()
        self.assertEqual(state.get('xzr'), 0)
        self.assertIsInstance(state.get('x26'), InstanceAddress)
        state.set('x27', 5)
        self.assertNotEqual(state.get('x27'), 5)

    def test_clobber_forgets_flags(self):
        """
        A call forgets the caller-saved registers and the flags.
        """
        state = MachineState()
        state.set('x0', 1)
        state.set('x19', 2)
        state.flags = ('cmp', Name('a'), Name('b'))
        state.clobber()
        self.assertFalse(state.known('x0'))
        self.assertEqual(state.get('x19'), 2)
        self.assertIsNone(state.flags)


class ConditionTests(unittest.TestCase):
    """
    Conditions of compares and of the compare-and-branch forms.
    """

    def test_signed_compare(self):
        """
        `cmp` then `b.lt` is a less-than test.
        """
        test = condition_of(('cmp', Name('a'), Name('b')), 'lt')
        self.assertIsInstance(test, Binary)
        self.assertEqual(test.operator, '<')

    def test_compare_and_branch(self):
        """
        `cbz` tests for zero, `cbnz` for non-zero and `tbnz` of the sign bit for a negative value.
        """
        value = Raw('a0', pure=True)
        self.assertIsInstance(compare_branch_condition('cbz', value), Unary)
        self.assertIs(compare_branch_condition('cbnz', value), value)
        sign = compare_branch_condition('tbnz', value, 63)
        self.assertEqual(sign.operator, '<')


class ControlFlowTests(unittest.TestCase):
    """
    Blocks and edges of hand-assembled units.
    """

    def test_conditional_branch_splits(self):
        """
        A conditional branch ends a block with the taken edge first and the fallthrough second.
        """
        code = assemble(CMP_X0_X1, B_GE_PLUS_8, MOV_X0_X1, RET)
        flow = Arm64ControlFlow(code, 0, len(code))
        self.assertEqual(flow.blocks[0].successors, (12, 8))
        self.assertEqual(flow.blocks[0].kind, 'branch')

    def test_trap_ends_block(self):
        """
        `udf` ends a block without successors.
        """
        code = assemble(UDF, RET)
        flow = Arm64ControlFlow(code, 0, len(code))
        self.assertEqual(flow.blocks[0].kind, 'trap')
        self.assertEqual(flow.blocks[0].successors, ())

    def test_cell_guard_is_slow(self):
        """
        `tst x0, x28` then `b.ne` leaves for a slow path, which is skipped.
        """
        code = assemble(TST_X0_X28, B_NE_PLUS_12, MOV_X0_6, RET, UDF)
        flow = Arm64ControlFlow(code, 0, len(code))
        self.assertEqual(slow_edges(flow, None), {(0, 16)})


class LiftTests(unittest.TestCase):
    """
    Small units lifted end to end.
    """

    def test_arithmetic(self):
        """
        Adding the first two arguments returns their sum.
        """
        text = lift_words(ADD_X0_X0_X1, RET)
        self.assertIn('return a0 + a1', text)

    def test_conditional(self):
        """
        A compare and branch around a move becomes a conditional.
        """
        text = lift_words(CMP_X0_X1, B_GE_PLUS_8, MOV_X0_X1, RET)
        self.assertIn('return a0 >= a1 ? a0 : a1;', text)

    def test_select(self):
        """
        `csel` after a compare becomes a conditional expression.
        """
        text = lift_words(CMP_X0_10, CSEL_X0_X0_X1_NE, RET)
        self.assertIn('?', text)

    def test_guard_skipped(self):
        """
        The slow path behind a cell guard does not appear in the output.
        """
        text = lift_words(TST_X0_X28, B_NE_PLUS_12, MOV_X0_6, RET, UDF)
        self.assertNotIn('unreachable', text)
        self.assertIn('return false', text)


class RealBuildTests(unittest.TestCase):
    """
    Units of the ARM64 Claude Code builds, lifted without failures and with recovered names.
    """

    def lift_sample(self, path):
        """
        Lift a sample of units of one build.

        Args:
            path (str): Path of the executable.

        Returns:
            tuple: (rendered functions, failures).
        """
        with open(path, 'rb') as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                section, _, _ = unbuned.find_bun_section_any(data)
                location = bunaot.find_image(data, section.file_offset, section.file_offset + section.size)
                context = ProgramContext(bunaot.Image(data, location.offset))
                self.assertEqual(context.architecture, ARM64)
                lifter = Arm64FunctionLifter(context)
                units = context.functions.units
                chooser = random.Random(SAMPLE_SEED)
                texts = []
                failures = []
                for index in chooser.sample(range(len(units)), min(SAMPLE_UNITS, len(units))):
                    try:
                        texts.append(render_function(lifter.lift_unit(units[index])))
                    except Exception as error:
                        failures.append((index, error))
                return texts, failures
            finally:
                data.close()

    def check_build(self, name):
        """
        Lift a sample of one build and check the result.

        Args:
            name (str): Build name under the build root.
        """
        path = BUILD_PATHS[name]
        if not os.path.exists(path):
            self.skipTest('{} is not available under {}'.format(name, BUILD_ROOT))
        texts, failures = self.lift_sample(path)
        self.assertEqual(failures, [])
        joined = '\n'.join(texts)
        self.assertRegex(joined, re.compile(r'\.[A-Za-z_$][A-Za-z0-9_$]{3,}\b'))
        self.assertRegex(joined, re.compile(r'"[^"\n]{2,}"'))
        self.assertIn('throw new TypeError(', joined)
        self.assertRegex(joined, re.compile(r'\bf\d+\('))

    def test_linux(self):
        """
        The Linux ARM64 build, with its 64 KiB page layout.
        """
        self.check_build('linux-arm64')

    def test_darwin(self):
        """
        The macOS ARM64 build.
        """
        self.check_build('darwin-arm64')

    def test_windows(self):
        """
        The Windows ARM64 build.
        """
        self.check_build('win32-arm64')


if __name__ == '__main__':
    unittest.main()
