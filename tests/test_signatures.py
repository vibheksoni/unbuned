import contextlib
import importlib.util
import io
import os
import tempfile
import unittest

from unbuned.bunaot.engine import StubKey, tables_for
from unbuned.bunaot.engine.stub_key import GENERAL_PURPOSE_REGISTERS
from unbuned.bunaot.lift import signatures, signatures_data_v6, signatures_specs

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPOSITORY, 'tools')
CLAUDE_PATH = 'C:/Users/win/.local/bin/claude.exe'
ENGINE_SOURCE = 'C:/Users/win/.cache/unbuned-ref/webkit/Source/JavaScriptCore/aot'
ENGINE_SOURCE_V8 = 'C:/Users/win/.cache/unbuned-ref/webkit-f8/Source/JavaScriptCore/aot'
ENGINE_SOURCES = {6: ENGINE_SOURCE, 8: ENGINE_SOURCE_V8}
NEW_FAMILIES_OF_FORMAT_8 = (
    'CallHostFunctionLookingUpBoxedCall',
    'CallHostFunctionWithExecutable',
    'CallValueCellBehindSlimTest',
    'StepNativeIteratorFrontEnd',
)
FORM_SHIFT = 48
COUNT_SHIFT = 42
REGISTER_SHIFT = 33
FAMILY_SHIFT = 55
HAS_IMMEDIATE = 1 << 32
ARGUMENT_REGISTERS = ('rdi', 'rsi', 'rdx', 'rcx')


