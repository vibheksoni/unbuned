"""
Child fields of every node type, and helpers to build nodes.

`FIELDS` lists the fields that hold nodes or lists of nodes. Keys of
properties and members are left out because they are only nodes when
computed; `child_fields` adds them back for computed keys.
"""

FIELDS = {
    'Program': ('body',),
    'ExpressionStatement': ('expression',),
    'BlockStatement': ('body',),
    'EmptyStatement': (),
    'DebuggerStatement': (),
    'WithStatement': ('object', 'body'),
    'ReturnStatement': ('argument',),
    'ThrowStatement': ('argument',),
    'LabeledStatement': ('body',),
    'BreakStatement': (),
    'ContinueStatement': (),
    'IfStatement': ('test', 'consequent', 'alternate'),
    'SwitchStatement': ('discriminant', 'cases'),
    'SwitchCase': ('test', 'consequent'),
    'TryStatement': ('block', 'param', 'handler', 'finalizer'),
    'WhileStatement': ('test', 'body'),
    'DoWhileStatement': ('body', 'test'),
    'ForStatement': ('init', 'test', 'update', 'body'),
    'ForInStatement': ('left', 'right', 'body'),
    'ForOfStatement': ('left', 'right', 'body'),
    'FunctionDeclaration': ('id', 'params', 'body'),
    'FunctionExpression': ('id', 'params', 'body'),
    'ArrowFunctionExpression': ('params', 'body'),
    'VariableDeclaration': ('declarations',),
    'VariableDeclarator': ('id', 'init'),
    'ClassDeclaration': ('id', 'superClass', 'body'),
    'ClassExpression': ('id', 'superClass', 'body'),
    'MethodDefinition': ('value',),
    'PropertyDefinition': ('value',),
    'StaticBlock': ('body',),
    'Property': ('value',),
    'ImportDeclaration': ('specifiers', 'source', 'attributes'),
    'ImportSpecifier': ('local',),
    'ImportDefaultSpecifier': ('local',),
    'ImportNamespaceSpecifier': ('local',),
    'ExportNamedDeclaration': ('declaration', 'specifiers', 'source', 'attributes'),
    'ExportSpecifier': (),
    'ExportDefaultDeclaration': ('declaration',),
    'ExportAllDeclaration': ('source', 'attributes'),
    'Identifier': (),
    'Literal': (),
    'TemplateLiteral': ('expressions',),
    'TaggedTemplateExpression': ('tag', 'quasi'),
    'ThisExpression': (),
    'Super': (),
    'PrivateName': (),
    'MetaProperty': (),
    'ArrayExpression': ('elements',),
    'ArrayPattern': ('elements',),
    'ObjectExpression': ('properties',),
    'ObjectPattern': ('properties',),
    'UnaryExpression': ('argument',),
    'UpdateExpression': ('argument',),
    'AwaitExpression': ('argument',),
    'SpreadElement': ('argument',),
    'RestElement': ('argument',),
    'YieldExpression': ('argument',),
    'BinaryExpression': ('left', 'right'),
    'LogicalExpression': ('left', 'right'),
    'AssignmentExpression': ('left', 'right'),
    'AssignmentPattern': ('left', 'right'),
    'ConditionalExpression': ('test', 'consequent', 'alternate'),
    'SequenceExpression': ('expressions',),
    'CallExpression': ('callee', 'arguments'),
    'NewExpression': ('callee', 'arguments'),
    'MemberExpression': ('object',),
    'ChainExpression': ('expression',),
    'ImportExpression': ('source', 'options'),
}
KEYED = frozenset(('Property', 'MethodDefinition', 'PropertyDefinition'))


def child_fields(node):
    """
    Fields of a node that hold nodes, computed keys included.

    Args:
        node (dict): The node.

    Returns:
        tuple: Field names.
    """
    kind = node['type']
    fields = FIELDS[kind]
    if kind == 'MemberExpression':
        return ('object', 'property') if node['computed'] else fields
    if kind in KEYED and node['computed']:
        return ('key',) + fields
    return fields


def identifier(name):
    """
    Make an Identifier node.

    Args:
        name (str): The name.

    Returns:
        dict: The node.
    """
    return {'type': 'Identifier', 'name': name}


def statement(expression):
    """
    Make an ExpressionStatement node.

    Args:
        expression (dict): The expression.

    Returns:
        dict: The node.
    """
    return {'type': 'ExpressionStatement', 'expression': expression}


def block(body):
    """
    Make a BlockStatement node.

    Args:
        body (list): Statement nodes.

    Returns:
        dict: The node.
    """
    return {'type': 'BlockStatement', 'body': body}


def sequence(expressions):
    """
    Make one expression of several, a SequenceExpression when there are more than one.

    Args:
        expressions (list): Expression nodes, at least one.

    Returns:
        dict: The node.
    """
    if len(expressions) == 1:
        return expressions[0]
    return {'type': 'SequenceExpression', 'expressions': expressions}


def move_comments(source, target):
    """
    Move the leading comments of one node to another.

    Args:
        source (dict): Node that has the comments.
        target (dict): Node that receives them, in front of its own.
    """
    comments = source.pop('comments', None)
    if comments:
        target['comments'] = comments + target.get('comments', [])
