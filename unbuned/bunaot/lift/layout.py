"""
Place every lifted function in the source module it came from.

Every module with code has one source function that holds its top-level
code, and those bodies ascend with the modules, so each module owns the
source functions from its body up to the next body. A closure counts as the
source function it runs, so parts of a function, such as the body of an
async function, go with the function they belong to. Functions the ranges
do not settle go with the function that creates them, and class members go
with their constructor. Functions nothing places are grouped by code order
instead.
"""

import bisect
import collections
import re

BUN_ROOT = re.compile(r'^(?:[A-Za-z]:[\\/]~BUN[\\/]root|/\$bunfs/root)[\\/]')
UNSAFE_PATH_CHARACTERS = re.compile(r'[<>:"|?*\x00-\x1f]')
UNPLACED_DIRECTORY = 'unplaced'
CODE_MODULE_KINDS = frozenset(('esm', 'commonjs', 'data', 'runtime_source'))
LIBRARY_FLAG_SHIFT = 13
LIBRARY_FLAG_VALUE = 2
MODULE_CODE_TYPE = 3
UNNAMED_MODULE = 'modules/module-{}.js'


def module_file(module):
    """
    The relative output path for a module's functions.

    Args:
        module (Module): The module.

    Returns:
        str: A forward-slash path ending in `.js`.
    """
    path = module.path or ''
    if not path or path.startswith('#'):
        return UNNAMED_MODULE.format(module.index)
    path = BUN_ROOT.sub('', path).replace('\\', '/')
    path = UNSAFE_PATH_CHARACTERS.sub('_', path)
    parts = [part for part in path.split('/') if part not in ('', '.', '..')]
    if not parts:
        return UNNAMED_MODULE.format(module.index)
    if not parts[-1].endswith(('.js', '.mjs', '.cjs')):
        parts[-1] += '.js'
    return 'modules/' + '/'.join(parts)


def class_owners(objects):
    """
    The constructor that owns each class member function.

    Args:
        objects (ObjectTable): The image's object tables.

    Returns:
        dict: Member FunctionID to its class's constructor FunctionID.
    """
    owners = {}
    for record in objects.classes:
        if record.constructor_function is None:
            continue
        for member in record.members:
            if member.function is not None:
                owners.setdefault(member.function, record.constructor_function)
    return owners


def canonical(functions, function_id):
    """
    The source function whose code a FunctionID runs.

    Args:
        functions (FunctionTable): The function tables.
        function_id (int): FunctionID, a source function or a closure of one.

    Returns:
        int: The source FunctionID, or the FunctionID itself when the tables do not say.
    """
    source = source_of(functions, function_id)
    return function_id if source is None else source


def is_library_file(module):
    """
    Whether a module is engine library source compiled into the program rather than a module of its own.

    Args:
        module (Module): The module.

    Returns:
        bool: True for a library file.
    """
    return module.kind == 'esm' and (module.raw['flags'] >> LIBRARY_FLAG_SHIFT & 3) == LIBRARY_FLAG_VALUE


def has_code(module):
    """
    Whether a module has a function of its own that holds its top-level code.

    Args:
        module (Module): The module.

    Returns:
        bool: True when the image compiled code for the module.
    """
    return module.kind in CODE_MODULE_KINDS and not is_library_file(module)


def module_bodies(context):
    """
    The source function that holds each module's top-level code.

    Every module with code has one source function marked as module code, and
    both ascend together, so the n-th marked function belongs to the n-th
    module with code. The functions after a body up to the next one are the
    module's own, unless a library file follows the module.

    Args:
        context (ProgramContext): The program's tables.

    Returns:
        list: (source FunctionID, module, whether a library file follows) in ascending order.
    """
    functions = context.functions
    marked = []
    for source in range(functions.closure_first):
        try:
            info = functions.function(source)
        except (IndexError, ValueError):
            continue
        if info.trace.code_type == MODULE_CODE_TYPE or info.kind.is_commonjs_module:
            marked.append(source)
    bodies = []
    for module in context.modules:
        if is_library_file(module) and bodies:
            source, owner, _ = bodies[-1]
            bodies[-1] = (source, owner, True)
        if not has_code(module) or len(bodies) == len(marked):
            continue
        bodies.append((marked[len(bodies)], module, False))
    return bodies


def assign_modules(context, creates):
    """
    Find the module of every source function.

    A function belongs to the module whose body is the last one at or below
    its source FunctionID. Functions behind a body that a library file
    follows, and functions below the first body, are placed by what creates
    them instead: closures and class members go with the function that
    creates or owns them.

    Args:
        context (ProgramContext): The program's tables.
        creates (dict): FunctionID to the FunctionIDs its code creates.

    Returns:
        dict: Source FunctionID to the output path of its module.
    """
    functions = context.functions
    bodies = module_bodies(context)
    starts = [source for source, _, _ in bodies]
    paths = [module_file(module) for _, module, _ in bodies]
    placed = {}
    for source in {canonical(functions, function_id) for function_id in creates}:
        position = bisect.bisect_right(starts, source) - 1
        if position < 0:
            continue
        if starts[position] == source or not bodies[position][2]:
            placed[source] = paths[position]
    graph = collections.defaultdict(set)
    for function_id, created in creates.items():
        graph[canonical(functions, function_id)].update(canonical(functions, child) for child in created)
    for member, constructor in class_owners(context.objects).items():
        graph[canonical(functions, constructor)].add(canonical(functions, member))
    queue = collections.deque(placed)
    while queue:
        owner = queue.popleft()
        for child in graph.get(owner, ()):
            if child not in placed:
                placed[child] = placed[owner]
                queue.append(child)
    return placed


def source_of(functions, function_id):
    """
    The source function a function is a part of.

    Args:
        functions (FunctionTable): The function tables.
        function_id (int): FunctionID.

    Returns:
        int: The source FunctionID, or None when the tables do not say.
    """
    try:
        return functions.source_function_of(function_id)
    except (IndexError, ValueError):
        return None


def unplaced_file(unit_index, units_per_file):
    """
    The output path for a function no module reaches.

    Args:
        unit_index (int): The unit's index.
        units_per_file (int): Units grouped per file.

    Returns:
        str: A forward-slash path.
    """
    return '{}/units-{:06d}.js'.format(UNPLACED_DIRECTORY, unit_index // units_per_file * units_per_file)
