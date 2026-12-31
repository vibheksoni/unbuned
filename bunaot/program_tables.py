"""
The `ProgramTables` section: a fixed part, a directory and the tables.

The fixed part and the directory mirror `struct ProgramTables` in
`object/AOTProgramTables.h`. Every directory entry is a table offset from the
start of the section and a number of elements, never of bytes. An offset can
lead past the end of the section, so tables are read out of the whole image.

The directory lists the tables of `FOR_EACH_AOT_PROGRAM_TABLE` in order.
Format 8 keeps the count of format 6: it drops `staticsLayout`, whose one
word the engine no longer needs, and lists `identifiersOfEngineNames` behind
`identifiersOfEngineSymbols`.
"""

import collections
import struct

from .errors import ImageError

PROGRAM_TABLES_MAGIC = 0x44505943
FIXED_FORMAT = '<17I'
FIXED_SIZE = struct.calcsize(FIXED_FORMAT)
DIRECTORY_ENTRY_SIZE = 8

FIXED_FIELDS = (
    'magic',
    'flags',
    'size_of_statics',
    'number_of_string_cells',
    'number_of_global_bindings',
    'number_of_site_caches',
    'size_of_method_table',
    'number_of_shapes',
    'first_environment_shape',
    'number_of_layout_indices',
    'number_of_field_table_rows',
    'number_of_field_table_columns',
    'number_of_closure_cells',
    'shift_of_type_numbers',
    'closure_functions_first',
    'closure_functions_end',
    'closure_functions_omitted_word_count',
)

PROGRAM_TABLE_NAMES_V6 = (
    'types', 'typeSites', 'layouts', 'classes', 'layoutSets', 'allocationRows', 'allocationForms',
    'constructedAllocations', 'shapeSetBits', 'propertyRuns', 'fieldTable', 'fieldRecordIndices',
    'classMemberRows', 'classAccessors', 'methodTableDependents', 'classGuardCounts', 'namesOfClassGuards',
    'classesBelowWithGuardsOfNames', 'assignedMembers', 'closurePropertyNames', 'addedPrototypeNames',
    'fieldGetters', 'returnedCaptures', 'keyedLookups', 'parsedRecordNames', 'parsedRecordStarts',
    'parsedRecordShapes', 'functionNames', 'functionNameGroups', 'functionRecordNumbers', 'functionRecords',
    'unsharedFunctionRecords', 'sourceFunctions', 'implementedBuiltins', 'closureFactNumbers', 'closureFacts',
    'functionsWithLargeCounts', 'closureCells', 'namedCaptures', 'functionSources', 'quotedSourceGroups',
    'quotedSourceRows', 'quotedSourceText', 'constructors', 'constructEntrypoints', 'staticsLayout',
    'staticsRuns', 'staticsRoots', 'staticsNarrowRoots', 'staticsClearedEachCollection',
    'variablesWithViewMirror', 'functionVariables', 'namedVariables', 'identifiersByHash',
    'identifiersOfEngineSymbols', 'keyCellIdentifiers', 'bigIntConstants', 'data', 'requests', 'builtinCells',
    'eagerBuiltinCells', 'constantAndUnlockedBuiltinMembers', 'namesTakenForAbsent', 'lockedAbsentNames',
    'globalBindings', 'entryPoints', 'modules', 'moduleDirectories', 'moduleDisplayPaths', 'moduleRequests',
    'linkRequests', 'evaluationRequests', 'groupsLoadedWithGroups', 'entryPointLinkPlan', 'moduleExports',
    'indirectExports', 'syntheticExports', 'requiredNames', 'exportStatements', 'ambiguousExports',
    'sourceStamps', 'moduleFailures', 'namesOfStatements', 'starsAsWritten', 'writersOfExports',
    'modulesByPath', 'modulesByHashOfPath', 'firstModulesByHashOfPath', 'directoriesOfModulesByPath',
    'modulesOfUncompiledCode', 'modulesRejectingUncompiledCode', 'modulesWithReadOnlyBuiltins',
    'importedModuleAliases', 'modulesThatDependOnMoreThanSource', 'asyncFunctionsWithoutAwait',
    'functionsImportingOwnOriginal', 'requestedOriginals', 'importsOfHeldFiles', 'compiledRuntimeModules',
    'stateOfLibraryModules', 'compiledRuntimeFunctions', 'moduleStarts', 'moduleStartSteps',
)

