"""
Scopes, bindings and references of a parsed program.

The string array inliner only touches calls whose callee resolves to the
decoder, so it needs to know which declaration every name refers to. This
walks the program once, builds a scope for the program, every function,
every block with lexical declarations, every catch clause and every loop
head with `let` or `const`, hoists `var` and function declarations the way
the language does, and records each identifier reference with the binding
it resolves to, or None for globals.

It also records where every node sits (the list or dict holding it and the
key), which node owns each list, each call whose callee is a plain name and
each call of a function expression, so callers can replace calls and remove
declarations without searching the tree again.
"""

from ..nodes import child_fields

FUNCTION_TYPES = frozenset(('FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'))
LEXICAL_KINDS = frozenset(('let', 'const', 'using', 'await using'))


class Scope(object):
    """
    One scope and the names it declares.
    """

    __slots__ = ('parent', 'names', 'node')

    def __init__(self, parent, node):
        """
        Make a scope.

        Args:
            parent (Scope|None): Enclosing scope.
            node (dict): Node that opens it.
        """
        self.parent = parent
        self.names = {}
        self.node = node

    def lookup(self, name):
        """
        Find the binding a name resolves to from this scope.

        Args:
            name (str): The name.

        Returns:
            Binding: The binding, or None for a global.
        """
        scope = self
        while scope is not None:
            binding = scope.names.get(name)
            if binding is not None:
                return binding
            scope = scope.parent
        return None


class Binding(object):
    """
    One declared name.
    """

    __slots__ = ('name', 'kind', 'scope', 'node', 'declarations', 'refs', 'writes')

    def __init__(self, name, kind, scope, node):
        """
        Make a binding.

        Args:
            name (str): The name.
            kind (str): `var`, `let`, `const`, `function`, `class`, `param`, `catch` or `self`.
            scope (Scope): Scope that declares it.
            node (dict): FunctionDeclaration, VariableDeclarator, ClassDeclaration or pattern that declares it.
        """
        self.name = name
        self.kind = kind
        self.scope = scope
        self.node = node
        self.declarations = 1
        self.refs = []
        self.writes = []


class Ref(object):
    """
    One identifier that refers to a name.
    """

    __slots__ = ('node', 'binding', 'write')

    def __init__(self, node, binding, write):
        """
        Make a reference.

        Args:
            node (dict): The Identifier node.
            binding (Binding|None): What it resolves to.
            write (bool): Whether it assigns the name.
        """
        self.node = node
        self.binding = binding
        self.write = write


def pattern_identifiers(node, found):
    """
    Collect the Identifier nodes a binding pattern declares.

    Args:
        node (dict): The pattern.
        found (list): Receives the Identifier nodes.
    """
    stack = [node]
    while stack:
        item = stack.pop()
        if item is None:
            continue
        kind = item['type']
        if kind == 'Identifier':
            found.append(item)
        elif kind == 'ObjectPattern':
            for prop in item['properties']:
                stack.append(prop['argument'] if prop['type'] == 'RestElement' else prop['value'])
        elif kind == 'ArrayPattern':
            stack.extend(item['elements'])
        elif kind == 'AssignmentPattern':
            stack.append(item['left'])
        elif kind == 'RestElement':
            stack.append(item['argument'])


