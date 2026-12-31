import collections
import mmap
import os
import struct
import time
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot import modules_layout
from unbuned.bunaot.errors import ImageError
from unbuned.bunaot.modules import ModuleTable, Slot
from unbuned.bunaot.modules_layout import (
    decode_request_record,
    decode_slot,
    decode_start_step,
    module_flag_names,
    module_kind_name,
)
from unbuned.bunaot.program_tables import ProgramTables

NONE24 = 0xFFFFFF
CLAUDE_BINARY = os.path.join(os.path.expanduser('~'), '.local', 'bin', 'claude.exe')

STRINGS = {
    10: '/',
    11: 'app/',
    12: 'main.js',
    13: 'node:fs',
    14: 'yaml',
    15: 'default',
    16: 'ns',
    17: 'readFile',
    18: 'yaml-listed',
    19: 'json',
}


def u24(value):
    """
    Write a `Number24` in its three little-endian bytes.

    Args:
        value (int): The number, at most 0xFFFFFF.

    Returns:
        bytes: Three bytes.
    """
    return value.to_bytes(3, 'little')


def module_record(public=0, directory=NONE24, front=254, value=0, flags=0, kind_bits=0, body=NONE24,
                  referrer=NONE24, first_request=0, first_export=0, first_synthetic=0, first_required=0,
                  first_link=0, first_evaluation=0, byte_flags=0):
    """
    Pack one `ModuleData` record of 40 bytes.

    Args:
        public (int): String number of the module's name.
        directory (int): Directory index, or NONE24.
        front (int): Characters in front of the display path, or a display path marker.
        value (int): The `SlotData` of the module value.
        flags (int): The 16-bit `ModuleData::Flag` word.
        kind_bits (int): Kind, external kind, export rule and require result in one byte.
        body (int): Body FunctionID, or a marker.
        referrer (int): Referring module, or NONE24.
        first_request (int): First request row of the module.
        first_export (int): First export row of the module.
        first_synthetic (int): First synthetic export row of the module.
        first_required (int): First required name row of the module.
        first_link (int): First link request row of the module.
        first_evaluation (int): First evaluation request row of the module.
        byte_flags (int): The eight one-bit flags.

    Returns:
        bytes: The record.
    """
    return struct.pack(
        '<I3sBIHB' + '3s' * 8 + 'B',
        public,
        u24(directory),
        front,
        value,
        flags,
        kind_bits,
        u24(body),
        u24(referrer),
        u24(first_request),
        u24(first_export),
        u24(first_synthetic),
        u24(first_required),
        u24(first_link),
        u24(first_evaluation),
        byte_flags,
    )


