"""
Reader for Electron's asar archives.

An archive starts with a Chromium pickle that holds the size of a second
pickle, and that one holds a JSON header. The header is a tree of folders and
files; every file names its size and its offset from the end of the header,
or is marked `unpacked`, in which case it lives in the `<archive>.unpacked`
folder beside the archive, or is a `link` to another entry. Files are read on
demand, so an archive of any size stays out of memory.
"""

import json
import os
import posixpath
import struct

from .errors import ArchiveError

PICKLE_HEAD = struct.Struct('<4I')
UNPACKED_SUFFIX = '.unpacked'
LINK_LIMIT = 32


class AsarEntry(object):
    """
    One file of an archive.
    """

    def __init__(self, path, size, offset, unpacked, link, executable):
        """
        Hold what the header says about a file.

        Args:
            path (str): Path inside the archive, with forward slashes.
            size (int): Size in bytes.
            offset (int|None): Offset from the end of the header, or None for unpacked files and links.
            unpacked (bool): Whether the file lives in the `.unpacked` folder.
            link (str|None): Target path of a link, or None.
            executable (bool): Whether the header marks the file executable.
        """
        self.path = path
        self.size = size
        self.offset = offset
        self.unpacked = unpacked
        self.link = link
        self.executable = executable


class AsarArchive(object):
    """
    An asar archive opened for reading.
    """

    def __init__(self, path):
        """
        Read the header of an archive.

        Args:
            path (str): Path of the `.asar` file.

        Raises:
            ArchiveError: When the file is not an asar archive.
        """
        self.path = os.path.abspath(path)
        with open(self.path, 'rb') as handle:
            head = handle.read(PICKLE_HEAD.size)
            if len(head) != PICKLE_HEAD.size:
                raise ArchiveError('{} is too short to be an asar archive'.format(path))
            size_field, header_size, header_payload, string_size = PICKLE_HEAD.unpack(head)
            if size_field != 4 or header_payload + 4 != header_size or string_size > header_payload:
                raise ArchiveError('{} does not start with an asar header'.format(path))
            raw = handle.read(string_size)
        try:
            header = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError) as error:
            raise ArchiveError('{} has an unreadable header: {}'.format(path, error))
        if not isinstance(header, dict) or 'files' not in header:
            raise ArchiveError('{} has a header without files'.format(path))
        self.base = 8 + header_size
        self.entries = {}
        self.walk(header, '')

    def walk(self, node, prefix):
        """
        Record every file of a header folder.

        Args:
            node (dict): A folder of the header.
            prefix (str): Path of the folder inside the archive.
        """
        for name, entry in node.get('files', {}).items():
            path = prefix + name
            if 'files' in entry:
                self.walk(entry, path + '/')
                continue
            link = entry.get('link')
            unpacked = bool(entry.get('unpacked'))
            offset = None if unpacked or link is not None else int(entry.get('offset', 0))
            self.entries[path] = AsarEntry(path, int(entry.get('size', 0)), offset, unpacked, link,
                                           bool(entry.get('executable')))

    def files(self):
        """
        Paths of every file, sorted.

        Returns:
            list: The paths.
        """
        return sorted(self.entries)

    def resolve(self, path):
        """
        Follow links to the entry that holds the bytes.

        Args:
            path (str): Path inside the archive.

        Returns:
            AsarEntry: The entry.

        Raises:
            ArchiveError: For a missing entry or a link loop.
        """
        for _ in range(LINK_LIMIT):
            entry = self.entries.get(path)
            if entry is None:
                raise ArchiveError('{} is not in {}'.format(path, self.path))
            if entry.link is None:
                return entry
            path = posixpath.normpath(entry.link).lstrip('/')
        raise ArchiveError('{} links too deep in {}'.format(path, self.path))

    def read(self, path):
        """
        Read one file.

        Args:
            path (str): Path inside the archive.

        Returns:
            bytes: The file's bytes.
        """
        entry = self.resolve(path)
        if entry.unpacked:
            location = os.path.join(self.path + UNPACKED_SUFFIX, *entry.path.split('/'))
            with open(location, 'rb') as handle:
                return handle.read()
        with open(self.path, 'rb') as handle:
            handle.seek(self.base + entry.offset)
            data = handle.read(entry.size)
        if len(data) != entry.size:
            raise ArchiveError('{} is cut short in {}'.format(path, self.path))
        return data


def safe_destination(root, path):
    """
    Place an archive path under an output folder, refusing paths that leave it.

    Args:
        root (str): Output folder.
        path (str): Path inside the archive.

    Returns:
        str: The destination path.

    Raises:
        ArchiveError: When the path is absolute, names a drive or climbs out of the folder.
    """
    parts = path.replace('\\', '/').split('/')
    if path.startswith('/') or any(part in ('', '.', '..') for part in parts) or ':' in parts[0]:
        raise ArchiveError('refusing unsafe archive path {!r}'.format(path))
    root = os.path.abspath(root)
    destination = os.path.abspath(os.path.join(root, *parts))
    if os.path.commonpath([root, destination]) != root:
        raise ArchiveError('refusing archive path {!r} outside the output folder'.format(path))
    return destination
