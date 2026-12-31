"""
The module tables of an image: modules, their requests, exports and start steps.

A `ModuleData` record names its module by the string of its last path piece,
or by the whole path when no directory holds the rest, and reaches the runs of
requests, exports, synthetic exports and required names that belong to it
through `first*` offsets, as `image/AOTModuleLists.cpp` lays them out. The
record after the last module is an end sentinel that closes the last run.
Request rows name only their target module; the text of a specifier is kept
only where the target's own name is the specifier as written.
"""

import struct

from .errors import ImageError
from .modules_exports import ExportTables
from .modules_layout import (
    DIRECTORY_RECORD_FORMAT,
    DIRECTORY_RECORD_SIZE,
    DISPLAY_PATH_IS_LISTED,
    DISPLAY_PATH_RECORD_FORMAT,
    DISPLAY_PATH_RECORD_SIZE,
    EXPORT_RECORD_SIZE,
    EXTERNAL_KIND_NAMES,
    HAS_NO_DISPLAY_PATH,
    INDIRECT_EXPORT_RECORD_SIZE,
    MODULE_RECORD_SIZE,
    NUMBER24_NONE,
    NUMBER24_STARTED_BY_COMPILED_CODE,
    REQUEST_RECORD_SIZE,
    REQUIRED_NAME_RECORD_SIZE,
    REQUIRE_RESULT_NAMES,
    START_ROW_ENDS,
    START_STEP_FORMAT,
    START_STEP_SIZE,
    SYNTHETIC_EXPORT_RECORD_SIZE,
    SYNTHETIC_EXPORT_RULE_NAMES,
    UINT32_NONE,
    UNCOMPILED_MODULE_RECORD_FORMAT,
    UNCOMPILED_MODULE_RECORD_SIZE,
    decode_module_record,
    decode_request_record,
    decode_slot,
    decode_start_step,
    module_flag_names,
    module_kind_name,
    name_of_kind,
    unpack_number24,
)
from .modules_records import (
    Export,
    Module,
    Request,
    RequestView,
    RequiredName,
    Slot,
    StartStep,
    SyntheticExport,
)

__all__ = [
    'Export',
    'Module',
    'ModuleTable',
    'Request',
    'RequestView',
    'RequiredName',
    'Slot',
    'StartStep',
    'SyntheticExport',
]

NAMED_KINDS = frozenset(('runtime_source', 'runtime', 'external'))