def sample_tables(overrides=None):
    """
    Build the program tables of a three module image with a sentinel record.

    Module 0 is an ES module at `/app/main.js` that requires module 1 and
    imports the external module 2, module 1 is the `node:fs` runtime module,
    and module 2 is the external `yaml` that is loaded as JSON.

    Args:
        overrides (dict|None): Table name to replacement bytes.

    Returns:
        dict: Table name to (element size, bytes).
    """
    directories = u24(NONE24) + u24(10) + u24(0) + u24(11)
    requests = bytes((1, 0, 0x10)) + bytes((2, 0, 0x20)) + bytes((0, 0, 0x80))
    exports = (
        struct.pack('<II', 15 | 1 << 29, 16 | 9 << 24)
        + struct.pack('<II', 16 | 1 << 24 | 1 << 30, 1)
        + struct.pack('<II', 4 << 24, 0)
    )
    synthetic = struct.pack('<II', 17 | 1 << 24 | 1 << 25, 40)
    required = struct.pack('<II', 1, 17)
    statements = struct.pack('<III', 0, 17, 13)
    uncompiled = struct.pack('<II', 2, 19)
    display = u24(2) + u24(18)
    modules = b''.join((
        module_record(public=12, directory=1, front=1, flags=1 << 6 | 1 << 1, body=7, first_request=0,
                      first_export=0, first_synthetic=0, first_required=0),
        module_record(public=13, front=0, flags=1 << 9, kind_bits=4 | 3 << 4, body=0xFFFFFE,
                      first_request=2, first_export=3, first_synthetic=0, first_required=1),
        module_record(public=14, front=255, kind_bits=5 | 1 << 6, referrer=0, first_request=3,
                      first_export=3, first_synthetic=1, first_required=1),
        module_record(first_request=3, first_export=3, first_synthetic=1, first_required=1),
    ))
    tables = {
        'modules': (40, modules),
        'moduleDirectories': (6, directories),
        'moduleDisplayPaths': (6, display),
        'moduleRequests': (3, requests),
        'moduleExports': (8, exports),
        'indirectExports': (8, b''),
        'syntheticExports': (8, synthetic),
        'requiredNames': (8, required),
        'exportStatements': (12, statements),
        'modulesOfUncompiledCode': (8, uncompiled),
        'entryPoints': (4, struct.pack('<I', 0)),
        'moduleStarts': (4, struct.pack('<III', 1, 0, 0)),
        'moduleStartSteps': (4, struct.pack('<IIIII', 0, 4, 33, 85, 8)),
        'functionRecordNumbers': (1, bytes(8)),
    }
    for name, raw in (overrides or {}).items():
        tables[name] = (tables[name][0], raw)
    return tables


class FakeTables(object):
    """
    Program tables held in memory, with the reader methods that the module tables use.
    """

    def __init__(self, tables):
        """
        Keep the tables.

        Args:
            tables (dict): Table name to (element size, bytes).
        """
        self.tables = tables

    def __contains__(self, name):
        """
        Whether a table of that name exists.

        Args:
            name (str): Table name.

        Returns:
            bool: True when the table is held.
        """
        return name in self.tables

    def count(self, name):
        """
        Count the rows of a table.

        Args:
            name (str): Table name.

        Returns:
            int: Number of rows.
        """
        size, raw = self.tables[name]
        return len(raw) // size

    def raw(self, name, element_size):
        """
        Read the bytes of a table.

        Args:
            name (str): Table name.
            element_size (int): Size of one row in bytes.

        Returns:
            bytes: The table's bytes.
        """
        return self.tables[name][1]


class FakeText(object):
    """
    Strings held in memory, by string number.
    """

    def string(self, number):
        """
        Read the text of a string number.

        Args:
            number (int): String number.

        Returns:
            str|None: The text, or None for an unknown number.
        """
        return STRINGS.get(number)


class FakeImage(object):
    """
    An image stand-in that only has a header function count and a format version.
    """

    function_count = 8
    format_version = 6


def sample_module_table(overrides=None):
    """
    Build the module table of the sample image.

    Args:
        overrides (dict|None): Table name to replacement bytes.

    Returns:
        ModuleTable: The decoded module table.
    """
    return ModuleTable(FakeImage(), FakeTables(sample_tables(overrides)), FakeText())


