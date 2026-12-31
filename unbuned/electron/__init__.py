"""
Readable source from Electron applications: asar archives and the webpack
or rspack bundles inside them, split into one formatted file per module,
with a report of the prompts, feature flags and URLs the code holds.
"""

from .asar import AsarArchive, AsarEntry, safe_destination
from .bundles import Module, ModuleMap, chunk_ids, find_module_maps
from .errors import ArchiveError
from .findings import collect_findings, write_findings
from .locate import find_archives
from .naming import Evidence, evidence_of, module_path
from .writer import extract_archive

__all__ = [
    'ArchiveError',
    'AsarArchive',
    'AsarEntry',
    'Evidence',
    'Module',
    'ModuleMap',
    'chunk_ids',
    'collect_findings',
    'evidence_of',
    'extract_archive',
    'find_archives',
    'find_module_maps',
    'module_path',
    'safe_destination',
    'write_findings',
]
