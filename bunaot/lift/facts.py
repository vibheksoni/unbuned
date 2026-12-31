"""
Facts about a lifted function that whole-program passes need.

A function creates the closures it references as values and calls the
functions it references as callees. Where a closure is stored under a name
from the program, as in `obj.name = f`, `{ name: f }` or `name = f` for a
module variable, the name is a hint for naming the closure. Names of the
function's own locals are the lifter's choice, so they give no hints.
"""

import re

from .cleanup import IR_TYPES
from .ir import Assign, Call, Declare, Function, Member, Name, ObjectLiteral

GENERATED_NAME = re.compile(r'^(?:[atcv][0-9]+|r_[a-z0-9]+|f[0-9]+|u[0-9]+|_[0-9a-f]+|stack|callee|this)$')


def is_meaningful(name):
    """
    Whether a name came from the program rather than from the lifter.

    Args:
        name (object): A property key or variable name.

    Returns:
        bool: True for a source name worth naming a function after.
    """
    return isinstance(name, str) and bool(name) and not GENERATED_NAME.match(name)


def children_of(item):
    """
    IR items directly inside an item.

    Args:
        item (object): A node or statement.

    Returns:
        list: The items.
    """
    found = []
    for value in item.__dict__.values():
        kind = type(value)
        if kind in IR_TYPES:
            found.append(value)
        elif kind is list:
            for element in value:
                element_kind = type(element)
                if element_kind in IR_TYPES:
                    found.append(element)
                elif element_kind is tuple:
                    found.extend(part for part in element if type(part) in IR_TYPES)
    return found


def hint_of_assignment(item, local):
    """
    The closure and name of an assignment that stores a closure under a name.

    Args:
        item (Assign): The assignment.
        local (set): Names declared inside the function, which the lifter chose.

    Returns:
        tuple: (FunctionID, name), or None.
    """
    if type(item.value) is not Function:
        return None
    target = item.target
    if isinstance(target, Member) and is_meaningful(target.key):
        return item.value.function_id, target.key
    if isinstance(target, Name) and target.name not in local and is_meaningful(target.name):
        return item.value.function_id, target.name
    return None


def declared_names(body):
    """
    Names a body declares.

    Args:
        body (Block): A lifted function body.

    Returns:
        set: The declared names.
    """
    names = set()
    stack = [body]
    while stack:
        item = stack.pop()
        if type(item) is Declare:
            names.add(item.name)
        stack.extend(children_of(item))
    return names


def collect_facts(body):
    """
    Functions a body creates and calls, and names it stores closures under.

    Args:
        body (Block): A lifted function body.

    Returns:
        dict: `creates` and `calls` as sorted FunctionID lists, and `hints` as (FunctionID, name) pairs.
    """
    creates = set()
    calls = set()
    hints = []
    local = declared_names(body)
    stack = [body]
    while stack:
        item = stack.pop()
        kind = type(item)
        if kind is Function:
            creates.add(item.function_id)
            continue
        if kind is Call and type(item.callee) is Function:
            calls.add(item.callee.function_id)
            stack.extend(item.arguments)
            continue
        if kind is Assign:
            hint = hint_of_assignment(item, local)
            if hint is not None:
                hints.append(hint)
        elif kind is ObjectLiteral:
            for key, value in item.entries:
                if type(value) is Function and is_meaningful(key):
                    hints.append((value.function_id, key))
        stack.extend(children_of(item))
    return {'creates': sorted(creates), 'calls': sorted(calls - creates), 'hints': hints}
