import importlib.util
import mmap
import os
import struct
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot import engine
from unbuned.bunaot.engine import InstanceSizes, StubKey, tables_for
from unbuned.bunaot.engine.stub_key import DEFAULT_FORMAT_VERSION

ENGINE_SOURCE_VARIABLE = 'UNBUNED_ENGINE_SOURCE'
ENGINE_SOURCE_V8_VARIABLE = 'UNBUNED_ENGINE_SOURCE_V8'
TEST_BINARY_VARIABLE = 'UNBUNED_TEST_BINARY'
REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GENERATOR_PATH = os.path.join(REPOSITORY, 'tools', 'generate_engine_tables.py')
STUB_ADDRESS_ROW = struct.Struct('<QII')
ENTRIES_USED_OFFSET = 388
TAIL_AFTER_ENTRIES = 84
NUMBER_OF_STUBS_FOUND_BY_KEY_OFFSET = 80
ABSENT_CODE_OFFSET = 0xffffffff
ZERO_SIZES = InstanceSizes(0, 0, 0, 0, 0)


def load_generator():
    """
    Load the table generator as a module without running it.

    Returns:
        module: The generator module.
    """
    spec = importlib.util.spec_from_file_location('generate_engine_tables', GENERATOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def key_bits(tables, family_name, form=0, count=0, register=0, frame=0, immediate=None):
    """
    Build the bits of a stub key from its parts, the way the engine packs them.

    Args:
        tables (EngineTables): Tables that name the family.
        family_name (str): Name of the family.
        form (int): Form index.
        count (int): Count field.
        register (int): Operand register field, which is the register index plus one.
        frame (int): Caller frame field.
        immediate (int|None): Immediate, or None for a key without one.

    Returns:
        int: The 64-bit key.
    """
    family = [index for index, row in enumerate(tables.stub_families) if row.name == family_name][0]
    bits = (family + 1) << 55 | form << 48 | count << 42 | frame << 39 | register << 33
    if immediate is not None:
        bits |= 1 << 32 | immediate
    return bits


class EngineTableTests(unittest.TestCase):
    """
    Tests of the generated tables and of the layout rules that read them.
    """

    def setUp(self):
        """
        Load the tables of format 6.
        """
        self.tables = tables_for(6)

    def test_counts_match_the_engine(self):
        """
        The families, forms, front ends and runtime table entries match the engine's counts.
        """
        self.assertEqual(len(self.tables.stub_families), 378)
        self.assertEqual(sum(len(row.forms) for row in self.tables.stub_families), 2128)
        self.assertEqual(len(self.tables.front_end_rows), 8)
        self.assertEqual(len(self.tables.runtime_entries), 651)
        self.assertEqual(len(self.tables.commit), 40)

    def test_entries_follow_the_order_of_the_runtime_table(self):
        """
        Runtime operations come first, then the outside-schema entries, thunk, pointers and raw front ends.
        """
        entries = self.tables.runtime_entries
        self.assertEqual(entries[0], 'operationAOTScopeHasBinding')
        self.assertEqual(entries[623], 'operationArrayIndexOfValueInt32OrContiguous')
        self.assertEqual(entries[628], 'HandleException')
        self.assertEqual(entries[629], 'CallLinkInfoForCall')
        self.assertEqual(entries[643], 'RawToString')
        self.assertEqual(entries[-1], 'RawNewArray')
        self.assertEqual(len(set(entries)), len(entries))

    def test_families_keep_every_column(self):
        """
        A family row keeps its kind, forms, axes, count range, ISA and the remaining columns.
        """
        family = self.tables.stub_families[0]
        self.assertEqual(family.name, 'CallOperation')
        self.assertEqual(family.kind, 'CalledByCode')
        self.assertEqual(family.forms[0], 'ValueWithInstance')
        self.assertEqual(family.axes, ('FormAxis', 'ImmediateAxis'))
        self.assertEqual((family.min_count, family.max_count), (0, 0))
        self.assertEqual(family.isa, 'AllISAs')
        self.assertEqual(family.columns[-1], 'CallOperation')
        self.assertEqual(len(family.columns), 7)

    def test_macro_forms_expand_and_count_expressions_resolve(self):
        """
        Forms named by a macro expand in place, and count expressions resolve for x86-64.
        """
        boxed = [row for row in self.tables.stub_families if row.name == 'CallBoxedBuiltin'][0]
        self.assertIn('ArrayConcat', boxed.forms)
        self.assertEqual(boxed.max_count, 4)
        resolve = [row for row in self.tables.stub_families if row.name == 'ResolveCallValue'][0]
        self.assertEqual((resolve.min_count, resolve.max_count), (0, 5))
        subtract = [row for row in self.tables.stub_families if row.name == 'CallWithWordsAndArray'][0]
        self.assertEqual((subtract.min_count, subtract.max_count), (1, 3))
        closure = [row for row in self.tables.stub_families if row.name == 'NewClosure'][0]
        self.assertEqual(closure.max_count, 2)
        throws = [row for row in self.tables.stub_families if row.name == 'ThrowAtFault'][0]
        self.assertEqual(throws.axes, ('CallerFrameAxis', 'NeverReturns'))
        self.assertEqual(throws.forms, ())

    def test_tables_are_refused_for_unknown_versions(self):
        """
        Asking for a format version without generated tables raises KeyError.
        """
        with self.assertRaises(KeyError):
            tables_for(7)

    def test_instance_members_follow_the_structs(self):
        """
        Members of the header and the prefix sit where the struct layouts put them.
        """
        members = self.tables.instance_members
        self.assertEqual(members['runtimeTable'], 0x0)
        self.assertEqual(members['stackMirror'], 0x18)
        self.assertEqual(members['barrierThreshold'], 0x38)
        self.assertEqual(members['numberTag'], 0x60)
        self.assertEqual(members['notCellMask'], 0x68)
        self.assertEqual(members['typeStrings'], 0x88)
        self.assertEqual(members['emptyString'], -0x8)
        self.assertEqual(members['notUndefinedOrNullMask'], -0x28)
        self.assertEqual(len(members), 44)

    def test_string_cells_start_at_0x60000_with_16_kb_pages(self):
        """
        The first string cell lies at 384 KB, the layout of the 16 KB page case.
        """
        self.assertEqual(self.tables.constant('largestPageSize'), 0x4000)
        self.assertEqual(self.tables.string_cell_offset(0), 0x60000)
        self.assertEqual(self.tables.bytes_reserved_from_instance(ZERO_SIZES), 0x60000)

    def test_variable_parts_follow_their_formulas(self):
        """
        Statics, cards, global bindings and the method table sit where the layout rules put them.
        """
        self.assertEqual(self.tables.statics_offset(ZERO_SIZES), -(0x100000 + 0x10000))
        self.assertEqual(self.tables.cards_offset(ZERO_SIZES), -(0x100000 + 0x10000) - (0x10000 >> 8))
        sizes = InstanceSizes(4096, 3, 2, 5, 100)
        self.assertEqual(self.tables.global_bindings_offset(sizes), 0x60010)
        self.assertEqual(self.tables.method_table_offset(sizes), 0x64000)
        self.assertEqual(self.tables.site_cache_offset(sizes, 1), self.tables.site_cache_offset(sizes, 0) + 16)
        self.assertLess(self.tables.cards_offset(sizes), self.tables.statics_offset(sizes))
        self.assertLess(self.tables.statics_offset(sizes), 0)

    def test_key_fields_decode_from_their_bits(self):
        """
        Every field of a key comes back from the bit positions that the engine uses.
        """
        bits = key_bits(self.tables, 'CallBoxedBuiltin', form=1, count=5, register=2, frame=2, immediate=0x1234)
        key = StubKey(bits, self.tables)
        self.assertEqual(key.family.name, 'CallBoxedBuiltin')
        names = [row.name for row in self.tables.stub_families]
        self.assertEqual(key.family_index, names.index('CallBoxedBuiltin'))
        self.assertEqual(key.form, 1)
        self.assertEqual(key.form_name, self.tables.stub_families[key.family_index].forms[1])
        self.assertEqual(key.count, 5)
        self.assertEqual(key.caller_frame, 'StubFrame')
        self.assertEqual(key.operand_register, 'rcx')
        self.assertEqual(key.immediate, 0x1234)

    def test_absent_immediate_and_register_read_as_none(self):
        """
        A key without the has-immediate bit or a register field reports neither.
        """
        key = StubKey(key_bits(self.tables, 'CallMethodOfTable', form=1, count=3), self.tables)
        self.assertIsNone(key.immediate)
        self.assertIsNone(key.operand_register)
        self.assertEqual(key.caller_frame, 'HasFrame')

    def test_names_read_as_family_form_count_and_register(self):
        """
        The readable name joins the family, form, count and register that the key names.
        """
        table_key = StubKey(key_bits(self.tables, 'CallMethodOfTable', form=1, count=3), self.tables)
        self.assertEqual(table_key.name(), 'CallMethodOfTable_MapDeleteString_n3')
        constant = StubKey(key_bits(self.tables, 'CreateConstant', form=0, register=2), self.tables)
        self.assertEqual(constant.name(), 'CreateConstant_String_rcx')

    def test_keys_outside_the_family_table_are_unknown(self):
        """
        A key without a family, or with one past the table, has no family and a placeholder name.
        """
        none = StubKey(0, self.tables)
        self.assertIsNone(none.family)
        self.assertIsNone(none.family_index)
        self.assertTrue(none.name().startswith('UnknownFamily'))
        past = StubKey(len(self.tables.stub_families) + 1 << 55, self.tables)
        self.assertIsNone(past.family)

    def test_bits_outside_64_bits_are_refused(self):
        """
        A key that does not fit in 64 bits is refused.
        """
        with self.assertRaises(ValueError):
            StubKey(1 << 64, self.tables)

    def test_default_tables_are_format_six(self):
        """
        A key without tables is read with the tables of format 6.
        """
        self.assertIs(StubKey(0).tables, tables_for(6))
        self.assertEqual(DEFAULT_FORMAT_VERSION, 6)


class FormatEightTableTests(unittest.TestCase):
    """
    Tests of the tables of format 8, which Bun 1.5.0 writes.
    """

    def setUp(self):
        """
        Load the tables of format 8.
        """
        self.tables = tables_for(8)

    def test_counts_match_the_engine(self):
        """
        The families, forms, front ends and runtime table entries match the counts of engine 98ba5155.
        """
        self.assertEqual(self.tables.commit, '98ba5155977261a0fdb17431816ab17b7fff031b')
        self.assertEqual(len(self.tables.stub_families), 382)
        self.assertEqual(sum(len(row.forms) for row in self.tables.stub_families), 2130)
        self.assertEqual(len(self.tables.front_end_rows), 9)
        self.assertEqual(len(self.tables.runtime_entries), 655)

    def test_new_entries_move_the_numbers_after_them(self):
        """
        Entries added in format 8 take numbers, so every later entry is numbered differently than in format 6.
        """
        entries = self.tables.runtime_entries
        self.assertEqual(entries[0], 'operationAOTScopeHasBinding')
        self.assertEqual(entries[16:18], ('operationAOTDefineAccessorsOfLiteral', 'operationAOTDefineAccessorsInSlots'))
        self.assertEqual(entries[342], 'operationAOTFileGlobalProperty')
        self.assertEqual(entries[481], 'operationAOTStepNativeIterator')
        self.assertNotIn('operationAOTStepMatchIterator', entries)
        self.assertEqual(entries[631], 'HandleException')
        self.assertEqual(entries[651], 'RawStepNativeIterator')
        self.assertEqual(entries[-1], 'RawNewArray')
        self.assertEqual(len(set(entries)), len(entries))

    def test_new_families_and_front_end_take_their_places(self):
        """
        The families and the front end added in format 8 sit where the engine lists them.
        """
        names = [row.name for row in self.tables.stub_families]
        self.assertEqual(names[133], 'StepNativeIteratorFrontEnd')
        self.assertEqual(names[152], 'CallValueCellBehindSlimTest')
        self.assertEqual(names[173:175], ['CallHostFunctionLookingUpBoxedCall', 'CallHostFunctionWithExecutable'])
        self.assertEqual(tuple(self.tables.front_end_rows[5]), ('StepNativeIterator', 'StepNativeIteratorFrontEnd'))

    def test_instance_layout_is_shared_with_format_6(self):
        """
        The instance members did not change between the formats.
        """
        self.assertEqual(self.tables.instance_members, tables_for(6).instance_members)

    def test_a_key_reads_the_names_of_its_own_format(self):
        """
        The same family number names a different family in each format.
        """
        bits = key_bits(self.tables, 'StepNativeIteratorFrontEnd')
        self.assertEqual(StubKey(bits, self.tables).family.name, 'StepNativeIteratorFrontEnd')
        self.assertNotEqual(StubKey(bits, tables_for(6)).family.name, 'StepNativeIteratorFrontEnd')


class GeneratedModuleTests(unittest.TestCase):
    """
    Tests that the checked-in module is what the generator writes from the engine source.
    """

    def test_generator_refuses_unknown_versions(self):
        """
        The generator will not write tables for a format version it does not know.
        """
        generator = load_generator()
        with self.assertRaises(ValueError):
            generator.generate('unused', 7, 'a' * 40)

    def test_checked_in_module_matches_the_engine_source(self):
        """
        Regenerating from the engine source reproduces the checked-in module byte for byte.
        """
        source = os.environ.get(ENGINE_SOURCE_VARIABLE)
        if not source or not os.path.isdir(source):
            self.skipTest('set {} to the engine aot directory to regenerate the module'.format(ENGINE_SOURCE_VARIABLE))
        generator = load_generator()
        tables = tables_for(6)
        text = generator.generate(os.path.abspath(source), 6, tables.commit)
        with open(os.path.join(os.path.dirname(engine.__file__), 'v6.py'), encoding='utf-8') as handle:
            self.assertEqual(text, handle.read())

    def test_checked_in_module_of_format_8_matches_the_engine_source(self):
        """
        Regenerating format 8 from engine 98ba5155 reproduces the checked-in module byte for byte.
        """
        source = os.environ.get(ENGINE_SOURCE_V8_VARIABLE)
        if not source or not os.path.isdir(source):
            self.skipTest('set {} to the engine aot directory to regenerate the module'.format(ENGINE_SOURCE_V8_VARIABLE))
        generator = load_generator()
        tables = tables_for(8)
        text = generator.generate(os.path.abspath(source), 8, tables.commit)
        with open(os.path.join(os.path.dirname(engine.__file__), 'v8.py'), encoding='utf-8') as handle:
            self.assertEqual(text, handle.read())


class ImageAgreementTests(unittest.TestCase):
    """
    Tests that the tables agree with an image written by a real build.
    """

    def open_image(self):
        """
        Open the test binary and find its image.

        Returns:
            Image: The image of the binary, which stays valid until the test ends.
        """
        path = os.environ.get(TEST_BINARY_VARIABLE)
        if not path or not os.path.isfile(path):
            self.skipTest('set {} to a binary built with bun build --compile --aot'.format(TEST_BINARY_VARIABLE))
        handle = open(path, 'rb')
        self.addCleanup(handle.close)
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        self.addCleanup(data.close)
        section, _, _ = unbuned.find_bun_section_any(data)
        location = bunaot.find_image(data, section.file_offset, section.file_offset + section.size)
        return bunaot.Image(data, location.offset)

    def test_entries_used_name_no_entry_past_the_table(self):
        """
        The bits of entriesUsed are all below the number of runtime table entries.
        """
        image = self.open_image()
        tables = tables_for(image.format_version)
        words = (len(tables.runtime_entries) + 31) // 32
        used = struct.unpack_from('<{}I'.format(words), image.data, image.offset + ENTRIES_USED_OFFSET)
        for index, word in enumerate(used):
            for bit in range(32):
                if word >> bit & 1:
                    self.assertLess(index * 32 + bit, len(tables.runtime_entries))

    def test_stub_addresses_decode_to_valid_families_forms_and_counts(self):
        """
        Every listed stub key names a family, a form of that family and a count in its range.
        """
        image = self.open_image()
        tables = tables_for(image.format_version)
        stubs = image.section('StubAddresses')
        rows = [STUB_ADDRESS_ROW.unpack_from(stubs, place) for place in range(0, len(stubs), STUB_ADDRESS_ROW.size)]
        self.assertEqual(len(rows) * STUB_ADDRESS_ROW.size, len(stubs))
        for key_bits_value, code_offset, _ in rows:
            key = StubKey(key_bits_value, tables)
            self.assertIsNotNone(key.family)
            self.assertLessEqual(key.count, key.family.max_count)
            self.assertGreaterEqual(key.count, key.family.min_count)
            self.assertLess(key.form, max(len(key.family.forms), 1))
            self.assertTrue(code_offset == ABSENT_CODE_OFFSET or code_offset >= 0)

    def test_listed_keys_are_ascending_within_the_header_count(self):
        """
        The first numberOfStubsFoundByKey rows of StubAddresses are in ascending key order.
        """
        image = self.open_image()
        tables = tables_for(image.format_version)
        stubs = image.section('StubAddresses')
        rows = [STUB_ADDRESS_ROW.unpack_from(stubs, place)[0] for place in range(0, len(stubs), STUB_ADDRESS_ROW.size)]
        words = (len(tables.runtime_entries) + 31) // 32
        tail = image.offset + ENTRIES_USED_OFFSET + 4 * words
        listed = struct.unpack_from('<I', image.data, tail + NUMBER_OF_STUBS_FOUND_BY_KEY_OFFSET)[0]
        self.assertLessEqual(listed, len(rows))
        head = rows[:listed]
        self.assertTrue(all(left < right for left, right in zip(head, head[1:])))


if __name__ == '__main__':
    unittest.main()
