"""
Tests for lifting compiled AOT functions to JavaScript.

The synthetic tests cover the pieces that do not need an image: call
templates, tidying of lifted bodies, boxed values, the names of stub
operations and the processor of a container. The real-binary tests lift
units of the installed claude.exe and check that nothing fails and that
recovered names appear.
"""

import mmap
import struct
import unittest
from pathlib import Path

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.architecture import ARM64, X86_64, detect_architecture
from unbuned.bunaot.lift.cleanup import clean
from unbuned.bunaot.lift.context import ProgramContext
from unbuned.bunaot.lift.function_lifter import FunctionLifter, UnitLifter, compressed_value, render_function
from unbuned.bunaot.lift.idioms import rewrite
from unbuned.bunaot.lift.ir import Assign, Binary, Block, Call, Declare, Do, If, Literal, Member, Name, Raw, Return, Throw, Unary
from unbuned.bunaot.lift.leaf_meaning import stub_operation
from unbuned.bunaot.lift.semantics import Semantics, simplify
from unbuned.bunaot.lift.state import MachineState
from unbuned.bunaot.lift.templates import build, method_name, static_name
from unbuned.bunaot.lift.values import as_number, as_value, boxed_constant
from unbuned.bunaot.x86 import Memory

CLAUDE_EXECUTABLE = Path.home() / '.local' / 'bin' / 'claude.exe'
SAMPLED_UNITS = 200


def render(statement):
    """
    Text of one statement.

    Args:
        statement (Statement): The statement.

    Returns:
        str: Its lines joined by newlines.
    """
    return '\n'.join(statement.lines(''))


class TemplateTests(unittest.TestCase):
    """
    Call templates of stub signatures.
    """

    def test_method_at_site(self):
        """
        A receiver, a site name and arguments make a method call.
        """
        node = build('{this}.{name}({arguments})', {'this': Name('a'), 'name': 'map', 'arguments': [Name('f')]})
        self.assertEqual(node.render(0), 'a.map(f)')

    def test_construct(self):
        """
        `new` applies to the call that follows the callee.
        """
        node = build('new {callee}({arguments})', {'callee': Name('Foo'), 'arguments': [Literal(1), Literal(2)]})
        self.assertEqual(node.render(0), 'new Foo(1, 2)')

    def test_computed_member(self):
        """
        Bracketed placeholders read a computed member.
        """
        node = build('{this}[{callee}]({arguments})', {'this': Name('o'), 'callee': Name('k'), 'arguments': []})
        self.assertEqual(node.render(0), 'o[k]()')

    def test_builtin_names(self):
        """
        Engine builtin names become JavaScript method and function names.
        """
        self.assertEqual(method_name('ArrayConcat'), 'concat')
        self.assertEqual(method_name('StringStartsWith'), 'startsWith')
        self.assertEqual(static_name('JSONStringify'), 'JSON.stringify')
        self.assertEqual(static_name('MathMax'), 'Math.max')

    def test_simplify_call_with_undefined_receiver(self):
        """
        `f.call(undefined, x)` reads as `f(x)`.
        """
        node = Call(Member(Name('f'), 'call'), [Literal(Literal.UNDEFINED), Name('x')])
        self.assertEqual(simplify(node).render(0), 'f(x)')

    def test_simplify_method_call_on_its_owner(self):
        """
        `o.m.call(o, x)` reads as `o.m(x)`.
        """
        node = Call(Member(Member(Name('o'), 'm'), 'call'), [Name('o'), Name('x')])
        self.assertEqual(simplify(node).render(0), 'o.m(x)')


