"""
Write the readable tree of an Electron application.

Each archive gets a folder named after it. A JavaScript file that holds
webpack or rspack module maps becomes a folder of its own, with one formatted
file per module, the code around the modules in `_chunk.js`, and a
`modules.json` index that maps every module id to its file, its line in the
original and the evidence behind its name. Other JavaScript is formatted in
place, and every other file is copied as it is.
"""

import concurrent.futures
import fnmatch
import json
import os
import re

from .asar import AsarArchive, safe_destination
from .bundles import chunk_ids, find_module_maps
from .errors import ArchiveError
from .naming import Namer, module_path

SCRIPT_EXTENSIONS = ('.js', '.mjs', '.cjs')
CHUNK_FILE = '_chunk.js'
INDEX_FILE = 'modules.json'
IDENT_INVALID = re.compile(r'[^\w$]')
COMMENT_END = '*/'
IN_FLIGHT_PER_WORKER = 4
WRAPPER_NAMES = [('module', '__webpack_module__'), ('exports', '__webpack_exports__'),
                 ('require', '__webpack_require__')]


def wanted(path, patterns):
    """
    Whether an archive path passes the include patterns.

    Args:
        path (str): Path inside the archive.
        patterns (list|None): Glob patterns or plain substrings; None takes everything.

    Returns:
        bool: True when the path should be written.
    """
    if not patterns:
        return True
    for pattern in patterns:
        if fnmatch.fnmatch(path, pattern) or pattern in path:
            return True
    return False


def write_text(path, text):
    """
    Write UTF-8 text, making its folder first.

    Args:
        path (str): Destination.
        text (str): Content.
    """
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)


def write_bytes(path, data):
    """
    Write bytes, making the folder first.

    Args:
        path (str): Destination.
        data (bytes): Content.
    """
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, 'wb') as handle:
        handle.write(data)


def comment(text):
    """
    Make text safe inside a block comment.

    Args:
        text (str): The text.

    Returns:
        str: The text with comment closers broken up and line breaks removed.
    """
    return text.replace(COMMENT_END, '* /').replace('\r', ' ').replace('\n', ' ')


def unique(relative, taken):
    """
    Make a relative path unique, ignoring case.

    Args:
        relative (str): Wanted path.
        taken (set): Lowercase paths already used, updated in place.

    Returns:
        str: The path, with a counter before the extension when it was taken.
    """
    candidate = relative
    stem, extension = os.path.splitext(relative)
    counter = 2
    while candidate.lower() in taken:
        candidate = '{}-{}{}'.format(stem, counter, extension)
        counter += 1
    taken.add(candidate.lower())
    return candidate


def line_of(text, index, cache):
    """
    One-based line number of an index.

    Args:
        text (str): Source text.
        index (int): Character index.
        cache (list): [last index, last line], updated in place so calls in order stay linear.

    Returns:
        int: The line.
    """
    last_index, last_line = cache
    if index < last_index:
        last_index, last_line = 0, 1
    line = last_line + text.count('\n', last_index, index)
    cache[0], cache[1] = index, line
    return line


def format_and_write(beautify, source, parameter_names, destination, header):
    """
    Format one script and write it, as a job a worker process can run.

    Args:
        beautify (callable): Picklable formatter taking source text and an optional `parameter_names` keyword.
        source (str): The source text.
        parameter_names (list|None): Candidate names for the parameters of a wrapper function.
        destination (str): File to write.
        header (str): Text written before the formatted source.

    Returns:
        str: The destination.
    """
    if parameter_names:
        formatted = beautify(source, parameter_names=parameter_names)
    else:
        formatted = beautify(source)
    write_text(destination, header + formatted + '\n')
    return destination


