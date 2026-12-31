"""
Choose a readable name for every lifted function.

Names come from the strongest evidence available. A name the image records
for the function comes first, then the name of the class member the function
implements, then the name the program most often stores the closure under.
Class members and stored closures are known by closure, while the code is
known by the source function the closure runs, so a source function without
a name of its own takes the name of its closure. A closure or other part of
a function without a name, such as the body of an async function, takes the
name of the function it belongs to. A name many
functions share keeps the FunctionID as a suffix, so every name is unique
and still says which function it is; a function without evidence keeps
`f<FunctionID>`.
"""

import collections
import re

from .layout import source_of

INVALID_CHARACTERS = re.compile(r'[^A-Za-z0-9_$]')
RESERVED_WORDS = frozenset((
    'arguments', 'await', 'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger', 'default', 'delete',
    'do', 'else', 'enum', 'eval', 'export', 'extends', 'false', 'finally', 'for', 'function', 'if', 'implements',
    'import', 'in', 'instanceof', 'interface', 'let', 'new', 'null', 'package', 'private', 'protected', 'public',
    'return', 'static', 'super', 'switch', 'this', 'throw', 'true', 'try', 'typeof', 'undefined', 'var', 'void',
    'while', 'with', 'yield',
))
ACCESSOR_PREFIXES = {'Getter': 'get_', 'Setter': 'set_'}
PART_SUFFIX = '_part'


def identifier(text):
    """
    A valid JavaScript identifier for a name.

    Args:
        text (str): The name.

    Returns:
        str: The identifier, or None when nothing usable remains.
    """
    cleaned = INVALID_CHARACTERS.sub('_', text.strip()).strip('_')
    if not cleaned:
        return None
    if cleaned[0].isdigit():
        cleaned = '_' + cleaned
    if cleaned in RESERVED_WORDS:
        cleaned += '_'
    return cleaned


def member_names(objects):
    """
    Names of the functions that implement class members.

    Args:
        objects (ObjectTable): The image's object tables.

    Returns:
        dict: FunctionID to name; getters and setters are prefixed `get_` and `set_`.
    """
    names = {}
    for record in objects.classes:
        for member in record.members:
            if member.function is None or not member.name:
                continue
            names.setdefault(member.function, ACCESSOR_PREFIXES.get(member.kind, '') + member.name)
    return names


def hinted_names(hints):
    """
    The name each closure is most often stored under.

    Args:
        hints (iterable): (FunctionID, name) pairs.

    Returns:
        dict: FunctionID to name.
    """
    counts = collections.defaultdict(collections.Counter)
    for function_id, name in hints:
        counts[function_id][name] += 1
    return {function_id: counter.most_common(1)[0][0] for function_id, counter in counts.items()}


def recorded_name(functions, function_id):
    """
    The name the image records for a function.

    Args:
        functions (FunctionTable): The function tables.
        function_id (int): FunctionID.

    Returns:
        str: The name, or None.
    """
    try:
        return functions.function(function_id).name
    except (IndexError, ValueError):
        return None


def choose_names(context, function_ids, hints):
    """
    Pick the final name of every function.

    Args:
        context (ProgramContext): The program's tables.
        function_ids (iterable): FunctionIDs to name.
        hints (iterable): (FunctionID, name) pairs from the lifted code.

    Returns:
        dict: FunctionID to a unique identifier.
    """
    functions = context.functions
    members = member_names(context.objects)
    hinted = hinted_names(hints)
    function_ids = list(function_ids)
    candidates = set(function_ids) | set(members) | set(hinted)
    chosen = {}
    for function_id in candidates:
        name = recorded_name(functions, function_id) or members.get(function_id) or hinted.get(function_id)
        name = identifier(name) if name else None
        if name:
            chosen[function_id] = name
    sources = {}
    for function_id in candidates:
        source = source_of(functions, function_id)
        if source is not None and source != function_id:
            sources[function_id] = source
    for function_id in sorted(sources):
        source = sources[function_id]
        if function_id in chosen and source not in chosen:
            chosen[source] = chosen[function_id]
            chosen[function_id] += PART_SUFFIX
    for function_id, source in sources.items():
        if function_id not in chosen and source in chosen:
            chosen[function_id] = chosen[source] + PART_SUFFIX
    uses = collections.Counter(chosen[function_id] for function_id in function_ids if function_id in chosen)
    final = {}
    for function_id in function_ids:
        name = chosen.get(function_id)
        if name is None:
            final[function_id] = 'f{}'.format(function_id)
        elif uses[name] > 1:
            final[function_id] = '{}_{}'.format(name, function_id)
        else:
            final[function_id] = name
    return final