class CleanupTests(unittest.TestCase):
    """
    Tidying of lifted bodies.
    """

    def test_single_use_temporary_is_folded(self):
        """
        A temporary used once by the next statement is folded into it.
        """
        body = Block([Declare('t1', Call(Name('f'), [])), Return(Member(Name('t1'), 'x'))])
        clean(body)
        self.assertEqual(render(body), 'return f().x;')

    def test_unused_temporary_keeps_its_effect(self):
        """
        An unused temporary with an effect becomes an expression statement.
        """
        body = Block([Declare('t1', Call(Name('f'), [])), Return(Literal(Literal.UNDEFINED))])
        clean(body)
        self.assertEqual(render(body), 'f();\nreturn;')

    def test_unread_join_variable_is_dropped(self):
        """
        Join variables nothing reads are removed with their declaration.
        """
        body = Block([Declare('r_rax', None, 'let'), Do(Assign(Name('r_rax'), Literal(1))), Return(Name('a0'))])
        clean(body)
        self.assertEqual(render(body), 'return a0;')

    def test_code_after_throw_is_dropped(self):
        """
        Statements after a throw are unreachable.
        """
        body = Block([Throw(Name('e')), Throw(Raw('unreachable', pure=True))])
        clean(body)
        self.assertEqual(render(body), 'throw e;')

    def test_empty_then_branch_is_inverted(self):
        """
        An `if` with only an else branch is printed with the negated test.
        """
        body = Block([If(Name('a'), Block([]), Block([Do(Call(Name('f'), []))]))])
        clean(body)
        self.assertEqual(render(body), 'if (!a) {\n  f();\n}')


class ShapeTests(unittest.TestCase):
    """
    Rewrites that give lifted bodies the shape of source code.
    """

    def test_early_exit_hoists_the_other_arm(self):
        """
        The other arm of an `if` that throws follows the `if`.
        """
        body = Block([If(Name('a'), Block([Throw(Name('e'))]), Block([Do(Call(Name('f'), [])), Return(Name('b'))]))])
        clean(body)
        self.assertEqual(render(body), 'if (a) {\n  throw e;\n}\nf();\nreturn b;')

    def test_arm_matching_the_rest_is_dropped(self):
        """
        An arm that does what the following code does is redundant.
        """
        tail = [Do(Call(Name('g'), [])), Return(Literal(Literal.UNDEFINED))]
        body = Block([If(Name('a'), Block([Do(Call(Name('g'), [])), Return(Literal(Literal.UNDEFINED))]))] + tail)
        clean(body)
        self.assertEqual(render(body), 'g();\nreturn;')

    def test_identical_arms_merge(self):
        """
        An `if` whose arms are the same is one copy of them.
        """
        body = Block([If(Name('a'), Block([Do(Call(Name('g'), []))]), Block([Do(Call(Name('g'), []))])), Return(Name('b'))])
        clean(body)
        self.assertEqual(render(body), 'g();\nreturn b;')

    def test_final_write_is_returned_directly(self):
        """
        A join variable written just before it is returned is not needed.
        """
        body = Block([Declare('r_rax', None, 'let'), Do(Assign(Name('r_rax'), Literal('x'))), Return(Name('r_rax'))])
        clean(body)
        self.assertEqual(render(body), 'return "x";')

    def test_copies_fold_their_own_temporaries(self):
        """
        Copies of the same code fold the temporaries each declares.
        """
        copy = [Declare('t1', Call(Name('f'), [])), Return(Name('t1'))]
        body = Block([If(Name('a'), Block(list(copy)))] + [Declare('t1', Call(Name('f'), [])), Return(Member(Name('t1'), 'x'))])
        clean(body)
        self.assertEqual(render(body), 'return a ? f() : f().x;')

    def test_null_mask_test(self):
        """
        A value ANDed with the not-undefined-or-null mask tests `!= null`.
        """
        mask = Raw('$instance.notUndefinedOrNullMask', pure=True)
        body = Block([If(Unary('!', Binary('&', mask, Name('a'))), Block([Throw(Name('e'))]))])
        rewrite(body)
        self.assertEqual(render(body), 'if (a == null) {\n  throw e;\n}')

    def test_compressed_reference_store(self):
        """
        A four-byte store of a cell shifted right by three stores the cell.
        """
        shifted = Binary('>>>', Name('cell'), Literal(3))
        self.assertIs(compressed_value(shifted, Memory('rdx', None, 1, 0x18, 4)).name, 'cell')
        self.assertIs(compressed_value(shifted, Memory('rdx', None, 1, 0x18, 8)), shifted)


