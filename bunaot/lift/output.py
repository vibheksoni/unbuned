"""
Write a lifted program to disk, one file per source module.

Workers print function references as placeholders; here every function gets
its final name, every unit its module file, and the placeholders are
replaced as each file is written. An index maps every unit to its file,
FunctionID, name and the functions it creates and calls.
"""

import collections
import json
import os

from .ir import PLACEHOLDER
from .layout import assign_modules, canonical, unplaced_file
from .naming import choose_names
from .prelude import PRELUDE, PRELUDE_NAME

FUNCTIONS_DIRECTORY = 'functions'
INDEX_NAME = 'functions.json'


def referenced_functions(records):
    """
    Every FunctionID the lifted units define or mention.

    Args:
        records (list): Index records with `function`, `creates`, `calls` and `hints`.

    Returns:
        list: Sorted FunctionIDs.
    """
    found = set()
    for record in records:
        if record['function'] is not None:
            found.add(record['function'])
        found.update(record['creates'])
        found.update(record['calls'])
        found.update(function_id for function_id, _ in record['hints'])
    return sorted(found)


def remove_previous(output_dir):
    """
    Delete the function files an earlier run listed in its index.

    Args:
        output_dir (str): The output directory.
    """
    index_path = os.path.join(output_dir, INDEX_NAME)
    if not os.path.isfile(index_path):
        return
    try:
        with open(index_path, encoding='utf-8') as handle:
            previous = json.load(handle)
    except (OSError, ValueError):
        return
    root = os.path.realpath(os.path.join(output_dir, FUNCTIONS_DIRECTORY))
    for name in {record.get('file') for record in previous if isinstance(record, dict) and record.get('file')}:
        path = os.path.realpath(os.path.join(output_dir, name))
        if path.startswith(root + os.sep) and os.path.isfile(path):
            os.remove(path)


def distinct_paths(paths):
    """
    Map output paths to ones that stay distinct on case-insensitive file systems.

    Args:
        paths (iterable): Relative paths.

    Returns:
        dict: Each path to the path to write.
    """
    chosen = {}
    taken = {}
    for path in sorted(set(paths)):
        key = path.lower()
        if key not in taken:
            taken[key] = path
            chosen[path] = path
            continue
        stem, extension = os.path.splitext(path)
        number = 2
        while '{}-{}{}'.format(stem, number, extension).lower() in taken:
            number += 1
        unique = '{}-{}{}'.format(stem, number, extension)
        taken[unique.lower()] = unique
        chosen[path] = unique
    return chosen


def write_program(context, pieces, records, output_dir, units_per_file):
    """
    Name every function, group units by module and write the files and index.

    Args:
        context (ProgramContext): The program's tables.
        pieces (list): (unit index, text) pairs with placeholder references.
        records (list): Index records, one per unit, as `lift_range` builds them.
        output_dir (str): Directory to write into.
        units_per_file (int): Units per file for functions no module reaches.

    Returns:
        int: Number of function files written, not counting the guide to invented names.
    """
    names = choose_names(context, referenced_functions(records), [hint for record in records for hint in record['hints']])
    creates = {record['function']: record['creates'] for record in records if record['function'] is not None}
    placed = assign_modules(context, creates)
    by_unit = {record['unit']: record for record in records}
    groups = collections.defaultdict(list)
    for index, text in pieces:
        function_id = by_unit[index]['function']
        path = placed.get(canonical(context.functions, function_id)) if function_id is not None else None
        groups[path or unplaced_file(index, units_per_file)].append((index, text))
    paths = distinct_paths(groups)
    remove_previous(output_dir)

    def name_of(match):
        """
        Replace one placeholder.

        Args:
            match (re.Match): The placeholder.

        Returns:
            str: The function's name.
        """
        function_id = int(match.group(1))
        return names.get(function_id) or 'f{}'.format(function_id)

    for path, members in groups.items():
        relative = FUNCTIONS_DIRECTORY + '/' + paths[path]
        target = os.path.join(output_dir, *relative.split('/'))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        members.sort()
        with open(target, 'w', encoding='utf-8', errors='backslashreplace') as handle:
            handle.write(PLACEHOLDER.sub(name_of, '\n'.join(text for _, text in members)))
        for index, _ in members:
            record = by_unit[index]
            record['file'] = relative
            if record['function'] is not None:
                record['name'] = names.get(record['function'], record['name'])
    os.makedirs(os.path.join(output_dir, FUNCTIONS_DIRECTORY), exist_ok=True)
    with open(os.path.join(output_dir, FUNCTIONS_DIRECTORY, PRELUDE_NAME), 'w', encoding='utf-8') as handle:
        handle.write(PRELUDE)
    index = sorted(records, key=lambda record: record['unit'])
    for record in index:
        del record['hints']
    with open(os.path.join(output_dir, INDEX_NAME), 'w', encoding='utf-8') as handle:
        json.dump(index, handle, indent=1)
    return len(groups)