class SyntheticModuleTests(unittest.TestCase):
    """
    Decoding a module table that is built in memory.
    """

    def setUp(self):
        """
        Decode the sample image.
        """
        self.table = sample_module_table()

    def test_modules_are_counted_without_the_end_sentinel(self):
        """
        The record after the last module closes the runs and is not a module.
        """
        self.assertEqual(len(self.table), 3)
        self.assertEqual(len(self.table.modules), 3)
        self.assertEqual(self.table.module(2).kind, 'external')

    def test_kinds_follow_the_engine_numbering(self):
        """
        Kind numbers 0 to 5 name the ES module, CommonJS, data, runtime source, runtime and external modules.
        """
        self.assertEqual([module.kind for module in self.table], ['esm', 'runtime', 'external'])
        self.assertEqual(module_kind_name(1), 'commonjs')
        self.assertEqual(module_kind_name(3), 'runtime_source')

    def test_paths_are_built_from_the_directory_chain(self):
        """
        A module names its last path piece, and the directories give the rest.
        """
        module = self.table.module(0)
        self.assertEqual(module.name, 'main.js')
        self.assertEqual(module.path, '/app/main.js')
        self.assertEqual(module.raw['directory'], 1)
        self.assertEqual(self.table.module_by_path('/app/main.js'), 0)

    def test_display_paths_follow_the_three_markers(self):
        """
        A display path is the path cut by a count, listed in its own table, or absent.
        """
        self.assertEqual(self.table.module(0).display_path, 'app/main.js')
        self.assertEqual(self.table.module(1).display_path, 'node:fs')
        self.assertEqual(self.table.module(2).display_path, 'yaml-listed')
        hidden = sample_module_table({'modules': module_records_with_front(254)})
        self.assertIsNone(hidden.module(0).display_path)

    def test_flags_name_what_the_engine_accessors_read(self):
        """
        Bit 6 is IsEntryPoint, bit 1 IsSynchronous, and byte bit 0 has installed positions.
        """
        flags = self.table.module(0).flags
        self.assertIn('IsEntryPoint', flags)
        self.assertIn('IsSynchronous', flags)
        self.assertNotIn('IsOfLibrary', flags)

    def test_requests_resolve_specifiers_and_attributes(self):
        """
        A request names its target, the specifier of a runtime or external target, and the attribute of an external one.
        """
        first, second = self.table.module(0).requests
        self.assertEqual((first.specifier, first.target_module, first.kind, first.is_hoisted), ('node:fs', 1, 'import', True))
        self.assertEqual((second.specifier, second.target_module, second.is_deferred), ('yaml', 2, True))
        self.assertEqual(second.attributes, {'type': 'json'})
        self.assertEqual(first.attributes, {})
        required = self.table.module(1).requests[0]
        self.assertEqual((required.target_module, required.kind, required.specifier), (0, 'require', None))

    def test_request_views_slice_and_refuse_past_the_run(self):
        """
        The requests of a module are a sequence that slices and rejects positions outside it.
        """
        requests = self.table.module(0).requests
        self.assertEqual(len(requests), 2)
        self.assertEqual([request.target_module for request in requests[0:2]], [1, 2])
        self.assertEqual(requests[-1].target_module, 2)
        with self.assertRaises(IndexError):
            requests[2]

    def test_exports_keep_variables_and_namespaces_and_skip_hidden_entries(self):
        """
        Hidden instance entries are not exports, and a variable keeps its slot and representation.
        """
        exports = self.table.module(0).exports
        self.assertEqual([export.name for export in exports], ['default', 'ns'])
        self.assertEqual([export.kind for export in exports], ['variable', 'namespace'])
        self.assertEqual(exports[0].local, Slot(16, 'Double'))
        self.assertTrue(exports[0].is_replaceable)
        self.assertEqual((exports[1].target_module, exports[1].is_deferred), (1, True))

    def test_synthetic_exports_and_required_names_carry_their_statements(self):
        """
        A synthetic export has a slot when it has a variable, and a required name takes its export statement.
        """
        synthetic = self.table.module(1).synthetic_exports
        self.assertEqual(len(synthetic), 1)
        self.assertEqual((synthetic[0].name, synthetic[0].has_variable, synthetic[0].local), ('readFile', True, Slot(40, 'JSValue')))
        required = self.table.module(0).required_names
        self.assertEqual(len(required), 1)
        self.assertEqual((required[0].exporter, required[0].name, required[0].export_name, required[0].specifier),
                         (1, 'readFile', 'readFile', 'node:fs'))

    def test_entry_points_and_body_functions_map_back_to_modules(self):
        """
        The entry point is a module index, and a body function names its module exactly.
        """
        self.assertEqual(self.table.entry_points, [0])
        self.assertEqual(self.table.module(0).start_function, 7)
        self.assertEqual(self.table.module_of_function(7), 0)
        self.assertIsNone(self.table.module_of_function(8))
        self.assertIsNone(self.table.module(1).start_function)
        self.assertTrue(self.table.module(1).raw['started_by_compiled_code'])

    def test_start_steps_decode_operations_operands_and_flags(self):
        """
        A module's start row runs from its first step to the first step that ends a row.
        """
        steps = self.table.start_steps(0)
        self.assertEqual(
            [(step.operation, step.operand, step.has_flag) for step in steps],
            [('begin_or_return', 0, False), ('call_start', 1, False), ('finish', 2, True), ('return', 0, False)],
        )
        self.assertEqual(self.table.start_steps(1), [])

    def test_lookups_refuse_indexes_the_image_does_not_have(self):
        """
        A module index outside the image is an error, not a silent None.
        """
        with self.assertRaises(IndexError):
            self.table.module(3)
        with self.assertRaises(IndexError):
            self.table.start_steps(-1)
        self.assertIsNone(self.table.module_by_path('/missing.js'))

    def test_a_run_past_its_table_is_refused(self):
        """
        A module whose run of requests reaches past the request table is refused.
        """
        records = bytearray(sample_tables()['modules'][1])
        records[40 + 21:40 + 24] = u24(9)
        with self.assertRaises(ImageError):
            sample_module_table({'modules': bytes(records)})

    def test_a_directory_loop_is_refused(self):
        """
        Directories that name each other as parents have no root, so the path cannot be built.
        """
        looping = u24(1) + u24(10) + u24(0) + u24(11)
        with self.assertRaises(ImageError):
            sample_module_table({'moduleDirectories': looping})

    def test_an_entry_point_past_the_modules_is_refused(self):
        """
        An entry point must name a module of the image.
        """
        with self.assertRaises(ImageError):
            sample_module_table({'entryPoints': struct.pack('<I', 5)})

    def test_an_image_without_modules_decodes_to_an_empty_table(self):
        """
        Without a module record there is nothing to decode, and the table is empty.
        """
        empty = {name: (size, b'') for name, (size, _raw) in sample_tables().items()}
        table = ModuleTable(FakeImage(), FakeTables(empty), FakeText())
        self.assertEqual(len(table), 0)
        self.assertEqual(list(table), [])
        self.assertEqual(table.entry_points, [])


