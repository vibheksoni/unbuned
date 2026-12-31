"""
Lift every compiled unit of an image and write the JavaScript to disk.

Units are lifted in ranges by worker processes; each worker opens the
executable itself, so nothing large crosses process boundaries. Workers
print function references as placeholders; once every unit is lifted the
functions are named, grouped into one file per source module and written,
with an index that maps every unit to its file, FunctionID and name.
"""

import hashlib
import mmap
import multiprocessing
import os
import pickle
import sys
import threading
import time
import traceback

from ..architecture import ARM64
from ..image import Image
from .arm64 import Arm64FunctionLifter
from .arm64 import shared_targets as arm64_shared_targets
from .context import ProgramContext
from .facts import collect_facts
from .function_lifter import FunctionLifter, render_function
from .ir import ReferenceStyle
from .output import write_program
from .prepass import analyze, seed, shared_targets
from .semantics import Semantics

UNITS_PER_FILE = 1000
UNITS_PER_TASK = 200
DEEP_STACK_BYTES = 128 << 20
DEEP_RECURSION_LIMIT = 60000
OFFSETS_PER_TASK = 64
STUB_CACHE_NAME = 'stubs.cache'
STUB_CACHE_VERSION = 1
FINGERPRINT_BYTES = 1 << 20
WORKER_STATE = {}
NO_FACTS = {'creates': [], 'calls': [], 'hints': []}


def open_context(executable, image_offset):
    """
    Open an executable and read the tables of its image.

    Args:
        executable (str): Path of the executable.
        image_offset (int): File offset of the image.

    Returns:
        tuple: (ProgramContext, FunctionLifter, open file, mmap).
    """
    handle = open(executable, 'rb')
    data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
    context = ProgramContext(Image(data, image_offset))
    return context, lifter_for(context), handle, data


def lifter_for(context):
    """
    The function lifter for the architecture of a context.

    Args:
        context (ProgramContext): The program's tables.

    Returns:
        object: An `Arm64FunctionLifter` for AArch64 code, else a `FunctionLifter`.
    """
    if context.architecture == ARM64:
        return Arm64FunctionLifter(context)
    return FunctionLifter(context, Semantics(context))


def initialize_worker(executable, image_offset, cache_path=None):
    """
    Set up a worker process.

    Args:
        executable (str): Path of the executable.
        image_offset (int): File offset of the image.
        cache_path (str): Stub cache to seed from before the first lift, or None.
    """
    context, lifter, handle, data = open_context(executable, image_offset)
    WORKER_STATE['context'] = context
    WORKER_STATE['lifter'] = lifter
    WORKER_STATE['keep'] = (handle, data)
    WORKER_STATE['image_offset'] = image_offset
    WORKER_STATE['cache_path'] = cache_path
    WORKER_STATE['seeded'] = cache_path is None


def seed_worker():
    """
    Load the stub cache into this worker's context once.
    """
    if WORKER_STATE.get('seeded', True):
        return
    context = WORKER_STATE['context']
    fingerprint = build_fingerprint(context, WORKER_STATE['image_offset'])
    described, classified, _ = load_stub_cache(WORKER_STATE['cache_path'], fingerprint)
    seed(context, described, classified)
    WORKER_STATE['seeded'] = True


def targets_of_range(bounds):
    """
    Shared targets of a range of units, in a worker.

    Args:
        bounds (tuple): (first unit index, end unit index).

    Returns:
        set: Code offsets.
    """
    context = WORKER_STATE['context']
    if context.architecture == ARM64:
        return arm64_shared_targets(context, bounds[0], bounds[1])
    return shared_targets(context, bounds[0], bounds[1])


def analyze_offsets(offsets):
    """
    Analyze shared entries in a worker.

    Args:
        offsets (list): Code offsets.

    Returns:
        tuple: What `analyze` returns.
    """
    return analyze(WORKER_STATE['context'], offsets)


def build_fingerprint(context, image_offset):
    """
    Identify the code of an image, for reusing stub analyses.

    Args:
        context (ProgramContext): The program's tables.
        image_offset (int): File offset of the image.

    Returns:
        str: A digest of the image's place, code size and shared code.
    """
    digest = hashlib.sha256()
    digest.update('{}:{}:{}:{}'.format(STUB_CACHE_VERSION, image_offset, len(context.code), context.end_of_shared_code).encode())
    digest.update(bytes(context.code[:min(context.end_of_shared_code, FINGERPRINT_BYTES)]))
    return digest.hexdigest()


