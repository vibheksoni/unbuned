"""
Rename a function parameter everywhere it is referenced, and nowhere else.

Minified code reuses short names in every nested function, so a parameter
`e` of a webpack module wrapper shares its name with dozens of unrelated
inner bindings. The rename walks the function and stops at every scope that
declares the name again: a nested function whose parameters, `var`s or own
name bind it, a block or loop head with a `let`, `const`, `class` or
function declaration of it, and a `catch` clause that binds it.

A rename is refused, leaving the code as it was, when the new name already
occurs anywhere in the function, when the function holds `with` or a direct
`eval`, or when a function declaration of the old name sits in a nested
block, where sloppy-mode hoisting makes the binding ambiguous.
"""

from .nodes import child_fields

FUNCTION_TYPES = frozenset(('FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'))
LOOP_HEADS = (('ForStatement', 'init'), ('ForInStatement', 'left'), ('ForOfStatement', 'left'))


def pattern_names(node, names):
    """
    Collect the names a binding pattern declares.

    Args:
        node (dict): The pattern.
        names (set): Receives the names.
    """
    stack = [node]
    while stack:
        item = stack.pop()
        if item is None:
            continue
        kind = item['type']
        if kind == 'Identifier':
            names.add(item['name'])
        elif kind == 'ObjectPattern':
            for prop in item['properties']:
                stack.append(prop['argument'] if prop['type'] == 'RestElement' else prop['value'])
        elif kind == 'ArrayPattern':
            stack.extend(item['elements'])
        elif kind == 'AssignmentPattern':
            stack.append(item['left'])
        elif kind == 'RestElement':
            stack.append(item['argument'])


def lexical_names(statements):
    """
    Names a statement list declares with let, const, class or function.

    Args:
        statements (list): Statement nodes.

    Returns:
        set: The names.
    """
    names = set()
    for item in statements:
        kind = item['type']
        if kind == 'VariableDeclaration' and item['kind'] != 'var':
            for declarator in item['declarations']:
                pattern_names(declarator['id'], names)
        elif kind in ('ClassDeclaration', 'FunctionDeclaration') and item['id'] is not None:
            names.add(item['id']['name'])
    return names


def function_names(node):
    """
    Names a function's own scope binds: parameters, vars and top-level function declarations.

    Args:
        node (dict): The function node.

    Returns:
        set: The names.
    """
    names = set()
    for param in node['params']:
        pattern_names(param, names)
    body = node['body']
    if body['type'] != 'BlockStatement':
        return names
    for item in body['body']:
        if item['type'] in ('FunctionDeclaration', 'ClassDeclaration') and item['id'] is not None:
            names.add(item['id']['name'])
        elif item['type'] == 'VariableDeclaration' and item['kind'] != 'var':
            for declarator in item['declarations']:
                pattern_names(declarator['id'], names)
    stack = [body]
    while stack:
        item = stack.pop()
        kind = item['type']
        if kind in FUNCTION_TYPES or kind in ('ClassDeclaration', 'ClassExpression'):
            continue
        if kind == 'VariableDeclaration' and item['kind'] == 'var':
            for declarator in item['declarations']:
                pattern_names(declarator['id'], names)
        for field in child_fields(item):
            value = item[field]
            if value is None:
                continue
            if value.__class__ is list:
                stack.extend(child for child in value if child is not None)
            else:
                stack.append(value)
    return names


def function_body(node):
    """
    Work items for the statements of a function body, which are not inside a block.

    Args:
        node (dict): The function node.

    Returns:
        list: (node, in_block) pairs.
    """
    body = node['body']
    if body['type'] == 'BlockStatement':
        return [(item, False) for item in body['body']]
    return [(body, False)]


def scan(node, old, new):
    """
    Check a function for what makes a rename unsafe.

    Args:
        node (dict): The function.
        old (str): The name being replaced.
        new (str): The replacement name.

    Returns:
        bool: True when the rename is safe.
    """
    stack = [(param, False) for param in node['params']]
    stack.extend(function_body(node))
    while stack:
        item, in_block = stack.pop()
        kind = item['type']
        if kind == 'Identifier':
            if item['name'] == new:
                return False
            continue
        if kind == 'WithStatement':
            return False
        if kind == 'CallExpression' and item['callee']['type'] == 'Identifier' and item['callee']['name'] == 'eval':
            return False
        if kind in FUNCTION_TYPES:
            if kind == 'FunctionDeclaration' and in_block and item['id'] is not None and item['id']['name'] == old:
                return False
            if item.get('id') is not None and item['id']['name'] == new:
                return False
            stack.extend((param, False) for param in item['params'])
            stack.extend(function_body(item))
            continue
        child_in_block = in_block or kind in ('BlockStatement', 'SwitchCase')
        for field in child_fields(item):
            value = item[field]
            if value is None:
                continue
            if value.__class__ is list:
                stack.extend((child, child_in_block) for child in value if child is not None)
            else:
                stack.append((value, child_in_block))
    return True


def rename_parameter(function, index, new):
    """
    Rename one parameter of a function and every reference to it.

    Args:
        function (dict): The function node.
        index (int): Position of the parameter, which must be a plain name.
        new (str): The new name.

    Returns:
        bool: True when renamed, False when refused as unsafe.
    """
    params = function['params']
    if index >= len(params) or params[index]['type'] != 'Identifier':
        return False
    old = params[index]['name']
    if old == new:
        return True
    if sum(1 for param in params if param['type'] == 'Identifier' and param['name'] == old) > 1:
        return False
    if not scan(function, old, new):
        return False
    params[index]['name'] = new
    stack = list(params[:index]) + list(params[index + 1:]) + [function['body']]
    root_body = function['body']
    while stack:
        item = stack.pop()
        kind = item['type']
        if kind == 'Identifier':
            if item['name'] == old:
                item['name'] = new
            continue
        if kind in FUNCTION_TYPES:
            if kind == 'FunctionDeclaration' and item['id'] is not None and item['id']['name'] == old:
                item['id']['name'] = new
            if old in function_names(item) or (kind == 'FunctionExpression' and item['id'] is not None and
                                               item['id']['name'] == old):
                continue
            stack.extend(item['params'])
            stack.append(item['body'])
            continue
        if kind == 'ClassExpression' and item['id'] is not None and item['id']['name'] == old:
            continue
        if kind == 'BlockStatement' and item is not root_body and old in lexical_names(item['body']):
            continue
        if kind == 'SwitchStatement':
            stack.append(item['discriminant'])
            declared = set()
            for case in item['cases']:
                declared |= lexical_names(case['consequent'])
            if old not in declared:
                stack.extend(item['cases'])
            continue
        if kind == 'TryStatement':
            stack.append(item['block'])
            if item['finalizer'] is not None:
                stack.append(item['finalizer'])
            if item['handler'] is not None:
                names = set()
                if item['param'] is not None:
                    pattern_names(item['param'], names)
                if old not in names:
                    if item['param'] is not None:
                        stack.append(item['param'])
                    stack.append(item['handler'])
            continue
        shadowed = False
        for loop, field in LOOP_HEADS:
            if kind == loop:
                head = item[field]
                if head is not None and head['type'] == 'VariableDeclaration' and head['kind'] != 'var':
                    names = set()
                    for declarator in head['declarations']:
                        pattern_names(declarator['id'], names)
                    shadowed = old in names
                break
        if shadowed:
            continue
        for field in child_fields(item):
            value = item[field]
            if value is None:
                continue
            if value.__class__ is list:
                stack.extend(child for child in value if child is not None)
            else:
                stack.append(value)
    return True