def module_records_with_front(front):
    """
    Build the module records of the sample image with one front count changed.

    Args:
        front (int): Characters in front of module 0's display path.

    Returns:
        bytes: The module records.
    """
    raw = bytearray(sample_tables()['modules'][1])
    raw[7] = front
    return bytes(raw)


class ModuleLayoutTests(unittest.TestCase):
    """
    The decoders that split the bit fields of module records.
    """

    def test_request_record_splits_the_target_from_its_flags(self):
        """
        The high target bits share a byte with the four flags.
        """
        raw = bytes((0x34, 0x12, 0x05 | 0x10 | 0x40 | 0x80))
        self.assertEqual(decode_request_record(raw, 0), (0x51234, True, False, True, True))

    def test_start_step_splits_operation_operand_and_flag(self):
        """
        The low four bits are the operation, bit four the flag, and the rest the operand.
        """
        self.assertEqual(decode_start_step(85, 6), ('finish', 2, True))
        self.assertEqual(decode_start_step(8, 6), ('return', 0, False))

    def test_format_8_adds_the_operations_that_run_requests(self):
        """
        Operations 12 and 13 start the modules of a run of requests in format 8, and have no name in format 6.
        """
        self.assertEqual(decode_start_step(12, 8), ('call_starts_of_requests', 0, False))
        self.assertEqual(decode_start_step(13 | 4 << 5, 8), ('up_to_request', 4, False))
        self.assertEqual(decode_start_step(8, 8), ('return', 0, False))
        self.assertEqual(decode_start_step(12, 6)[0], 'value-12')

    def test_slot_splits_offset_and_representation(self):
        """
        A slot is a 24-bit offset with the representation above it.
        """
        self.assertEqual(decode_slot((9 << 24) | 0x123456), (0x123456, 'Double'))

    def test_flag_names_depend_on_the_kind(self):
        """
        Bit 0 is RunsAgainAfterThrow for CommonJS and HasTopLevelAwait for an ES module.
        """
        self.assertEqual(module_flag_names('commonjs', 1, 0), frozenset(['RunsAgainAfterThrow']))
        self.assertEqual(module_flag_names('esm', 1, 0), frozenset(['HasTopLevelAwait']))
        self.assertEqual(module_flag_names('esm', 0, 1), frozenset(['HasInstalledPositions']))

    def test_unknown_numbers_are_kept_as_text(self):
        """
        A kind or export number the engine does not name stays a number.
        """
        self.assertEqual(module_kind_name(7), 'value-7')
        self.assertEqual(modules_layout.name_of_kind(modules_layout.EXPORT_KIND_NAMES, 6), 'value-6')