class ValueTests(unittest.TestCase):
    """
    Boxed words and raw integers.
    """

    def test_small_constants(self):
        """
        The boxed constants read as JavaScript literals.
        """
        self.assertEqual(as_value(2).render(0), 'null')
        self.assertEqual(as_value(6).render(0), 'false')
        self.assertEqual(as_value(7).render(0), 'true')
        self.assertEqual(as_value(10).render(0), 'undefined')

    def test_int32(self):
        """
        Words tagged 0xfffe carry an int32.
        """
        self.assertEqual(boxed_constant(0xFFFE000000000000 | 0xFFFFFFFF).value, -1)
        self.assertEqual(boxed_constant(0xFFFE000000000000 | 42).value, 42)

    def test_double(self):
        """
        Doubles are stored as their bits plus 2^49.
        """
        word = struct.unpack('<Q', struct.pack('<d', 1.5))[0] + (1 << 49)
        self.assertEqual(boxed_constant(word).value, 1.5)

    def test_lone_surrogate_is_escaped(self):
        """
        A lone surrogate prints as an escape, so the text stays valid UTF-8.
        """
        text = Literal('a\udc00b').render(0)
        self.assertEqual(text, '"a\\udc00b"')
        text.encode('utf-8')

    def test_raw_index(self):
        """
        Raw integers used as numbers are not read as boxed constants.
        """
        self.assertEqual(as_number(2).render(0), '2')


class StubOperationTests(unittest.TestCase):
    """
    Operation names from stub map names.
    """

    def test_leading_operation(self):
        """
        The leading operation names the stub, without address or helpers.
        """
        self.assertEqual(stub_operation('SetAdd@7a31b'), 'SetAdd')
        self.assertEqual(stub_operation('PutByIdAndCache_BarrierSlow@1234'), 'PutByIdAndCache')

    def test_anonymous_and_barrier_stubs(self):
        """
        Anonymous stubs and barrier helpers name no operation.
        """
        self.assertIsNone(stub_operation('stub@2bd9a'))
        self.assertIsNone(stub_operation('BarrierSlow_DidCreateFieldAt@d192c'))
        self.assertIsNone(stub_operation('HandleException@46'))



class FakeTemporaries(object):
    """
    Hands out temporary names for the store tests.
    """

    def __init__(self):
        """
        Start the count.
        """
        self.count = 0

    def temporary(self):
        """
        Name a new temporary.

        Returns:
            str: The name.
        """
        self.count += 1
        return 't{}'.format(self.count)


class StoreTests(unittest.TestCase):
    """
    Values that read a field are kept before the field is written.
    """

    def test_read_modify_write_keeps_the_new_value(self):
        """
        The incremented value is declared before the write, so later uses read
        the temporary and not the field the write changed.
        """
        place = Member(Name('a0'), '_18')
        increment = Binary('+', Member(Name('a0'), '_18'), Literal(1))
        state = MachineState({'rdx': increment, 'rcx': Name('x')})
        out = Block()
        value = UnitLifter.settle_reads(FakeTemporaries(), place, increment, state, out)
        self.assertEqual(render(out), 'const t1 = a0._18 + 1;')
        self.assertEqual(value.render(0), 't1')
        self.assertEqual(state.get('rdx').render(0), 't1')
        self.assertEqual(state.get('rcx').render(0), 'x')

    def test_values_that_do_not_read_the_field_stay(self):
        """
        A value that reads another field is left in place.
        """
        place = Member(Name('a0'), '_18')
        other = Binary('+', Member(Name('a0'), '_20'), Literal(1))
        state = MachineState({'rdx': other})
        out = Block()
        value = UnitLifter.settle_reads(FakeTemporaries(), place, other, state, out)
        self.assertEqual(out.statements, [])
        self.assertIs(value, other)

