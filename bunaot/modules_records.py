"""
The record types that a module table hands out: modules, requests, exports and start steps.

A `Module` carries its decoded fields and the lazily read requests of its run.
`RequestView` decodes a module's request rows only when they are read, so that
a table of close to a million requests builds without holding them all at once.
"""

import collections
import collections.abc


Module = collections.namedtuple('Module', [
    'index',
    'kind',
    'path',
    'display_path',
    'start_function',
    'requests',
    'exports',
    'flags',
    'raw',
    'name',
    'synthetic_exports',
    'required_names',
])
Request = collections.namedtuple('Request', [
    'specifier',
    'target_module',
    'kind',
    'is_hoisted',
    'is_deferred',
    'is_dynamic_star_export',
    'attributes',
])
Export = collections.namedtuple('Export', [
    'name',
    'kind',
    'local',
    'target_module',
    'import_name',
    'is_deferred',
    'is_from_star_export',
    'is_replaceable',
])
Slot = collections.namedtuple('Slot', ['offset', 'representation'])
SyntheticExport = collections.namedtuple('SyntheticExport', [
    'name',
    'absent_is_undefined',
    'has_variable',
    'is_bound_by_required_name',
    'is_replaceable',
    'local',
])
RequiredName = collections.namedtuple('RequiredName', [
    'exporter',
    'name',
    'may_be_absent',
    'export_name',
    'specifier',
    'drops_export_if_absent',
    'is_of_star',
])
StartStep = collections.namedtuple('StartStep', ['operation', 'operand', 'has_flag'])


class RequestView(collections.abc.Sequence):
    """
    The requests of one module, decoded one at a time as they are read.
    """

    def __init__(self, table, first, end):
        """
        Remember where the requests of a module lie in the request table.

        Args:
            table (ModuleTable): The table that decodes the request rows.
            first (int): Index of the module's first request row.
            end (int): Index one past the module's last request row.
        """
        self.table = table
        self.first = first
        self.end = end

    def __len__(self):
        """
        Number of requests of the module.

        Returns:
            int: The count of request rows.
        """
        return self.end - self.first

    def __getitem__(self, position):
        """
        Decode one request, or a list of them for a slice.

        Args:
            position (int|slice): Position among the module's requests.

        Returns:
            Request|list: The request, or the requests of the slice.

        Raises:
            IndexError: When the position is outside the module's requests.
        """
        if isinstance(position, slice):
            return [self[index] for index in range(*position.indices(len(self)))]
        if position < 0:
            position += len(self)
        if not 0 <= position < len(self):
            raise IndexError('the module has {} requests'.format(len(self)))
        return self.table.request_at(self.first + position)