def load_tool(name):
    """
    Load a script of the tools directory as a module, without putting the directory on the path.

    Args:
        name (str): The script's file name without extension.

    Returns:
        module: The loaded module.
    """
    spec = importlib.util.spec_from_file_location(name, os.path.join(TOOLS, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def family_names(format_version=6):
    """
    List the stub family names of a format in the engine's order.

    Args:
        format_version (int): Image format version, 6 by default.

    Returns:
        list: The names.
    """
    return [family.name for family in tables_for(format_version).stub_families]


def make_key(family_name, form=0, count=0, register=None, immediate=None):
    """
    Build the key of a family from its fields, as the image would carry it.

    Args:
        family_name (str): The family's name.
        form (int): The form field.
        count (int): The count field.
        register (str|None): The operand register, such as `rax`, or None for no operand register.
        immediate (int|None): The immediate, or None for a key without one.

    Returns:
        StubKey: The key, decoded against the format 6 tables.
    """
    bits = (family_names().index(family_name) + 1) << FAMILY_SHIFT
    bits |= form << FORM_SHIFT
    bits |= count << COUNT_SHIFT
    if register is not None:
        bits |= (GENERAL_PURPOSE_REGISTERS.index(register) + 1) << REGISTER_SHIFT
    if immediate is not None:
        bits |= HAS_IMMEDIATE | immediate
    return StubKey(bits, tables_for(6))


def form_index(family_name, form_name):
    """
    Give the index of a form in the form list of a family.

    Args:
        family_name (str): The family's name.
        form_name (str): The form's name, such as `ArrayPush`.

    Returns:
        int: The index of the form in the family's form list.
    """
    family = next(item for item in tables_for(6).stub_families if item.name == family_name)
    return family.forms.index(form_name)


def table_form(method, comparison):
    """
    Give the form of a table method call, as the engine encodes it.

    Args:
        method (str): The table method, such as `MapSet`.
        comparison (str): The key comparison name, such as `Bits`.

    Returns:
        int: The form index of `CallMethodOfTable` for the method and comparison.
    """
    return signatures_data_v6.TABLE_METHODS.index(method) * 3 + ['AnyValue', 'Bits', 'String'].index(comparison)


class SignatureDataTests(unittest.TestCase):
    def test_every_family_has_a_recipe_or_a_reason(self):
        for version, module in signatures.RECIPE_MODULES.items():
            names = set(family_names(version))
            recipes = set(module.RECIPES)
            reasons = set(module.UNRESOLVED)
            self.assertEqual(recipes | reasons, names, version)
            self.assertEqual(recipes & reasons, set(), version)

    def test_recipes_have_the_shape_the_evaluator_writes(self):
        for version, module in signatures.RECIPE_MODULES.items():
            for name, recipe in module.RECIPES.items():
                self.assertEqual(len(recipe), 7, (version, name))
                self.assertIsInstance(recipe[0], bool, (version, name))
                self.assertIn(recipe[3], (None, 'GPR', 'FPR', 'Flags'), (version, name))
                for operand in recipe[1]:
                    self.assertEqual(len(operand), 3, (version, name))

    def test_every_spec_names_a_recipe(self):
        for version, module in signatures.RECIPE_MODULES.items():
            for name in signatures_specs.SPECS:
                self.assertIn(name, module.RECIPES, version)

    def test_table_methods_follow_the_engine_enum(self):
        for module in signatures.RECIPE_MODULES.values():
            self.assertEqual(
                module.TABLE_METHODS,
                ('MapDelete', 'MapGet', 'MapHas', 'MapSet', 'SetAdd', 'SetDelete', 'SetHas'),
            )

    def test_each_format_has_the_recipes_of_its_own_engine(self):
        """
        Format 8 names families that format 6 lacks, and only its recipes know them.
        """
        self.assertEqual(signatures.recipes_for(6).ENGINE_COMMIT, tables_for(6).commit)
        self.assertEqual(signatures.recipes_for(8).ENGINE_COMMIT, tables_for(8).commit)
        for name in NEW_FAMILIES_OF_FORMAT_8:
            self.assertNotIn(name, family_names(6))
            self.assertIn(name, family_names(8))
            self.assertNotIn(name, signatures.recipes_for(6).RECIPES)
            self.assertNotIn(name, signatures.recipes_for(6).UNRESOLVED)
        self.assertIn('CallValueCellBehindSlimTest', signatures.recipes_for(8).RECIPES)
        with self.assertRaises(KeyError):
            signatures.recipes_for(7)

    def test_a_key_of_format_8_reads_the_recipe_of_format_8(self):
        """
        A family whose number moved in format 8 still finds its own recipe.
        """
        tables = tables_for(8)
        names = family_names(8)
        bits = (names.index('CallHostFunctionWithExecutable') + 1) << FAMILY_SHIFT
        signature = signatures.signature_of(StubKey(bits, tables))
        self.assertIsNotNone(signature)
        self.assertEqual(signature.family, 'CallHostFunctionWithExecutable')
        self.assertEqual(signature.result, 'rax')


class SignatureApiTests(unittest.TestCase):
    def test_a_site_call_takes_the_receiver_in_rax_and_the_site_in_r10(self):
        signature = signatures.signature_of(make_key('CallMethodAtSite', form=0, count=2, immediate=0x15b46dc))
        self.assertEqual(signature.family, 'CallMethodAtSite')
        self.assertEqual(signature.inputs, {'this': 'rax', 'immediate': 'r10'})
        self.assertEqual(signature.arguments, ('rdi', 'rsi'))
        self.assertEqual(signature.result, 'rax')
        self.assertEqual(signature.clobbers, 'call')
        self.assertEqual(signature.template, '{this}.{name}({arguments})')
        self.assertEqual(signature.details['immediate_meaning'], 'site')
        self.assertEqual(signature.details['name_source'], 'site')

    def test_a_value_call_takes_the_callee_in_r8_and_names_rdx_as_the_other_receiver(self):
        signature = signatures.signature_of(make_key('CallValue', form=0, count=3))
        self.assertEqual(signature.inputs, {'this': 'rax', 'callee': 'r8'})
        self.assertEqual(signature.arguments, ('rdi', 'rsi', 'rdx'))
        self.assertEqual(signature.details['receiver_alternative'], 'rdx')
        self.assertEqual(signature.template, '{callee}.call({this}, {arguments})')

    def test_a_value_call_without_this_has_no_receiver(self):
        signature = signatures.signature_of(make_key('CallValueWithoutThis', count=1))
        self.assertEqual(signature.inputs, {'callee': 'r8'})
        self.assertEqual(signature.arguments, ('rdi',))
        self.assertEqual(signature.template, '{callee}({arguments})')

    def test_a_table_method_takes_its_owner_in_r8_and_its_key_and_value_in_rdi_and_rsi(self):
        set_key = signatures.signature_of(make_key('CallMethodOfTable', form=table_form('MapSet', 'Bits'), immediate=825))
        self.assertEqual(set_key.inputs, {'owner': 'r8'})
        self.assertEqual(set_key.arguments, ('rdi', 'rsi'))
        self.assertEqual(set_key.details['method'], 'set')
        self.assertEqual(set_key.details['immediate_value'], 825)
        get_key = signatures.signature_of(make_key('CallMethodOfTable', form=table_form('MapGet', 'Bits'), immediate=825))
        self.assertEqual(get_key.arguments, ('rdi',))
        self.assertEqual(get_key.details['method'], 'get')

    def test_a_construct_takes_a_variable_count_in_r10_and_spills_arguments(self):
        signature = signatures.signature_of(make_key('ConstructValue', form=0))
        self.assertEqual(signature.inputs, {'callee': 'r8', 'count': 'r10'})
        self.assertEqual(signature.arguments, ARGUMENT_REGISTERS + ('stack',))
        self.assertEqual(signature.details['count_register'], 'r10')

    def test_an_array_list_call_passes_the_array_in_rdi(self):
        signature = signatures.signature_of(make_key('CallWithArray'))
        self.assertEqual(signature.inputs, {'this': 'rax', 'callee': 'r8', 'array': 'rdi'})
        self.assertEqual(signature.arguments, ())
        self.assertEqual(signature.template, '{callee}.apply({this}, {array})')

    def test_a_key_that_carries_its_immediate_takes_no_register_for_it(self):
        signature = signatures.signature_of(make_key('CallMethodOfBuiltinClass', form=form_index('CallMethodOfBuiltinClass', 'ArrayPush'), count=1, immediate=1209))
        self.assertNotIn('immediate', signature.inputs)
        self.assertEqual(signature.details['immediate_value'], 1209)
        self.assertEqual(signature.details['method'], 'ArrayPush')
        self.assertEqual(signature.template, '{this}.{method}({arguments})')

    def test_more_than_four_arguments_spill_to_the_stack(self):
        signature = signatures.signature_of(make_key('CallMethodAtSite', form=0, count=5, immediate=0x10))
        self.assertEqual(signature.arguments, ARGUMENT_REGISTERS + ('stack',))

    def test_a_family_without_a_recipe_has_no_signature(self):
        self.assertIsNone(signatures.signature_of(make_key('AllocateCell', count=1)))

    def test_a_key_without_a_family_has_no_signature(self):
        self.assertIsNone(signatures.signature_of(StubKey(0, tables_for(6))))

    def test_a_family_without_a_spec_gets_the_generic_template(self):
        name = next(item for item in signatures_data_v6.RECIPES if item not in signatures_specs.SPECS)
        signature = signatures.signature_of(make_key(name))
        self.assertEqual(signature.template, '{family}({arguments})')
        self.assertEqual(signature.details['spec'], 'generic')

    def test_every_called_family_gets_a_signature_for_every_count_it_allows(self):
        tables = tables_for(6)
        for family in tables.stub_families:
            if family.name not in signatures_specs.SPECS:
                continue
            for count in range(family.min_count, family.max_count + 1):
                signature = signatures.signature_of(make_key(family.name, count=count))
                self.assertIsNotNone(signature, family.name)


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """
        Load the generator script once for the tests of the class.

        Args:
            cls (type): The test class that receives the loaded module.
        """
        cls.generator = load_tool('generate_stub_signatures')

    def test_statements_and_conditionals_are_split(self):
        items = self.generator.split_statements('a(); if constexpr (isX86_64()) { b(); } c();')
        self.assertEqual(items[0], ('statement', 'a()'))
        self.assertEqual(items[1][0], 'if')
        self.assertEqual(items[1][1], 'isX86_64()')
        self.assertEqual(items[1][2], [('statement', 'b()')])
        self.assertEqual(items[2], ('statement', 'c()'))

    def test_an_else_branch_is_refused(self):
        with self.assertRaises(self.generator.UnsupportedSignature):
            self.generator.split_statements('if (x) { a(); } else { b(); }')

    def test_a_delegating_signature_resolves_its_registers_and_condition(self):
        registers = {'A0': 'rdi', 'T9': 'r10'}
        body = (
            'StubSignature signature = callConventionSignature({ StubRegister::A0 }); '
            'if (tableMethodOf(key) == TableMethod::MapSet) signature.addOperand(argumentGPR(1)); '
            'signature.immediate = gprOf(slotNameRegister); return signature;'
        )
        evaluator = self.generator.Evaluator({'signatureOfDemo': ([], body, 'demo')}, {}, registers)
        recipe = evaluator.family_signature('Demo', 'key').recipe()
        self.assertEqual(recipe.convention, True)
        self.assertEqual(recipe.operands, (('A0', 'rdi', None), ('argument1', 'rsi', ('table_method', 'MapSet'))))
        self.assertEqual(recipe.immediate, ('immediate', 'r10', None))
        self.assertEqual(recipe.result, 'GPR')

    def test_a_key_builder_gives_its_family_and_count(self):
        sources = {'header.h': 'constexpr StubKey callValue(unsigned count, CallPosition position = CallPosition::Ordinary) { return StubKey(StubFamily::CallValue).withCount(count).withForm(static_cast<uint8_t>(position)); }'}
        builders = self.generator.key_builders(sources)
        self.assertEqual(builders['callValue'], (['count', 'position'], 'CallValue', 'key'))
        evaluator = self.generator.Evaluator({}, builders, {})
        self.assertEqual(evaluator.builder_call('callValue(key.count())'), ('CallValue', 'key'))
        self.assertEqual(evaluator.builder_call('callValue(3)'), ('CallValue', 3))

    def test_a_missing_register_definition_stops_the_generation(self):
        sources = {'stubs/AOTConvention.h': 'nothing here'}
        with self.assertRaises(SystemExit):
            self.generator.check_definitions('C:/unused', sources)


class GeneratedDataTests(unittest.TestCase):
    def test_the_committed_data_is_what_the_generator_writes_from_the_source(self):
        """
        Each version's module is what the generator writes from that version's engine source.
        """
        generator = load_tool('generate_stub_signatures')
        checked = 0
        for version, source in sorted(ENGINE_SOURCES.items()):
            if not os.path.isdir(source):
                continue
            with tempfile.TemporaryDirectory() as directory:
                output = os.path.join(directory, 'signatures_data.py')
                arguments = ['--webkit', source, '--version', str(version), '--output', output]
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(generator.main(arguments), 0)
                with open(output, encoding='utf-8') as handle:
                    written = handle.read()
            name = 'signatures_data_v{}.py'.format(version)
            with open(os.path.join(REPOSITORY, 'unbuned', 'bunaot', 'lift', name), encoding='utf-8') as handle:
                self.assertEqual(handle.read(), written, version)
            checked += 1
        if not checked:
            self.skipTest('no engine source checkout is present')


@unittest.skipUnless(os.path.exists(CLAUDE_PATH), 'claude.exe is not present')
class RealBinaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """
        Load the verifier and read claude.exe once for the tests of the class.

        Args:
            cls (type): The test class that receives the verifier and its image.
        """
        cls.verifier_module = load_tool('verify_stub_signatures')
        cls.verifier = cls.verifier_module.Verifier(CLAUDE_PATH)

    def test_register_claims_hold_on_sampled_call_sites(self):
        names = ('CallMethodAtSite', 'CallValue', 'CallMethodOfTable', 'ConstructValue')
        floors = {
            'CallMethodAtSite': {'this': 0.95, 'immediate': 0.95},
            'CallValue': {'this': 0.95, 'callee': 0.85},
            'CallMethodOfTable': {'owner': 0.9},
            'ConstructValue': {'count': 0.95},
        }
        sample = self.verifier_module.sample_calls(self.verifier, set(names), 25, 7)
        for name in names:
            result = self.verifier_module.check_family(self.verifier, name, sample[name])
            self.assertGreater(result['sites'], 0, name)
            for role, floor in floors[name].items():
                claimed = result['claims'][role]
                self.assertGreater(claimed, 0, '{} {}'.format(name, role))
                self.assertGreaterEqual(result['roles'][role] / claimed, floor, '{} {}'.format(name, role))

    def test_site_numbers_of_call_method_at_site_resolve_to_names(self):
        sample = self.verifier_module.sample_calls(self.verifier, {'CallMethodAtSite'}, 25, 7)['CallMethodAtSite']
        result = self.verifier_module.check_family(self.verifier, 'CallMethodAtSite', sample)
        resolved = [name for name in result['names'] if name]
        self.assertGreaterEqual(len(resolved), 4)
        self.assertTrue(all(name.isidentifier() for name in resolved))

    def test_the_convention_flags_of_the_image_agree_with_the_recipes(self):
        compared, disagree, _ = self.verifier_module.convention_report(self.verifier)
        self.assertGreater(compared, 1000)
        self.assertEqual(disagree, 0)


if __name__ == '__main__':
    unittest.main()