@unittest.skipUnless(os.path.exists(CLAUDE_BINARY), 'the user claude.exe is not installed')
class RealBinaryModuleTests(unittest.TestCase):
    """
    The module tables of the user's Claude Code executable.
    """

    @classmethod
    def setUpClass(cls):
        """
        Open the executable and decode its module tables once.
        """
        cls.handle = open(CLAUDE_BINARY, 'rb')
        cls.data = mmap.mmap(cls.handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _stop_at_nul, _error = unbuned.find_bun_section_any(cls.data)
        location = bunaot.find_image(cls.data, section.file_offset, section.file_offset + section.size)
        image = bunaot.Image(cls.data, location.offset)
        tables = ProgramTables(image)
        text = bunaot.ImageText(image)
        started = time.time()
        cls.table = ModuleTable(image, tables, text)
        cls.build_seconds = time.time() - started

    @classmethod
    def tearDownClass(cls):
        """
        Release the mapped executable.
        """
        cls.data.close()
        cls.handle.close()

    def test_the_build_is_quick(self):
        """
        Decoding every module of the executable takes well under twenty seconds.
        """
        self.assertLess(self.build_seconds, 20)

    def test_module_and_entry_point_counts(self):
        """
        The executable has 5804 modules, the end sentinel excluded, and five entry points.
        """
        self.assertEqual(len(self.table), 5804)
        self.assertEqual(self.table.entry_points, [1, 2, 0, 5553, 5554])
        self.assertEqual(len(self.table.function_modules), 2072)

    def test_kinds_and_recoverable_paths(self):
        """
        Every module has a path, and the file kinds dominate the module kinds.
        """
        kinds = collections.Counter(module.kind for module in self.table)
        self.assertEqual(kinds['esm'], 5449)
        self.assertEqual(kinds['external'], 2)
        self.assertEqual(sum(1 for module in self.table if module.path is not None), 5804)
        self.assertEqual(sum(1 for module in self.table if module.display_path is not None), 196)

    def test_externals_and_builtins_keep_their_specifiers(self):
        """
        External modules name their specifier, and Node and Bun builtins keep theirs.
        """
        externals = [module.name for module in self.table if module.kind == 'external']
        self.assertEqual(externals, ['@microsoft/mxc-sdk', 'yaml'])
        self.assertEqual(self.table.module(5555).name, 'bun:wrap')
        self.assertEqual(self.table.module(5574).path, 'bun:ffi')

    def test_entry_module_carries_its_start_and_requests(self):
        """
        The main entry module starts with BeginOrReturn and has requests whose targets are modules.
        """
        entry = self.table.module(1)
        self.assertTrue(entry.path.endswith('cli.js'))
        self.assertEqual(self.table.start_steps(1)[0].operation, 'begin_or_return')
        self.assertGreater(len(entry.requests), 0)
        self.assertEqual(self.table.module_of_function(entry.start_function), 1)