def load_stub_cache(path, fingerprint):
    """
    Read stub analyses saved for the same image.

    Args:
        path (str): Cache file.
        fingerprint (str): Fingerprint of the image.

    Returns:
        tuple: (stub descriptions, leaf classifications, set of unit ranges already scanned), empty when there is no usable cache.
    """
    try:
        with open(path, 'rb') as handle:
            saved = pickle.load(handle)
    except (OSError, EOFError, pickle.UnpicklingError, AttributeError, ImportError):
        return {}, {}, set()
    if not isinstance(saved, dict) or saved.get('fingerprint') != fingerprint:
        return {}, {}, set()
    return saved.get('described', {}), saved.get('classified', {}), set(saved.get('scanned', ()))


def save_stub_cache(path, fingerprint, described, classified, scanned):
    """
    Save stub analyses for later runs on the same image.

    Args:
        path (str): Cache file.
        fingerprint (str): Fingerprint of the image.
        described (dict): Stub descriptions.
        classified (dict): Leaf classifications.
        scanned (set): Unit ranges whose targets are all analyzed.
    """
    temporary = path + '.part'
    saved = {'fingerprint': fingerprint, 'described': described, 'classified': classified, 'scanned': sorted(scanned)}
    with open(temporary, 'wb') as handle:
        pickle.dump(saved, handle, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(temporary, path)


def prepare_stubs(pool, ranges, known=frozenset()):
    """
    Analyze every shared entry the ranges reach, spread over a pool.

    Args:
        pool (Pool): Workers set up by `initialize_worker`.
        ranges (list): (first, end) unit ranges.
        known (set): Offsets already analyzed.

    Returns:
        tuple: (stub descriptions, leaf classifications), keyed by offset.
    """
    targets = set()
    for found in pool.imap_unordered(targets_of_range, ranges):
        targets |= found
    ordered = sorted(targets - set(known))
    tasks = [ordered[place::max(1, len(ordered) // OFFSETS_PER_TASK)] for place in range(max(1, len(ordered) // OFFSETS_PER_TASK))]
    described = {}
    classified = {}
    for part_described, part_classified in pool.imap_unordered(analyze_offsets, tasks):
        described.update(part_described)
        classified.update(part_classified)
    return described, classified


def describe_unit(context, unit):
    """
    One line describing a unit, printed above its function.

    Args:
        context (ProgramContext): The program's tables.
        unit (Unit): The unit.

    Returns:
        str: The description.
    """
    parts = ['unit {}'.format(unit.index), 'code 0x{:x}'.format(unit.start)]
    if unit.function_id is not None:
        parts.append('function {}'.format(unit.function_id))
        source = context.functions.source_function_of(unit.function_id)
        if source is not None and source != unit.function_id:
            parts.append('source {}'.format(source))
    return '/* {} */'.format(', '.join(parts))


def lift_one(lifter, unit):
    """
    Lift and print one unit.

    Args:
        lifter (FunctionLifter): The lifter.
        unit (Unit): The unit.

    Returns:
        tuple: (JavaScript text, function name, facts from `collect_facts`).
    """
    lifted = lifter.lift_unit(unit)
    return render_function(lifted), lifted.name, collect_facts(lifted.body)


def lift_deep(lifter, unit):
    """
    Lift a unit too deeply nested for the default stack, on a thread with a large one.

    Args:
        lifter (FunctionLifter): The lifter.
        unit (Unit): The unit.

    Returns:
        tuple: (JavaScript text, function name, facts from `collect_facts`).

    Raises:
        Exception: Whatever lifting the unit raised.
    """
    outcome = {}

    def work():
        """
        Lift the unit and keep the result or the error.
        """
        try:
            outcome['result'] = lift_one(lifter, unit)
        except Exception as error:
            outcome['error'] = error

    limit = sys.getrecursionlimit()
    previous = threading.stack_size(DEEP_STACK_BYTES)
    sys.setrecursionlimit(DEEP_RECURSION_LIMIT)
    try:
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()
    finally:
        threading.stack_size(previous)
        sys.setrecursionlimit(limit)
    if 'error' in outcome:
        raise outcome['error']
    return outcome['result']


def lift_range(bounds):
    """
    Lift a range of units in a worker.

    Function references print as placeholders, so the main process can name
    every function once all of them are lifted.

    Args:
        bounds (tuple): (first unit index, end unit index).

    Returns:
        tuple: (list of (unit index, text) pieces, list of index records, number of failures).
    """
    first, end = bounds
    seed_worker()
    context = WORKER_STATE['context']
    lifter = WORKER_STATE['lifter']
    ReferenceStyle.placeholders = True
    pieces = []
    records = []
    failures = 0
    for index in range(first, end):
        unit = context.functions.units[index]
        header = describe_unit(context, unit)
        facts = NO_FACTS
        try:
            try:
                text, name, facts = lift_one(lifter, unit)
            except RecursionError:
                text, name, facts = lift_deep(lifter, unit)
        except Exception as error:
            failures += 1
            name = None
            text = '/* lifting failed: {} */'.format(' '.join(traceback.format_exception_only(type(error), error)).strip())
        pieces.append((index, '{}\n{}\n'.format(header, text)))
        record = {'unit': index, 'code': unit.start, 'function': unit.function_id, 'name': name}
        record.update(facts)
        records.append(record)
    return pieces, records, failures


def lift_program(executable, image_offset, output_dir, first=0, count=None, jobs=None, progress=None):
    """
    Lift units of an image and write them as JavaScript files.

    Args:
        executable (str): Path of the executable.
        image_offset (int): File offset of the image.
        output_dir (str): Directory to write into.
        first (int): First unit to lift.
        count (int): Number of units, all from `first` when None.
        jobs (int): Worker processes; one per CPU when None, in-process when 1.
        progress (callable): Called with (units done, units total) as ranges finish.

    Returns:
        dict: Summary with the unit count, failures, files and seconds taken.
    """
    started = time.time()
    context, lifter, handle, data = open_context(executable, image_offset)
    cache_path = os.path.join(output_dir, STUB_CACHE_NAME)
    fingerprint = build_fingerprint(context, image_offset)
    described, classified, scanned = load_stub_cache(cache_path, fingerprint)
    total_units = len(context.functions.units)
    end = total_units if count is None else min(total_units, first + count)
    ranges = [(start, min(start + UNITS_PER_TASK, end)) for start in range(first, end, UNITS_PER_TASK)]
    jobs = jobs or os.cpu_count() or 1
    pieces = []
    records = []
    failures = 0

    def accept(result):
        """
        Keep one finished range.

        Args:
            result (tuple): What `lift_range` returned.
        """
        nonlocal failures
        range_pieces, range_records, failed = result
        pieces.extend(range_pieces)
        records.extend(range_records)
        failures += failed
        if progress:
            progress(len(records), end - first)

    os.makedirs(output_dir, exist_ok=True)
    if jobs == 1 or len(ranges) == 1:
        seed(context, described, classified)
        WORKER_STATE['context'] = context
        WORKER_STATE['lifter'] = lifter
        WORKER_STATE['seeded'] = True
        previous = ReferenceStyle.placeholders
        try:
            for bounds in ranges:
                accept(lift_range(bounds))
        finally:
            ReferenceStyle.placeholders = previous
    else:
        data.close()
        handle.close()
        with multiprocessing.Pool(jobs, initialize_worker, (executable, image_offset, cache_path)) as pool:
            unscanned = [bounds for bounds in ranges if bounds not in scanned]
            if unscanned:
                fresh_described, fresh_classified = prepare_stubs(pool, unscanned, classified.keys())
                described.update(fresh_described)
                classified.update(fresh_classified)
                save_stub_cache(cache_path, fingerprint, described, classified, scanned | set(unscanned))
            for result in pool.imap_unordered(lift_range, ranges):
                accept(result)
        context, lifter, handle, data = open_context(executable, image_offset)
    try:
        files = write_program(context, pieces, records, output_dir, UNITS_PER_FILE)
    finally:
        data.close()
        handle.close()
    return {
        'units': end - first,
        'failures': failures,
        'files': files,
        'seconds': round(time.time() - started, 1),
    }