class ModuleTable(ExportTables):
    """
    Every module of an image with its requests, exports and start steps.

    `entry_points` is the `entryPoints` table, the handful of modules that the
    program starts. The `IsEntryPoint` flag of a module is a different set: the
    modules that the host may ask for, as `AOTModuleLists.cpp` marks them.
    """

    def __init__(self, image, program_tables, image_text):
        """
        Decode the module tables of an image.

        Args:
            image (Image): The image the tables belong to; its format version
                names the start step operations, and its header function count
                is used only when the tables carry no function numbering.
            program_tables (ProgramTables): The program tables of the image.
            image_text (ImageText): The strings of the image.

        Raises:
            ImageError: When a run of a module reaches past its table or a
                directory or export names a row that is not there.
        """
        self.text = image_text
        self.tables = program_tables
        self.format_version = image.format_version
        numbering = self._count('functionRecordNumbers')
        self.function_count = numbering if numbering else image.function_count
        records = self._read_records()
        self.module_count = max(len(records) - 1, 0)
        self.records = records
        self.directories = self._read_directories()
        self.display_paths = self._read_display_paths()
        self.names = [self._text(records[index]['public_path_or_name']) for index in range(self.module_count)]
        self.paths = [self._path_of(index) for index in range(self.module_count)]
        self.kinds = [module_kind_name(records[index]['kind_bits']) for index in range(self.module_count)]
        self.specifiers = [self.names[index] if self.kinds[index] in NAMED_KINDS else None for index in range(self.module_count)]
        self.type_attributes = self._read_type_attributes()
        self.request_raw = self._raw('moduleRequests', REQUEST_RECORD_SIZE)
        self.indirect_raw = self._raw('indirectExports', INDIRECT_EXPORT_RECORD_SIZE)
        self.statements = self._read_export_statements()
        self.export_raw = self._raw('moduleExports', EXPORT_RECORD_SIZE)
        self.synthetic_raw = self._raw('syntheticExports', SYNTHETIC_EXPORT_RECORD_SIZE)
        self.required_raw = self._raw('requiredNames', REQUIRED_NAME_RECORD_SIZE)
        self.starts = self._read_words('moduleStarts')
        self.step_raw = self._raw('moduleStartSteps', START_STEP_SIZE)
        self.modules = [self._module(index) for index in range(self.module_count)]
        self.entry_points = self._read_entry_points()
        self.function_modules = self._index_functions()
        self.path_index = self._index_paths()

    def __len__(self):
        """
        Number of modules, not counting the end sentinel of the table.

        Returns:
            int: The count of modules.
        """
        return self.module_count

    def __iter__(self):
        """
        Iterate over the modules in index order.

        Returns:
            iterator: The Module records.
        """
        return iter(self.modules)

    def module(self, index):
        """
        Find a module by its index.

        Args:
            index (int): Module index, as the tables number modules.

        Returns:
            Module: The module.

        Raises:
            IndexError: When the image has no module with that index.
        """
        if not 0 <= index < self.module_count:
            raise IndexError('the image has {} modules, not {}'.format(self.module_count, index))
        return self.modules[index]

    def module_of_function(self, function_id):
        """
        Find the module whose start or body function a function is.

        Only module body functions are named by the tables, in `ModuleData::body`.
        Every other function is reported as None.

        Args:
            function_id (int): FunctionID of the compiled function.

        Returns:
            int|None: Module index, or None when no module body is that function.
        """
        return self.function_modules.get(function_id)

    def module_by_path(self, path):
        """
        Find a module by the path or the obfuscated name the tables give it.

        Args:
            path (str): Full path of the module, or its name when the image is obfuscated.

        Returns:
            int|None: Module index of the first module with that path, or None.
        """
        return self.path_index.get(path)

    def start_steps(self, index):
        """
        Read the start steps of a module, the row that the runtime runs to start it.

        Args:
            index (int): Module index.

        Returns:
            list: One StartStep per step of the row, up to and including the row's
                last step, or an empty list for a module without a start.

        Raises:
            IndexError: When the image has no module with that index.
        """
        if not 0 <= index < self.module_count:
            raise IndexError('the image has {} modules, not {}'.format(self.module_count, index))
        first = self.starts[index] if index < len(self.starts) else 0
        steps = []
        total = len(self.step_raw) // START_STEP_SIZE
        position = first
        while first and position < total:
            word = struct.unpack_from(START_STEP_FORMAT, self.step_raw, position * START_STEP_SIZE)[0]
            operation, operand, has_flag = decode_start_step(word, self.format_version)
            steps.append(StartStep(operation, operand, has_flag))
            if operation in START_ROW_ENDS:
                break
            position += 1
        return steps

    def request_at(self, row):
        """
        Decode one request row.

        Args:
            row (int): Index of the request row in the image's request table.

        Returns:
            Request: The request, with the specifier and attributes that its target implies.
        """
        target, is_hoisted, is_deferred, is_dynamic_star_export, is_require = decode_request_record(self.request_raw, row * REQUEST_RECORD_SIZE)
        if target >= self.module_count:
            raise ImageError('a request names module {}, past the {} modules'.format(target, self.module_count))
        attributes = {}
        if target in self.type_attributes:
            attributes['type'] = self.type_attributes[target]
        return Request(
            self.specifiers[target],
            target,
            'require' if is_require else 'import',
            is_hoisted,
            is_deferred,
            is_dynamic_star_export,
            attributes,
        )

    def _raw(self, name, record_size):
        """
        Copy a table, or nothing when the directory has no table of that name.

        Args:
            name (str): Table name as the engine spells it.
            record_size (int): Size of one record in bytes.

        Returns:
            bytes: The table's bytes.
        """
        if name not in self.tables:
            return b''
        return self.tables.raw(name, record_size)

    def _count(self, name):
        """
        Count the rows of a table, zero when the directory has no table of that name.

        Args:
            name (str): Table name as the engine spells it.

        Returns:
            int: Number of rows.
        """
        if name not in self.tables:
            return 0
        return self.tables.count(name)

    def _read_words(self, name):
        """
        Read a table of `u32` words, empty when the directory has no table of that name.

        Args:
            name (str): Table name as the engine spells it.

        Returns:
            list: The words.
        """
        raw = self._raw(name, 4)
        return [word for (word,) in struct.iter_unpack('<I', raw)]

    def _text(self, number):
        """
        Read the text of a string number.

        Args:
            number (int|None): String number, as a record names it, or None for no string.

        Returns:
            str|None: The text, or None for no string or a string number that names no text.
        """
        if number is None:
            return None
        return self.text.string(number)

    def _read_records(self):
        """
        Read every `ModuleData` record, the end sentinel included.

        Returns:
            list: One dict per record, as `decode_module_record` reads it.
        """
        count = self._count('modules')
        raw = self._raw('modules', MODULE_RECORD_SIZE)
        return [decode_module_record(raw, index * MODULE_RECORD_SIZE) for index in range(count)]

    def _read_directories(self):
        """
        Read the directory chain that the module paths are built from.

        Returns:
            list: (parent index or None, directory text) per directory record.
        """
        raw = self._raw('moduleDirectories', DIRECTORY_RECORD_SIZE)
        directories = []
        for offset in range(0, len(raw), DIRECTORY_RECORD_SIZE):
            parent, name = struct.unpack_from(DIRECTORY_RECORD_FORMAT, raw, offset)
            parent = unpack_number24(parent, 0)
            directories.append((None if parent == NUMBER24_NONE else parent, self._text(unpack_number24(name, 0))))
        return directories

    def _read_display_paths(self):
        """
        Read the display paths that do not follow from the module path.

        Returns:
            dict: Module index to display path text.
        """
        raw = self._raw('moduleDisplayPaths', DISPLAY_PATH_RECORD_SIZE)
        displays = {}
        for offset in range(0, len(raw), DISPLAY_PATH_RECORD_SIZE):
            module, path = struct.unpack_from(DISPLAY_PATH_RECORD_FORMAT, raw, offset)
            displays[unpack_number24(module, 0)] = self._text(unpack_number24(path, 0))
        return displays

    def _read_type_attributes(self):
        """
        Read the import attribute `type` of each module that is loaded from outside the image.

        Returns:
            dict: Module index to the attribute text.
        """
        raw = self._raw('modulesOfUncompiledCode', UNCOMPILED_MODULE_RECORD_SIZE)
        attributes = {}
        for offset in range(0, len(raw), UNCOMPILED_MODULE_RECORD_SIZE):
            module, attribute = struct.unpack_from(UNCOMPILED_MODULE_RECORD_FORMAT, raw, offset)
            if attribute != UINT32_NONE:
                attributes[module] = self._text(attribute)
        return attributes

    def _read_entry_points(self):
        """
        Read the entry points, which are module indices.

        Returns:
            list: Module indices of the entry points.

        Raises:
            ImageError: When an entry point names a module that is not there.
        """
        entries = self._read_words('entryPoints')
        for entry in entries:
            if entry >= self.module_count:
                raise ImageError('entry point {} is past the {} modules'.format(entry, self.module_count))
        return entries

    def _span(self, key, index, count):
        """
        Find the rows of a module's run in a table, from one first-row field to the next.

        Args:
            key (str): Name of the `first*` field of the record.
            index (int): Module index.
            count (int): Number of rows in the table.

        Returns:
            tuple: (first row, one past the last row).

        Raises:
            ImageError: When the run reaches past the table.
        """
        first = self.records[index][key]
        end = self.records[index + 1][key]
        if first > end or end > count:
            raise ImageError('module {} has a run of {} from {} to {}, past {} rows'.format(index, key, first, end, count))
        return first, end

    def _path_of(self, index):
        """
        Build the full path of a module from its directory chain and its name.

        Args:
            index (int): Module index.

        Returns:
            str|None: The path, or None for a module without a name.

        Raises:
            ImageError: When the directory chain loops or names a missing directory.
        """
        name = self.names[index]
        if name is None:
            return None
        pieces = []
        directory = self.records[index]['directory']
        while directory != NUMBER24_NONE:
            if directory >= len(self.directories) or len(pieces) > len(self.directories):
                raise ImageError('module {} names a directory chain that does not end'.format(index))
            parent, piece = self.directories[directory]
            pieces.append(piece or '')
            directory = NUMBER24_NONE if parent is None else parent
        return ''.join(reversed(pieces)) + name

    def _display_path_of(self, index, record):
        """
        Find the display path of a module, which is its path with a leading part cut off.

        Args:
            index (int): Module index.
            record (dict): The module's record.

        Returns:
            str|None: The display path, or None when the module has none.
        """
        front = record['characters_in_front_of_display_path']
        if front == HAS_NO_DISPLAY_PATH:
            return None
        if front == DISPLAY_PATH_IS_LISTED:
            return self.display_paths.get(index)
        path = self.paths[index]
        if path is None:
            return None
        return path[front:]

    def _module(self, index):
        """
        Assemble the record of one module.

        Args:
            index (int): Module index.

        Returns:
            Module: The module, with its requests and exports read lazily or eagerly.
        """
        record = self.records[index]
        kind = self.kinds[index]
        bits = record['kind_bits']
        body = record['body']
        flags = module_flag_names(kind, record['flags'], record['byte_flags'])
        requests = RequestView(self, *self._span('first_request', index, len(self.request_raw) // REQUEST_RECORD_SIZE))
        raw = {
            'public_path_or_name': record['public_path_or_name'],
            'directory': None if record['directory'] == NUMBER24_NONE else record['directory'],
            'characters_in_front_of_display_path': record['characters_in_front_of_display_path'],
            'value': Slot(*decode_slot(record['value'])),
            'flags': record['flags'],
            'byte_flags': record['byte_flags'],
            'kind_bits': bits,
            'external_kind': EXTERNAL_KIND_NAMES[bits >> 3 & 1],
            'export_rule': name_of_kind(SYNTHETIC_EXPORT_RULE_NAMES, bits >> 4 & 3),
            'require_result': name_of_kind(REQUIRE_RESULT_NAMES, bits >> 6 & 3),
            'body': body,
            'started_by_compiled_code': body == NUMBER24_STARTED_BY_COMPILED_CODE,
            'referrer': None if record['referrer'] == NUMBER24_NONE else record['referrer'],
            'first_request': record['first_request'],
            'first_export': record['first_export'],
            'first_synthetic_export': record['first_synthetic_export'],
            'first_required_name': record['first_required_name'],
        }
        return Module(
            index,
            kind,
            self.paths[index],
            self._display_path_of(index, record),
            body if body < self.function_count else None,
            requests,
            self._exports_of(index),
            flags,
            raw,
            self.names[index],
            self._synthetic_exports_of(index),
            self._required_names_of(index),
        )

    def _index_functions(self):
        """
        Map the body function of each module to the module.

        Returns:
            dict: FunctionID to module index, for every module whose body is a compiled function.
        """
        mapping = {}
        for module in self.modules:
            if module.start_function is not None:
                mapping.setdefault(module.start_function, module.index)
        return mapping

    def _index_paths(self):
        """
        Map each module path to the first module that has it.

        Returns:
            dict: Path text to module index.
        """
        mapping = {}
        for index, path in enumerate(self.paths):
            if path is not None:
                mapping.setdefault(path, index)
        return mapping