class ArchitectureTests(unittest.TestCase):
    """
    Processor of a container.
    """

    def test_pe(self):
        """
        The PE machine field gives the processor.
        """
        data = bytearray(0x100)
        data[:2] = b'MZ'
        struct.pack_into('<I', data, 0x3C, 0x80)
        data[0x80:0x84] = b'PE\x00\x00'
        struct.pack_into('<H', data, 0x84, 0x8664)
        self.assertEqual(detect_architecture(bytes(data)), X86_64)
        struct.pack_into('<H', data, 0x84, 0xAA64)
        self.assertEqual(detect_architecture(bytes(data)), ARM64)

    def test_elf(self):
        """
        The ELF e_machine field gives the processor.
        """
        data = bytearray(64)
        data[:4] = b'\x7fELF'
        data[5] = 1
        struct.pack_into('<H', data, 18, 183)
        self.assertEqual(detect_architecture(bytes(data)), ARM64)

    def test_macho_and_fat(self):
        """
        The Mach-O CPU type, or that of the chosen slice, gives the processor.
        """
        thin = b'\xcf\xfa\xed\xfe' + struct.pack('<I', 0x01000007) + bytes(24)
        self.assertEqual(detect_architecture(thin), X86_64)
        fat = b'\xca\xfe\xba\xbe' + struct.pack('>I', 2)
        fat += struct.pack('>IIIII', 0x01000007, 3, 0, 0, 0) + struct.pack('>IIIII', 0x0100000C, 0, 0, 0, 0)
        self.assertEqual(detect_architecture(fat), X86_64)
        self.assertEqual(detect_architecture(fat, 0x0100000C), ARM64)

    def test_unknown(self):
        """
        Data that is no known container gives None.
        """
        self.assertIsNone(detect_architecture(bytes(64)))


@unittest.skipUnless(CLAUDE_EXECUTABLE.exists(), 'claude.exe is not installed')
class RealBinaryTests(unittest.TestCase):
    """
    Lifting units of the installed claude.exe.
    """

    @classmethod
    def setUpClass(cls):
        """
        Open the executable and lift a sample of units spread over the image.
        """
        cls.handle = open(CLAUDE_EXECUTABLE, 'rb')
        cls.data = mmap.mmap(cls.handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        cls.architecture = detect_architecture(cls.data)
        cls.context = ProgramContext(bunaot.Image(cls.data, location.offset))
        lifter = FunctionLifter(cls.context, Semantics(cls.context))
        units = cls.context.functions.units
        step = max(1, len(units) // SAMPLED_UNITS)
        cls.texts = []
        cls.failures = []
        for unit in units[::step]:
            try:
                cls.texts.append(render_function(lifter.lift_unit(unit)))
            except Exception as error:
                cls.failures.append((unit.index, repr(error)))
        cls.text = '\n'.join(cls.texts)

    @classmethod
    def tearDownClass(cls):
        """
        Close the executable.
        """
        cls.data.close()
        cls.handle.close()

    def test_processor(self):
        """
        The installed build is x86-64.
        """
        self.assertEqual(self.architecture, X86_64)

    def test_no_unit_fails(self):
        """
        Every sampled unit lifts.
        """
        self.assertEqual(self.failures, [])

    def test_functions_are_printed(self):
        """
        Every lifted unit prints as a function.
        """
        self.assertTrue(all('function' in text for text in self.texts))

    def test_names_are_recovered(self):
        """
        Lifted code carries string literals and property names from the image.
        """
        self.assertIn('"', self.text)
        self.assertRegex(self.text, r'\.[A-Za-z_$][A-Za-z0-9_$]{3,}\(')


if __name__ == '__main__':
    unittest.main()