class Runner(object):
    """
    Runs formatting jobs in this process or in a pool of worker processes.
    """

    def __init__(self, jobs):
        """
        Start the workers.

        Args:
            jobs (int): Number of worker processes, 1 to run jobs here.
        """
        self.pool = concurrent.futures.ProcessPoolExecutor(jobs) if jobs > 1 else None
        self.limit = jobs * IN_FLIGHT_PER_WORKER
        self.pending = set()
        self.failures = []

    def submit(self, *job):
        """
        Run or queue one `format_and_write` job.

        Args:
            job (tuple): Its arguments.
        """
        if self.pool is None:
            self.collect_one(lambda: format_and_write(*job), job[3])
            return
        if len(self.pending) >= self.limit:
            self.drain(self.limit // 2)
        future = self.pool.submit(format_and_write, *job)
        future.destination = job[3]
        self.pending.add(future)

    def collect_one(self, call, destination):
        """
        Run a job here, recording a failure instead of raising it.

        Args:
            call (callable): The job.
            destination (str): Its output file.
        """
        try:
            call()
        except Exception as error:
            self.failures.append((destination, error))

    def drain(self, keep):
        """
        Wait until at most `keep` jobs are pending.

        Args:
            keep (int): Jobs that may stay queued.
        """
        while len(self.pending) > keep:
            done, self.pending = concurrent.futures.wait(self.pending, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in done:
                error = future.exception()
                if error is not None:
                    self.failures.append((future.destination, error))

    def close(self):
        """
        Wait for every job and stop the workers.

        Returns:
            list: (destination, error) for each job that failed.
        """
        if self.pool is not None:
            self.drain(0)
            self.pool.shutdown()
        return self.failures


def split_chunk(text, archive_path, folder, beautify, runner):
    """
    Write the modules of one bundle file.

    Args:
        text (str): Source of the file.
        archive_path (str): Its path inside the archive.
        folder (str): Destination folder for its modules.
        beautify (callable): Formatter from source text and optional wrapper parameter names to source text.
        runner (Runner): Where the formatting jobs run.

    Returns:
        int: Number of modules written, zero when the file holds no module map.
    """
    maps = find_module_maps(text)
    if not maps:
        return 0
    namer = Namer({module.key: text[module.body_start:module.body_end]
                   for module_map in maps for module in module_map.modules})
    taken = {CHUNK_FILE, INDEX_FILE}
    records = []
    pieces = []
    cursor = 0
    lines = [0, 1]
    for module_map in maps:
        for module in module_map.modules:
            body = text[module.body_start:module.body_end]
            evidence = namer.evidence(module.key, body)
            relative = unique(module_path(module.key, evidence), taken)
            line = line_of(text, module.start, lines)
            header = ['/* webpack module {} of {}, line {} */'.format(comment(module.key), comment(archive_path), line)]
            if evidence is not None:
                header.append('/* named from {}: {} */'.format(evidence.kind, comment(evidence.proof)))
            name = 'module_' + IDENT_INVALID.sub('_', module.key)
            source = 'function {}({}) {}'.format(name, ', '.join(module.parameters), body)
            runner.submit(beautify, source, WRAPPER_NAMES, os.path.join(folder, *relative.split('/')),
                          '\n'.join(header) + '\n')
            pieces.append(text[cursor:module.body_start])
            pieces.append('{{ /* module {} is in {} */ }}'.format(comment(module.key), comment(relative)))
            cursor = module.body_end
            records.append({
                'id': module.key,
                'file': relative,
                'line': line,
                'map': module_map.form,
                'parameters': module.parameters,
                'evidence': None if evidence is None else {'kind': evidence.kind, 'name': evidence.name, 'proof': evidence.proof},
            })
    pieces.append(text[cursor:])
    runner.submit(beautify, ''.join(pieces), None, os.path.join(folder, CHUNK_FILE), '')
    index = {'source': archive_path, 'chunk_ids': chunk_ids(text), 'modules': records}
    write_text(os.path.join(folder, INDEX_FILE), json.dumps(index, indent=2) + '\n')
    return len(records)


def extract_archive(archive_file, output_dir, beautify, include=None, progress=None, jobs=1):
    """
    Write the readable tree of one archive.

    Args:
        archive_file (str): Path of the `.asar` file.
        output_dir (str): Folder that receives a folder named after the archive.
        beautify (callable): Picklable formatter from source text, and optional wrapper parameter names, to source text.
        include (list|None): Glob patterns or substrings of archive paths to write; None writes all.
        progress (callable|None): Called with one line of text per file written.
        jobs (int): Worker processes that format scripts.

    Returns:
        dict: Counts: `files`, `scripts`, `bundles`, `modules`, `copied`, `skipped`, `failed`.
    """
    archive = AsarArchive(archive_file)
    root = os.path.join(output_dir, os.path.basename(archive_file))
    counts = {'files': 0, 'scripts': 0, 'bundles': 0, 'modules': 0, 'copied': 0, 'skipped': 0, 'failed': 0}
    runner = Runner(jobs)
    try:
        for path in archive.files():
            if not wanted(path, include):
                continue
            try:
                destination = safe_destination(root, path)
                data = archive.read(path)
            except (ArchiveError, OSError) as error:
                counts['skipped'] += 1
                if progress:
                    progress('Skipped {}: {}'.format(path, error))
                continue
            counts['files'] += 1
            text = None
            if path.lower().endswith(SCRIPT_EXTENSIONS):
                try:
                    text = data.decode('utf-8')
                except UnicodeDecodeError:
                    text = None
            if text is None:
                write_bytes(destination, data)
                counts['copied'] += 1
                continue
            counts['scripts'] += 1
            try:
                written = split_chunk(text, path, os.path.splitext(destination)[0], beautify, runner)
            except ArchiveError:
                written = 0
            if written:
                counts['bundles'] += 1
                counts['modules'] += written
                if progress:
                    progress('Split {} into {} modules'.format(path, written))
                continue
            runner.submit(beautify, text, None, destination, '')
    finally:
        failures = runner.close()
    counts['failed'] = len(failures)
    if progress:
        for destination, error in failures:
            progress('Failed {}: {}'.format(destination, error))
    return counts
