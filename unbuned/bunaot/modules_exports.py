"""
The export, synthetic export and required name runs of a module table.

Exports name a local binding, a namespace, or an indirect row that names the
module and the import name it re-exports. Required names say what a module
needs another module to export, and an export statement, where one exists,
gives the specifier of the re-export that requires it.
"""

import struct

from .errors import ImageError
from .modules_layout import (
    EXPORT_KIND_NAMES,
    EXPORT_RECORD_FORMAT,
    EXPORT_RECORD_SIZE,
    EXPORT_STATEMENT_RECORD_FORMAT,
    EXPORT_STATEMENT_RECORD_SIZE,
    HIDDEN_EXPORT_KIND_BITS,
    INDIRECT_EXPORT_RECORD_FORMAT,
    INDIRECT_EXPORT_RECORD_SIZE,
    REQUIRED_NAME_RECORD_FORMAT,
    REQUIRED_NAME_RECORD_SIZE,
    SYNTHETIC_EXPORT_RECORD_FORMAT,
    SYNTHETIC_EXPORT_RECORD_SIZE,
    decode_slot,
    name_of_kind,
)
from .modules_records import Export, RequiredName, Slot, SyntheticExport


class ExportTables(object):
    """
    Decodes the export runs that the module table keeps.
    """

    def _read_export_statements(self):
        """
        Read the export statements, which name the specifier of a re-export.

        Returns:
            dict: Required-name index to (export name, specifier, drops export if absent, is of star).
        """
        raw = self._raw('exportStatements', EXPORT_STATEMENT_RECORD_SIZE)
        statements = {}
        for offset in range(0, len(raw), EXPORT_STATEMENT_RECORD_SIZE):
            required, export_word, specifier_word = struct.unpack_from(EXPORT_STATEMENT_RECORD_FORMAT, raw, offset)
            statements[required] = (
                self._text(export_word & 0x7FFFFFFF),
                self._text(specifier_word & 0x7FFFFFFF),
                bool(export_word >> 31),
                bool(specifier_word >> 31),
            )
        return statements

    def _exports_of(self, index):
        """
        Decode the exports of one module, leaving out the hidden instance entries.

        Args:
            index (int): Module index.

        Returns:
            list: Export per visible export of the module.

        Raises:
            ImageError: When an indirect export names a row that is not there.
        """
        exports = []
        first, end = self._span('first_export', index, len(self.export_raw) // EXPORT_RECORD_SIZE)
        for row in range(first, end):
            word, value = struct.unpack_from(EXPORT_RECORD_FORMAT, self.export_raw, row * EXPORT_RECORD_SIZE)
            kind_bits = word >> 24 & 7
            if kind_bits >= HIDDEN_EXPORT_KIND_BITS:
                continue
            kind = name_of_kind(EXPORT_KIND_NAMES, kind_bits)
            local = None
            target = None
            import_name = None
            if kind == 'variable':
                local = Slot(*decode_slot(value))
            elif kind == 'namespace':
                target = value
            else:
                target, import_name_or_slot = self._indirect_row(value)
                if kind == 'indirect':
                    import_name = self._text(import_name_or_slot)
                else:
                    local = Slot(*decode_slot(import_name_or_slot))
            exports.append(Export(
                self._text(word & 0xFFFFFF),
                kind,
                local,
                target,
                import_name,
                bool(word >> 30 & 1),
                bool(word >> 31 & 1),
                bool(word >> 29 & 1),
            ))
        return exports

    def _indirect_row(self, row):
        """
        Read one row of the indirect export table.

        Args:
            row (int): Index of the row.

        Returns:
            tuple: (module index, second word of the row).

        Raises:
            ImageError: When the row is past the table.
        """
        count = len(self.indirect_raw) // INDIRECT_EXPORT_RECORD_SIZE
        if row >= count:
            raise ImageError('an export names indirect row {}, past {} rows'.format(row, count))
        return struct.unpack_from(INDIRECT_EXPORT_RECORD_FORMAT, self.indirect_raw, row * INDIRECT_EXPORT_RECORD_SIZE)

    def _synthetic_exports_of(self, index):
        """
        Decode the synthetic exports of one module, which the runtime fills in.

        Args:
            index (int): Module index.

        Returns:
            list: SyntheticExport per synthetic export of the module.
        """
        first, end = self._span('first_synthetic_export', index, len(self.synthetic_raw) // SYNTHETIC_EXPORT_RECORD_SIZE)
        exports = []
        for row in range(first, end):
            word, slot = struct.unpack_from(SYNTHETIC_EXPORT_RECORD_FORMAT, self.synthetic_raw, row * SYNTHETIC_EXPORT_RECORD_SIZE)
            has_variable = bool(word >> 25 & 1)
            exports.append(SyntheticExport(
                self._text(word & 0xFFFFFF),
                bool(word >> 24 & 1),
                has_variable,
                bool(word >> 26 & 1),
                bool(word >> 27 & 1),
                Slot(*decode_slot(slot)) if has_variable else None,
            ))
        return exports

    def _required_names_of(self, index):
        """
        Decode the names that a module needs other modules to export.

        Args:
            index (int): Module index.

        Returns:
            list: RequiredName per required name of the module, with its export statement when it has one.
        """
        first, end = self._span('first_required_name', index, len(self.required_raw) // REQUIRED_NAME_RECORD_SIZE)
        names = []
        for row in range(first, end):
            exporter_word, name = struct.unpack_from(REQUIRED_NAME_RECORD_FORMAT, self.required_raw, row * REQUIRED_NAME_RECORD_SIZE)
            export_name, specifier, drops, is_of_star = self.statements.get(row, (None, None, False, False))
            names.append(RequiredName(
                exporter_word & 0x7FFFFFFF,
                self._text(name),
                bool(exporter_word >> 31),
                export_name,
                specifier,
                drops,
                is_of_star,
            ))
        return names
