"""
Undo the rewrites minifiers make, keeping what the code does.

The passes come from what webcrack and JsFumble do, restricted to rewrites
that never change behaviour:

* statements packed into one: `a(), b();` and `return a(), b;` are split,
  `a && b();` becomes `if (a) { b(); }`, `a || b();` becomes
  `if (!a) { b(); }`, a conditional used as a statement becomes if-else,
  and `!function () {}()` loses the `!` it only needed to be an expression;
* every if, loop and label body gets braces, `else { if }` becomes
  `else if`, `for (; x;)` becomes `while (x)`, and declarations of several
  variables are split, one per statement;
* `!0` and `!1` become `true` and `false`, `void 0` becomes `undefined` and
  `1 / 0` becomes `Infinity` when nothing in the code rebinds those names;
* `"a" === x` becomes `x === "a"`, `typeof x > "u"` becomes
  `typeof x === "undefined"`, `!(a === b)` becomes `a !== b` and `!!x` in a
  test becomes `x`;
* `a["b"]` becomes `a.b`, and quoted or computed string keys that are plain
  names lose their quotes.

Rewrites that change what code does, even in corner cases, are left out:
`(0, a.b)()` keeps the comma because it calls without `this`, and nothing
is inlined or removed.
"""

from .literals import is_identifier_name
from .nodes import block, child_fields, identifier, move_comments, sequence, statement

FLIPPED = {'==': '==', '!=': '!=', '===': '===', '!==': '!==', '<': '>', '>': '<', '<=': '>=', '>=': '<='}
NEGATED = {'==': '!=', '!=': '==', '===': '!==', '!==': '==='}
CLAUSE_FIELDS = {
    'ForStatement': 'body', 'ForInStatement': 'body', 'ForOfStatement': 'body', 'WhileStatement': 'body',
    'DoWhileStatement': 'body', 'WithStatement': 'body',
}
FUNCTION_TYPES = frozenset(('FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'))
SIMPLE_TARGET_OBJECTS = frozenset(('Identifier', 'ThisExpression'))
PURE_STATEMENT_VALUES = frozenset(('Literal', 'Identifier', 'ThisExpression'))
LOGICAL_ASSIGNMENT = frozenset(('&&=', '||=', '??='))


def is_pure_value(node):
    """
    Whether an expression is a literal value that a yoda comparison puts first.

    Args:
        node (dict): The expression.

    Returns:
        bool: True for literals, `undefined`, `NaN`, `Infinity` and negated numbers.
    """
    kind = node['type']
    if kind == 'Literal':
        return node['kind'] != 'regex'
    if kind == 'Identifier':
        return node['name'] in ('undefined', 'NaN', 'Infinity')
    if kind == 'UnaryExpression' and node['operator'] == '-':
        return is_pure_value(node['argument'])
    return False


def is_literal(node, kind, value):
    """
    Whether an expression is a given literal.

    Args:
        node (dict): The expression.
        kind (str): Literal kind, such as `number`.
        value (object): The value.

    Returns:
        bool: True when it matches.
    """
    return node['type'] == 'Literal' and node['kind'] == kind and node['value'] == value


def negate(node):
    """
    The logical negation of a test, written as simply as it can be.

    Only for tests, where nothing but truthiness matters: `!x` negates to `x`.

    Args:
        node (dict): The test.

    Returns:
        dict: An expression that is truthy exactly when the test is falsy.
    """
    kind = node['type']
    if kind == 'UnaryExpression' and node['operator'] == '!':
        return node['argument']
    if kind == 'BinaryExpression' and node['operator'] in NEGATED:
        return {'type': 'BinaryExpression', 'operator': NEGATED[node['operator']], 'left': node['left'],
                'right': node['right']}
    if kind == 'Literal' and node['kind'] == 'boolean':
        return {'type': 'Literal', 'kind': 'boolean', 'value': not node['value'],
                'raw': 'false' if node['value'] else 'true'}
    return {'type': 'UnaryExpression', 'operator': '!', 'argument': node}


def strip_double_not(node):
    """
    Drop `!!` from a test, where only truthiness matters.

    Args:
        node (dict): The test.

    Returns:
        dict: The test without leading double negations.
    """
    while node['type'] == 'UnaryExpression' and node['operator'] == '!' and \
            node['argument']['type'] == 'UnaryExpression' and node['argument']['operator'] == '!':
        node = node['argument']['argument']
    return node


def is_pure_statement_value(node):
    """
    Whether evaluating an expression and dropping the value does nothing.

    Args:
        node (dict): The expression.

    Returns:
        bool: True for literals, plain names other than getters, and `this`.
    """
    return node['type'] in PURE_STATEMENT_VALUES and not (
        node['type'] == 'Literal' and node['kind'] == 'regex')