PROGRAM_TABLE_NAMES_V8 = (
    'types', 'typeSites', 'layouts', 'classes', 'layoutSets', 'allocationRows', 'allocationForms',
    'constructedAllocations', 'shapeSetBits', 'propertyRuns', 'fieldTable', 'fieldRecordIndices',
    'classMemberRows', 'classAccessors', 'methodTableDependents', 'classGuardCounts', 'namesOfClassGuards',
    'classesBelowWithGuardsOfNames', 'assignedMembers', 'closurePropertyNames', 'addedPrototypeNames',
    'fieldGetters', 'returnedCaptures', 'keyedLookups', 'parsedRecordNames', 'parsedRecordStarts',
    'parsedRecordShapes', 'functionNames', 'functionNameGroups', 'functionRecordNumbers', 'functionRecords',
    'unsharedFunctionRecords', 'sourceFunctions', 'implementedBuiltins', 'closureFactNumbers', 'closureFacts',
    'functionsWithLargeCounts', 'closureCells', 'namedCaptures', 'functionSources', 'quotedSourceGroups',
    'quotedSourceRows', 'quotedSourceText', 'constructors', 'constructEntrypoints', 'staticsRuns',
    'staticsRoots', 'staticsNarrowRoots', 'staticsClearedEachCollection', 'variablesWithViewMirror',
    'functionVariables', 'namedVariables', 'identifiersByHash', 'identifiersOfEngineSymbols',
    'identifiersOfEngineNames', 'keyCellIdentifiers', 'bigIntConstants', 'data', 'requests', 'builtinCells',
    'eagerBuiltinCells', 'constantAndUnlockedBuiltinMembers', 'namesTakenForAbsent', 'lockedAbsentNames',
    'globalBindings', 'entryPoints', 'modules', 'moduleDirectories', 'moduleDisplayPaths', 'moduleRequests',
    'linkRequests', 'evaluationRequests', 'groupsLoadedWithGroups', 'entryPointLinkPlan', 'moduleExports',
    'indirectExports', 'syntheticExports', 'requiredNames', 'exportStatements', 'ambiguousExports',
    'sourceStamps', 'moduleFailures', 'namesOfStatements', 'starsAsWritten', 'writersOfExports',
    'modulesByPath', 'modulesByHashOfPath', 'firstModulesByHashOfPath', 'directoriesOfModulesByPath',
    'modulesOfUncompiledCode', 'modulesRejectingUncompiledCode', 'modulesWithReadOnlyBuiltins',
    'importedModuleAliases', 'modulesThatDependOnMoreThanSource', 'asyncFunctionsWithoutAwait',
    'functionsImportingOwnOriginal', 'requestedOriginals', 'importsOfHeldFiles', 'compiledRuntimeModules',
    'stateOfLibraryModules', 'compiledRuntimeFunctions', 'moduleStarts', 'moduleStartSteps',
)

PROGRAM_TABLE_NAMES = {6: PROGRAM_TABLE_NAMES_V6, 8: PROGRAM_TABLE_NAMES_V8}

TableRange = collections.namedtuple('TableRange', ['offset', 'count'])
FixedPart = collections.namedtuple('FixedPart', FIXED_FIELDS)


class ProgramTables(object):
    """
    The program tables of one image, read by name.
    """

    def __init__(self, image):
        """
        Read the fixed part and the directory.

        Args:
            image (Image): The image whose program tables to read.

        Raises:
            ImageError: When the section is no readable set of program tables.
        """
        names = PROGRAM_TABLE_NAMES.get(image.format_version)
        if names is None:
            raise ImageError('no program table directory is known for format {}'.format(image.format_version))
        section = image.section_range('ProgramTables')
        if section.size < FIXED_SIZE + DIRECTORY_ENTRY_SIZE * len(names):
            raise ImageError('the program tables are shorter than their directory')
        self.image = image
        self.base = image.offset + section.offset
        self.section_size = section.size
        self.fixed = FixedPart(*struct.unpack_from(FIXED_FORMAT, image.data, self.base))
        if self.fixed.magic != PROGRAM_TABLES_MAGIC:
            raise ImageError('the program tables have magic {:#x}'.format(self.fixed.magic))
        limit = image.size - section.offset
        self.ranges = collections.OrderedDict()
        for index, name in enumerate(names):
            offset, count = struct.unpack_from('<II', image.data, self.base + FIXED_SIZE + index * DIRECTORY_ENTRY_SIZE)
            if offset > limit:
                raise ImageError('program table {} starts past the end of the image'.format(name))
            self.ranges[name] = TableRange(offset, count)

    def __contains__(self, name):
        """
        Whether the directory has a table of that name.

        Args:
            name (str): Table name as the engine spells it.

        Returns:
            bool: True when the table is in the directory.
        """
        return name in self.ranges

    def count(self, name):
        """
        Number of elements of a table.

        Args:
            name (str): Table name as the engine spells it.

        Returns:
            int: Element count.
        """
        return self.ranges[name].count

    def raw(self, name, element_size):
        """
        Copy the bytes of a table out of the image.

        Args:
            name (str): Table name as the engine spells it.
            element_size (int): Size of one element in bytes.

        Returns:
            bytes: The table's bytes, `count * element_size` of them.

        Raises:
            ImageError: When the table reaches past the end of the image.
        """
        table = self.ranges[name]
        start = self.base + table.offset
        end = start + table.count * element_size
        if end > self.image.offset + self.image.size:
            raise ImageError('program table {} reaches past the end of the image'.format(name))
        return bytes(self.image.data[start:end])

    def words(self, name):
        """
        Read a table of `u32` elements.

        Args:
            name (str): Table name as the engine spells it.

        Returns:
            tuple: The words.
        """
        count = self.ranges[name].count
        return struct.unpack('<{}I'.format(count), self.raw(name, 4))

    def records(self, name, record_format):
        """
        Read a table of fixed-size records.

        Args:
            name (str): Table name as the engine spells it.
            record_format (str): `struct` format of one record, little-endian.

        Returns:
            list: One tuple per record.
        """
        size = struct.calcsize(record_format)
        return list(struct.iter_unpack(record_format, self.raw(name, size)))

    def at(self, table_offset, size):
        """
        Copy bytes at a table offset, for tables that point into each other.

        Args:
            table_offset (int): Offset from the start of the section.
            size (int): Number of bytes.

        Returns:
            bytes: The bytes.
        """
        start = self.base + table_offset
        return bytes(self.image.data[start:start + size])