class Analysis(object):
    """
    Scopes, references, node slots and named calls of one program.
    """

    def __init__(self, program):
        """
        Analyse a program.

        Args:
            program (dict): The Program node.
        """
        self.refs = {}
        self.slots = {}
        self.scopes = {}
        self.calls = []
        self.immediate = []
        self.lists = {}
        self.bindings = []
        self.declared = set()
        self.root = Scope(None, program)
        self.scopes[id(program)] = self.root
        self.hoist_function(program['body'], self.root)
        self.visit_list(program['body'], self.root)

    def declare(self, scope, identifier, kind, node):
        """
        Declare a name in a scope.

        Args:
            scope (Scope): The scope.
            identifier (dict): The Identifier node that declares it.
            kind (str): Binding kind.
            node (dict): Declaring node.

        Returns:
            Binding: The binding, an existing one when the name is declared again.
        """
        self.declared.add(id(identifier))
        name = identifier['name']
        binding = scope.names.get(name)
        if binding is not None:
            binding.declarations += 1
            return binding
        binding = Binding(name, kind, scope, node)
        scope.names[name] = binding
        self.bindings.append(binding)
        return binding

    def hoist_function(self, statements, scope):
        """
        Declare what a function body or program declares: vars anywhere, and top-level declarations.

        Args:
            statements (list): Body statements.
            scope (Scope): The function scope.
        """
        self.hoist_block(statements, scope)
        stack = list(statements)
        while stack:
            item = stack.pop()
            if item is None:
                continue
            kind = item['type']
            if kind in FUNCTION_TYPES or kind in ('ClassDeclaration', 'ClassExpression'):
                continue
            if kind == 'VariableDeclaration' and item['kind'] == 'var':
                for declarator in item['declarations']:
                    found = []
                    pattern_identifiers(declarator['id'], found)
                    for identifier in found:
                        self.declare(scope, identifier, 'var', declarator)
            for field in child_fields(item):
                value = item[field]
                if value is None:
                    continue
                if value.__class__ is list:
                    stack.extend(value)
                elif value.__class__ is dict:
                    stack.append(value)

    def hoist_block(self, statements, scope):
        """
        Declare the lexical declarations of a statement list.

        Args:
            statements (list): The statements.
            scope (Scope): The scope they belong to.
        """
        for item in statements:
            kind = item['type']
            if kind == 'ExportNamedDeclaration' and item['declaration'] is not None:
                item = item['declaration']
                kind = item['type']
            if kind == 'VariableDeclaration' and item['kind'] in LEXICAL_KINDS:
                for declarator in item['declarations']:
                    found = []
                    pattern_identifiers(declarator['id'], found)
                    for identifier in found:
                        self.declare(scope, identifier, item['kind'], declarator)
            elif kind in ('FunctionDeclaration', 'ClassDeclaration') and item['id'] is not None:
                self.declare(scope, item['id'], 'function' if kind == 'FunctionDeclaration' else 'class', item)

    def has_lexical(self, statements):
        """
        Whether a statement list declares anything block-scoped.

        Args:
            statements (list): The statements.

        Returns:
            bool: True when it does.
        """
        for item in statements:
            kind = item['type']
            if kind in ('FunctionDeclaration', 'ClassDeclaration'):
                return True
            if kind == 'VariableDeclaration' and item['kind'] in LEXICAL_KINDS:
                return True
        return False

    def reference(self, node, scope, write):
        """
        Record an identifier reference.

        Args:
            node (dict): The Identifier node.
            scope (Scope): Scope it occurs in.
            write (bool): Whether it assigns the name.
        """
        if id(node) in self.declared:
            return
        binding = scope.lookup(node['name'])
        ref = Ref(node, binding, write)
        self.refs[id(node)] = ref
        if binding is not None:
            binding.refs.append(ref)
            if write:
                binding.writes.append(ref)

    def visit_list(self, items, scope):
        """
        Visit every node of a list.

        Args:
            items (list): Nodes, possibly with None holes.
            scope (Scope): Current scope.
        """
        for index, item in enumerate(items):
            if item is not None:
                self.visit(item, scope, items, index)

    def visit_pattern(self, node, scope, write):
        """
        Visit a pattern: declared or assigned names, and default values.

        Args:
            node (dict): The pattern.
            scope (Scope): Current scope.
            write (bool): Whether names in it are assigned rather than declared.
        """
        kind = node['type']
        if kind == 'Identifier':
            self.reference(node, scope, write)
        elif kind == 'ObjectPattern':
            for prop in node['properties']:
                if prop['type'] == 'RestElement':
                    self.visit_pattern(prop['argument'], scope, write)
                else:
                    if prop['computed']:
                        self.visit(prop['key'], scope, prop, 'key')
                    self.visit_pattern(prop['value'], scope, write)
        elif kind == 'ArrayPattern':
            for element in node['elements']:
                if element is not None:
                    self.visit_pattern(element, scope, write)
        elif kind == 'AssignmentPattern':
            self.visit_pattern(node['left'], scope, write)
            self.visit(node['right'], scope, node, 'right')
        elif kind == 'RestElement':
            self.visit_pattern(node['argument'], scope, write)
        else:
            self.visit(node, scope, None, None)

    def visit_function(self, node, scope):
        """
        Visit a function: its own name scope, parameters and body.

        Args:
            node (dict): The function node.
            scope (Scope): Enclosing scope.
        """
        if node['type'] == 'FunctionExpression' and node.get('id') is not None:
            scope = Scope(scope, node)
            self.declare(scope, node['id'], 'self', node)
        inner = Scope(scope, node)
        self.scopes[id(node)] = inner
        for param in node['params']:
            found = []
            pattern_identifiers(param, found)
            for identifier in found:
                self.declare(inner, identifier, 'param', param)
        body = node['body']
        if body['type'] == 'BlockStatement':
            self.hoist_function(body['body'], inner)
        for param in node['params']:
            self.visit_pattern(param, inner, False)
        if body['type'] == 'BlockStatement':
            self.slots[id(body)] = (node, 'body')
            self.visit_list(body['body'], inner)
        else:
            self.visit(body, inner, node, 'body')

    def visit(self, node, scope, container, key):
        """
        Visit a node and everything under it.

        Args:
            node (dict): The node.
            scope (Scope): Current scope.
            container (object): List or node holding it.
            key (object): Index or field it is held under.
        """
        self.slots[id(node)] = (container, key)
        kind = node['type']
        if kind == 'Identifier':
            self.reference(node, scope, False)
            return
        if kind in FUNCTION_TYPES:
            self.visit_function(node, scope)
            return
        if kind == 'BlockStatement' or kind == 'StaticBlock':
            if self.has_lexical(node['body']):
                scope = Scope(scope, node)
                self.scopes[id(node)] = scope
                self.hoist_block(node['body'], scope)
            self.visit_list(node['body'], scope)
            return
        if kind == 'VariableDeclaration':
            self.lists[id(node['declarations'])] = (node, 'declarations')
            for index, declarator in enumerate(node['declarations']):
                self.slots[id(declarator)] = (node['declarations'], index)
                self.visit_pattern(declarator['id'], scope, False)
                if declarator['init'] is not None:
                    self.visit(declarator['init'], scope, declarator, 'init')
            return
        if kind == 'AssignmentExpression':
            left = node['left']
            if left['type'] in ('Identifier', 'ObjectPattern', 'ArrayPattern'):
                self.visit_pattern(left, scope, True)
            else:
                self.visit(left, scope, node, 'left')
            self.visit(node['right'], scope, node, 'right')
            return
        if kind == 'UpdateExpression' and node['argument']['type'] == 'Identifier':
            self.reference(node['argument'], scope, True)
            return
        if kind in ('ForStatement', 'ForInStatement', 'ForOfStatement'):
            head = node['init'] if kind == 'ForStatement' else node['left']
            if head is not None and head['type'] == 'VariableDeclaration' and head['kind'] in LEXICAL_KINDS:
                scope = Scope(scope, node)
                self.scopes[id(node)] = scope
                self.hoist_block([head], scope)
            if kind != 'ForStatement' and head['type'] != 'VariableDeclaration':
                self.visit_pattern(head, scope, True)
                for field in ('right', 'body'):
                    self.visit(node[field], scope, node, field)
                return
        if kind == 'TryStatement':
            self.visit(node['block'], scope, node, 'block')
            if node['handler'] is not None:
                inner = Scope(scope, node['handler'])
                if node['param'] is not None:
                    found = []
                    pattern_identifiers(node['param'], found)
                    for identifier in found:
                        self.declare(inner, identifier, 'catch', node['param'])
                    self.visit_pattern(node['param'], inner, False)
                self.visit(node['handler'], inner, node, 'handler')
            if node['finalizer'] is not None:
                self.visit(node['finalizer'], scope, node, 'finalizer')
            return
        if kind == 'SwitchStatement':
            self.visit(node['discriminant'], scope, node, 'discriminant')
            statements = [item for case in node['cases'] for item in case['consequent']]
            if self.has_lexical(statements):
                scope = Scope(scope, node)
                self.scopes[id(node)] = scope
                self.hoist_block(statements, scope)
            for case in node['cases']:
                if case['test'] is not None:
                    self.visit(case['test'], scope, case, 'test')
                self.visit_list(case['consequent'], scope)
            return
        if kind in ('ClassDeclaration', 'ClassExpression'):
            if node['superClass'] is not None:
                self.visit(node['superClass'], scope, node, 'superClass')
            if kind == 'ClassExpression' and node['id'] is not None:
                scope = Scope(scope, node)
                self.declare(scope, node['id'], 'self', node)
            self.visit_list(node['body'], scope)
            return
        if kind == 'CallExpression':
            callee_type = node['callee']['type']
            if callee_type == 'Identifier':
                self.calls.append(node)
            elif callee_type == 'FunctionExpression':
                self.immediate.append(node)
        for field in child_fields(node):
            value = node[field]
            if value is None:
                continue
            if value.__class__ is list:
                self.lists[id(value)] = (node, field)
                self.visit_list(value, scope)
            elif value.__class__ is dict:
                if field == 'id' and id(value) in self.declared:
                    continue
                self.visit(value, scope, node, field)

    def binding_of(self, identifier):
        """
        The binding an Identifier node resolves to.

        Args:
            identifier (dict): The Identifier node.

        Returns:
            Binding: The binding, or None for globals and unrecorded nodes.
        """
        ref = self.refs.get(id(identifier))
        return None if ref is None else ref.binding