class Deminifier(object):
    """
    Rewrites a parsed program in place into its readable form.
    """

    def __init__(self, bindings):
        """
        Decide which global names can be written back.

        Args:
            bindings (set): Every name a declaration in the program binds.
        """
        self.undefined_free = 'undefined' not in bindings
        self.infinity_free = 'Infinity' not in bindings

    def run(self, program):
        """
        Rewrite a program.

        Args:
            program (dict): The Program node.

        Returns:
            dict: The same node.
        """
        program['body'] = self.statements(program['body'])
        return program

    def statements(self, statements):
        """
        Rewrite a statement list.

        Args:
            statements (list): Statement nodes.

        Returns:
            list: The rewritten statements.
        """
        rewritten = []
        for item in statements:
            rewritten.extend(self.rewrite(self.visit(item)))
        return rewritten

    def visit(self, node):
        """
        Rewrite the children of a node, then the node itself when it is an expression.

        Args:
            node (dict): The node.

        Returns:
            dict: The node or its replacement.
        """
        kind = node['type']
        if kind == 'BlockStatement' or kind == 'StaticBlock' or kind == 'Program':
            node['body'] = self.statements(node['body'])
            return node
        if kind == 'SwitchCase':
            if node['test'] is not None:
                node['test'] = self.visit(node['test'])
            node['consequent'] = self.statements(node['consequent'])
            return node
        if kind == 'ArrowFunctionExpression':
            node['params'] = [self.visit(param) for param in node['params']]
            body = node['body']
            if node['expression'] and body['type'] == 'SequenceExpression':
                node['body'] = self.visit(block([{'type': 'ReturnStatement', 'argument': body}]))
                node['expression'] = False
            else:
                node['body'] = self.visit(body)
            return node
        if kind == 'ClassDeclaration' or kind == 'ClassExpression':
            if node['superClass'] is not None:
                node['superClass'] = self.visit(node['superClass'])
            node['body'] = [self.visit(member) for member in node['body']]
            self.simplify_key(node)
            return node
        for field in child_fields(node):
            value = node[field]
            if value is None:
                continue
            if value.__class__ is list:
                node[field] = [None if item is None else self.visit(item) for item in value]
            else:
                node[field] = self.visit(value)
        return self.simplify(node)

    def simplify(self, node):
        """
        Rewrite one expression whose children are already rewritten.

        Args:
            node (dict): The node.

        Returns:
            dict: The node or its replacement.
        """
        kind = node['type']
        if kind == 'UnaryExpression':
            return self.simplify_unary(node)
        if kind == 'BinaryExpression':
            return self.simplify_binary(node)
        if kind == 'MemberExpression':
            prop = node['property']
            if node['computed'] and prop['type'] == 'Literal' and prop['kind'] == 'string' and \
                    is_identifier_name(prop['value']):
                node['computed'] = False
                node['property'] = identifier(prop['value'])
            return node
        if kind == 'ConditionalExpression':
            node['test'] = strip_double_not(node['test'])
            return node
        if kind in ('Property', 'MethodDefinition', 'PropertyDefinition'):
            self.simplify_key(node)
        return node

    def simplify_key(self, node):
        """
        Write a quoted or computed string key as a plain name where that means the same.

        Args:
            node (dict): A Property, MethodDefinition or PropertyDefinition node.
        """
        key = node.get('key')
        if key is None or key['type'] != 'Literal' or key['kind'] != 'string':
            return
        name = key['value']
        if not is_identifier_name(name):
            return
        if node['computed']:
            if name in ('__proto__', 'constructor', 'prototype'):
                return
            node['computed'] = False
        elif node['type'] == 'MethodDefinition' and name == 'constructor':
            return
        node['key'] = identifier(name)

    def simplify_unary(self, node):
        """
        Rewrite `!0`, `!1`, `void 0` and `!(a === b)`.

        Args:
            node (dict): The UnaryExpression node.

        Returns:
            dict: The node or its replacement.
        """
        operator = node['operator']
        argument = node['argument']
        if operator == '!':
            if argument['type'] == 'Literal' and argument['kind'] == 'number' and argument['value'] in (0, 1):
                value = argument['value'] == 0
                return {'type': 'Literal', 'kind': 'boolean', 'value': value, 'raw': 'true' if value else 'false'}
            if argument['type'] == 'BinaryExpression' and argument['operator'] in NEGATED:
                return negate(argument)
            return node
        if operator == 'void' and self.undefined_free and argument['type'] == 'Literal' and \
                argument['kind'] == 'number':
            return identifier('undefined')
        return node

    def simplify_binary(self, node):
        """
        Rewrite yoda comparisons, `typeof x > "u"` and `1 / 0`.

        Args:
            node (dict): The BinaryExpression node.

        Returns:
            dict: The node or its replacement.
        """
        operator = node['operator']
        left = node['left']
        right = node['right']
        if operator in FLIPPED and is_pure_value(left) and not is_pure_value(right):
            node['operator'] = operator = FLIPPED[operator]
            node['left'], node['right'] = left, right = right, left
        if operator in ('<', '>') and left['type'] == 'UnaryExpression' and left['operator'] == 'typeof' and \
                is_literal(right, 'string', 'u'):
            node['operator'] = '===' if operator == '>' else '!=='
            node['right'] = {'type': 'Literal', 'kind': 'string', 'value': 'undefined', 'raw': '"undefined"'}
            return node
        if operator == '/' and self.infinity_free and is_literal(right, 'number', 0):
            if is_literal(left, 'number', 1):
                return identifier('Infinity')
            if left['type'] == 'UnaryExpression' and left['operator'] == '-' and \
                    is_literal(left['argument'], 'number', 1):
                return {'type': 'UnaryExpression', 'operator': '-', 'argument': identifier('Infinity')}
        return node

    def as_block(self, node):
        """
        Make a clause body a block.

        Args:
            node (dict): The body statement, already visited.

        Returns:
            dict: A BlockStatement, or the EmptyStatement of an empty loop.
        """
        kind = node['type']
        if kind == 'BlockStatement' or kind == 'EmptyStatement':
            return node
        return block(self.rewrite(node))

    def rewrite(self, node):
        """
        Rewrite one visited statement into the statements it reads best as.

        Args:
            node (dict): The statement.

        Returns:
            list: The statements.
        """
        kind = node['type']
        handler = self.REWRITES.get(kind)
        if handler is None:
            field = CLAUSE_FIELDS.get(kind)
            if field is not None:
                node[field] = self.as_block(node[field])
                if kind == 'ForStatement' and node['init'] is None and node['update'] is None and \
                        node['test'] is not None:
                    replacement = {'type': 'WhileStatement', 'test': node['test'], 'body': node['body']}
                    move_comments(node, replacement)
                    return [replacement]
            return [node]
        return handler(self, node)

    def leading(self, expressions, node):
        """
        Statements for expressions evaluated before a statement, followed by it.

        Args:
            expressions (list): The expressions, in order.
            node (dict): The statement that follows.

        Returns:
            list: The statements, with the comments of `node` moved to the first.
        """
        before = self.rewrite(statement(sequence(expressions)))
        if before:
            move_comments(node, before[0])
        return before + self.rewrite(node)

    def rewrite_expression_statement(self, node):
        """
        Split or restate an expression statement.

        Args:
            node (dict): The ExpressionStatement node.

        Returns:
            list: The statements.
        """
        if 'directive' in node:
            return [node]
        expression = node['expression']
        kind = expression['type']
        result = None
        if expression.get('comments'):
            return [node]
        if kind == 'SequenceExpression':
            result = []
            for item in expression['expressions']:
                result.extend(self.rewrite(statement(item)))
        elif kind == 'LogicalExpression' and expression['operator'] in ('&&', '||'):
            test = expression['left']
            if expression['operator'] == '||':
                test = negate(test)
            result = [{'type': 'IfStatement', 'test': strip_double_not(test),
                       'consequent': block(self.rewrite(statement(expression['right']))), 'alternate': None}]
        elif kind == 'ConditionalExpression':
            result = [self.conditional_statement(expression)]
        elif kind == 'UnaryExpression' and expression['operator'] in ('!', 'void') and \
                not is_pure_statement_value(expression['argument']):
            result = self.rewrite(statement(expression['argument']))
        elif kind == 'AssignmentExpression' and expression['right']['type'] == 'SequenceExpression' and \
                expression['operator'] not in LOGICAL_ASSIGNMENT and self.simple_target(expression['left']):
            items = expression['right']['expressions']
            expression['right'] = items[-1]
            result = self.leading(items[:-1], statement(expression))
        if result is None:
            return [node]
        if result:
            move_comments(node, result[0])
        return result

    def simple_target(self, node):
        """
        Whether evaluating an assignment target cannot be affected by code run before it.

        Args:
            node (dict): The target.

        Returns:
            bool: True for names and `name.prop` or `name["literal"]`.
        """
        kind = node['type']
        if kind == 'Identifier':
            return True
        if kind == 'MemberExpression' and node['object']['type'] in SIMPLE_TARGET_OBJECTS:
            return not node['computed'] or node['property']['type'] == 'Literal'
        return False

    def conditional_statement(self, expression):
        """
        The if statement for a conditional expression used as a statement.

        Args:
            expression (dict): The ConditionalExpression node.

        Returns:
            dict: An IfStatement node.
        """
        test = strip_double_not(expression['test'])
        consequent = expression['consequent']
        alternate = expression['alternate']
        if is_pure_statement_value(alternate):
            return {'type': 'IfStatement', 'test': test, 'consequent': block(self.rewrite(statement(consequent))),
                    'alternate': None}
        if is_pure_statement_value(consequent):
            return {'type': 'IfStatement', 'test': negate(test),
                    'consequent': block(self.rewrite(statement(alternate))), 'alternate': None}
        otherwise = self.rewrite(statement(alternate))
        if len(otherwise) == 1 and otherwise[0]['type'] == 'IfStatement':
            alternate_node = otherwise[0]
        else:
            alternate_node = block(otherwise)
        return {'type': 'IfStatement', 'test': test, 'consequent': block(self.rewrite(statement(consequent))),
                'alternate': alternate_node}

    def rewrite_return(self, node):
        """
        Split the sequence a return or throw evaluates, and `return void f()`.

        Args:
            node (dict): The ReturnStatement or ThrowStatement node.

        Returns:
            list: The statements.
        """
        argument = node['argument']
        if argument is None or argument.get('comments'):
            return [node]
        if argument['type'] == 'SequenceExpression':
            items = argument['expressions']
            node['argument'] = items[-1]
            return self.leading(items[:-1], node)
        if node['type'] == 'ReturnStatement' and argument['type'] == 'UnaryExpression' and \
                argument['operator'] == 'void' and not is_pure_statement_value(argument['argument']):
            node['argument'] = None
            return self.leading([argument['argument']], node)
        return [node]

    def rewrite_declaration(self, node):
        """
        Split a declaration of several variables, and the sequence a single one is set from.

        Args:
            node (dict): The VariableDeclaration node.

        Returns:
            list: The statements.
        """
        declarations = node['declarations']
        if len(declarations) > 1:
            result = []
            for declarator in declarations:
                result.extend(self.rewrite({'type': 'VariableDeclaration', 'kind': node['kind'],
                                            'declarations': [declarator]}))
            move_comments(node, result[0])
            return result
        init = declarations[0]['init']
        if init is not None and init['type'] == 'SequenceExpression' and not init.get('comments'):
            items = init['expressions']
            declarations[0]['init'] = items[-1]
            return self.leading(items[:-1], node)
        return [node]

    def rewrite_if(self, node):
        """
        Brace the branches of an if statement and hoist a sequence from its test.

        Args:
            node (dict): The IfStatement node.

        Returns:
            list: The statements.
        """
        test = strip_double_not(node['test'])
        if test['type'] == 'SequenceExpression' and not test.get('comments'):
            items = test['expressions']
            node['test'] = items[-1]
            return self.leading(items[:-1], node)
        node['test'] = test
        node['consequent'] = self.as_block(node['consequent'])
        alternate = node['alternate']
        if alternate is not None:
            if alternate['type'] == 'IfStatement':
                rewritten = self.rewrite(alternate)
                alternate = rewritten[0] if len(rewritten) == 1 else block(rewritten)
            else:
                alternate = self.as_block(alternate)
            if alternate['type'] == 'BlockStatement' and len(alternate['body']) == 1 and \
                    alternate['body'][0]['type'] == 'IfStatement' and not alternate.get('inner'):
                alternate = alternate['body'][0]
            node['alternate'] = alternate
        return [node]

    def rewrite_labeled(self, node):
        """
        Rewrite the body of a labelled statement.

        Args:
            node (dict): The LabeledStatement node.

        Returns:
            list: The statement.
        """
        body = self.rewrite(node['body'])
        node['body'] = body[0] if len(body) == 1 else block(body)
        return [node]

    def rewrite_export(self, node):
        """
        Split an exported declaration of several variables.

        Args:
            node (dict): The ExportNamedDeclaration node.

        Returns:
            list: The statements.
        """
        declaration = node['declaration']
        if declaration is None or declaration['type'] != 'VariableDeclaration' or len(declaration['declarations']) < 2:
            return [node]
        result = []
        for declarator in declaration['declarations']:
            result.append({'type': 'ExportNamedDeclaration', 'declaration': {
                'type': 'VariableDeclaration', 'kind': declaration['kind'], 'declarations': [declarator]},
                'specifiers': [], 'source': None, 'attributes': None})
        move_comments(node, result[0])
        return result

    REWRITES = {
        'ExpressionStatement': rewrite_expression_statement,
        'ReturnStatement': rewrite_return,
        'ThrowStatement': rewrite_return,
        'VariableDeclaration': rewrite_declaration,
        'IfStatement': rewrite_if,
        'LabeledStatement': rewrite_labeled,
        'ExportNamedDeclaration': rewrite_export,
    }


def deminify(program, bindings):
    """
    Rewrite a parsed program into its readable form.

    Args:
        program (dict): The Program node, changed in place.
        bindings (set): Every name a declaration in the program binds.

    Returns:
        dict: The program.
    """
    return Deminifier(bindings).run(program)

