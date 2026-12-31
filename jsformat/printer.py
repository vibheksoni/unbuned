"""
Print an ESTree AST as a layout document in the style Prettier uses.

Parentheses come from precedence: every expression has a level, and a child
printed where a higher level is required is wrapped. The few cases precedence
cannot express are handled where they arise: an object or function at the
start of a statement, `??` mixed with `&&` or `||`, a call inside the callee
of `new`, a number before `.`, and optional chains used as an object.

Layout follows Prettier's choices: groups that collapse onto one line when
they fit, call arguments hugged when the last one is a function or literal,
member chains broken one call per line, operators left at the end of the
broken line, and trailing commas in broken lists.
"""

import os

from .doc import HARDLINE, LINE, SOFTLINE, Fill, IfBreak, group, indent, join
from .literals import number_literal, number_text, string_literal
from .parser_expressions import BINARY_PRECEDENCE

PREC_SEQUENCE = 1
PREC_ASSIGN = 2
PREC_CONDITIONAL = 3
PREC_UNARY = 16
PREC_POSTFIX = 17
PREC_LHS = 18
PREC_PRIMARY = 19
OPERATOR_PRECEDENCE = {operator: level + 3 for operator, level in BINARY_PRECEDENCE.items()}
FIXED_PRECEDENCE = {
    'SequenceExpression': PREC_SEQUENCE,
    'AssignmentExpression': PREC_ASSIGN,
    'ArrowFunctionExpression': PREC_ASSIGN,
    'YieldExpression': PREC_ASSIGN,
    'ConditionalExpression': PREC_CONDITIONAL,
    'UnaryExpression': PREC_UNARY,
    'AwaitExpression': PREC_UNARY,
    'NewExpression': PREC_LHS,
    'CallExpression': PREC_LHS,
    'MemberExpression': PREC_LHS,
    'ChainExpression': PREC_LHS,
    'TaggedTemplateExpression': PREC_LHS,
    'ImportExpression': PREC_LHS,
}
WORD_OPERATORS = frozenset(('typeof', 'void', 'delete'))
HUGGABLE = frozenset(('ObjectExpression', 'ArrayExpression', 'FunctionExpression', 'ArrowFunctionExpression'))
FUNCTIONS = frozenset(('FunctionExpression', 'ArrowFunctionExpression'))
SIMPLE_ARGUMENTS = frozenset(('Identifier', 'Literal', 'ThisExpression', 'TemplateLiteral', 'Super'))
FUNCTION_LIKE = frozenset(('FunctionDeclaration', 'ClassDeclaration'))
BREAK_AFTER_OPERATOR = frozenset(('BinaryExpression', 'LogicalExpression', 'SequenceExpression'))
STATEMENT_START_WRAP = frozenset(('ObjectExpression', 'ObjectPattern', 'FunctionExpression', 'ClassExpression'))
EXPORT_START_WRAP = frozenset(('FunctionExpression', 'ClassExpression', 'SequenceExpression'))
CLARIFIED = frozenset((('*', '%'), ('/', '%'), ('%', '*'), ('%', '/'), ('<<', '>>'), ('>>', '<<'),
                       ('&', '|'), ('|', '&'), ('^', '|'), ('|', '^'), ('&', '^'), ('^', '&')))
CHAIN_MINIMUM = 3
FILL_MINIMUM = 5
FILL_STRING_LIMIT = 24
SHORT_HEAD = 3


def precedence(node):
    """
    Precedence level of an expression.

    Args:
        node (dict): The expression.

    Returns:
        int: Its level; higher binds tighter.
    """
    kind = node['type']
    level = FIXED_PRECEDENCE.get(kind)
    if level is not None:
        return level
    if kind == 'BinaryExpression' or kind == 'LogicalExpression':
        return OPERATOR_PRECEDENCE[node['operator']]
    if kind == 'UpdateExpression':
        return PREC_UNARY if node['prefix'] else PREC_POSTFIX
    return PREC_PRIMARY


def leftmost(node):
    """
    The expression printed first in a node, through operands that are not wrapped.

    Args:
        node (dict): The expression.

    Returns:
        dict: The leftmost sub-expression.
    """
    while True:
        kind = node['type']
        if kind == 'SequenceExpression':
            node = node['expressions'][0]
        elif kind in ('AssignmentExpression', 'BinaryExpression', 'LogicalExpression'):
            node = node['left']
        elif kind == 'ConditionalExpression':
            node = node['test']
        elif kind == 'CallExpression':
            if node['callee']['type'] in FUNCTIONS:
                return node
            node = node['callee']
        elif kind == 'MemberExpression':
            if node['object']['type'] == 'Literal' and node['object']['kind'] == 'number':
                return node
            node = node['object']
        elif kind == 'TaggedTemplateExpression':
            node = node['tag']
        elif kind == 'UpdateExpression' and not node['prefix']:
            node = node['argument']
        elif kind == 'ChainExpression':
            node = node['expression']
        else:
            return node


def contains_call(node):
    """
    Whether the callee of `new` holds a call outside parentheses.

    Args:
        node (dict): The callee.

    Returns:
        bool: True when it does.
    """
    while True:
        kind = node['type']
        if kind == 'CallExpression':
            return True
        if kind == 'MemberExpression':
            node = node['object']
        elif kind == 'TaggedTemplateExpression':
            node = node['tag']
        else:
            return False


def contains_in(node):
    """
    Whether an expression holds an `in` operator outside brackets and functions.

    Args:
        node (dict): The expression.

    Returns:
        bool: True when it does.
    """
    stack = [node]
    while stack:
        item = stack.pop()
        if item is None:
            continue
        kind = item['type']
        if kind == 'BinaryExpression':
            if item['operator'] == 'in':
                return True
            stack.append(item['left'])
            stack.append(item['right'])
        elif kind == 'LogicalExpression' or kind == 'AssignmentExpression':
            stack.append(item['left'])
            stack.append(item['right'])
        elif kind == 'ConditionalExpression':
            stack.extend((item['test'], item['consequent'], item['alternate']))
        elif kind == 'SequenceExpression':
            stack.extend(item['expressions'])
        elif kind in ('UnaryExpression', 'AwaitExpression', 'UpdateExpression', 'SpreadElement'):
            stack.append(item['argument'])
        elif kind == 'VariableDeclaration':
            stack.extend(declarator['init'] for declarator in item['declarations'])
        elif kind == 'ArrowFunctionExpression' and item['expression']:
            stack.append(item['body'])
    return False


def is_simple_argument(node, depth=0):
    """
    Whether a call argument is simple enough to keep a member chain on one line.

    Args:
        node (dict): The argument.
        depth (int): Nesting already looked through.

    Returns:
        bool: True for names, literals, short members and calls of those.
    """
    kind = node['type']
    if kind in SIMPLE_ARGUMENTS:
        return True
    if kind == 'ObjectExpression':
        return not node['properties']
    if kind == 'ArrayExpression':
        return not node['elements']
    if kind == 'UnaryExpression':
        return is_simple_argument(node['argument'], depth)
    if kind == 'MemberExpression' and depth < 3:
        return is_simple_argument(node['object'], depth + 1) and (
            not node['computed'] or is_simple_argument(node['property'], depth + 1))
    if kind == 'CallExpression' and depth < 2:
        return is_simple_argument(node['callee'], depth + 1) and all(
            is_simple_argument(argument, depth + 1) for argument in node['arguments'])
    return False


def comment_lines(text):
    """
    Lines of a comment, with JSDoc continuation lines re-aligned.

    Args:
        text (str): The comment as written.

    Returns:
        list: Its lines.
    """
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if len(lines) == 1:
        return lines
    if all(line.lstrip().startswith('*') for line in lines[1:]):
        return [lines[0].rstrip()] + [' ' + line.strip() for line in lines[1:]]
    rest = [line.rstrip() for line in lines[1:]]
    margins = [line[:len(line) - len(line.lstrip())] for line in rest if line.strip()]
    margin = len(os.path.commonprefix(margins)) if margins else 0
    return [lines[0].rstrip()] + [line[margin:] for line in rest]


def inline_comment(text):
    """
    A comment as it can sit inside an expression.

    Args:
        text (str): The comment as written.

    Returns:
        str: Block comment text, or None when it cannot be written inline.
    """
    if text.startswith('/*'):
        return text if '\n' not in text else None
    body = text[2:]
    if '*/' in body:
        return None
    return '/*' + body + ' */'


class Printer(object):
    """
    Turns AST nodes into layout documents.
    """

    def __init__(self):
        """
        Build the dispatch tables.
        """
        self.statements_by_type = {
            'ExpressionStatement': self.expression_statement,
            'VariableDeclaration': self.variable_statement,
            'FunctionDeclaration': self.function,
            'ClassDeclaration': self.class_node,
            'BlockStatement': self.block,
            'EmptyStatement': lambda node: ';',
            'DebuggerStatement': lambda node: 'debugger;',
            'IfStatement': self.if_statement,
            'ForStatement': self.for_statement,
            'ForInStatement': self.for_in_statement,
            'ForOfStatement': self.for_in_statement,
            'WhileStatement': self.while_statement,
            'DoWhileStatement': self.do_while_statement,
            'ReturnStatement': self.return_statement,
            'ThrowStatement': self.return_statement,
            'BreakStatement': self.jump_statement,
            'ContinueStatement': self.jump_statement,
            'LabeledStatement': self.labeled_statement,
            'TryStatement': self.try_statement,
            'SwitchStatement': self.switch_statement,
            'WithStatement': self.with_statement,
            'ImportDeclaration': self.import_declaration,
            'ExportNamedDeclaration': self.export_named,
            'ExportDefaultDeclaration': self.export_default,
            'ExportAllDeclaration': self.export_all,
        }
        self.expressions_by_type = {
            'Identifier': lambda node: node['name'],
            'Literal': self.literal,
            'ThisExpression': lambda node: 'this',
            'Super': lambda node: 'super',
            'PrivateName': lambda node: '#' + node['name'],
            'TemplateLiteral': self.template,
            'TaggedTemplateExpression': self.tagged_template,
            'ArrayExpression': self.array,
            'ArrayPattern': self.array,
            'ObjectExpression': self.object_node,
            'ObjectPattern': self.object_node,
            'FunctionExpression': self.function,
            'ClassExpression': self.class_node,
            'ArrowFunctionExpression': self.arrow,
            'UnaryExpression': self.unary,
            'UpdateExpression': self.update,
            'AwaitExpression': self.await_expression,
            'YieldExpression': self.yield_expression,
            'BinaryExpression': self.binary,
            'LogicalExpression': self.binary,
            'AssignmentExpression': self.assignment,
            'AssignmentPattern': self.assignment_pattern,
            'ConditionalExpression': self.conditional,
            'SequenceExpression': self.sequence,
            'CallExpression': self.call_or_member,
            'MemberExpression': self.call_or_member,
            'ChainExpression': lambda node: self.expr(node['expression'], PREC_LHS),
            'NewExpression': self.new_expression,
            'SpreadElement': self.spread,
            'RestElement': self.spread,
            'MetaProperty': lambda node: node['meta'] + '.' + node['property'],
            'ImportExpression': self.import_expression,
        }

    def program(self, node):
        """
        Print a whole program.

        Args:
            node (dict): The Program node.

        Returns:
            object: The document.
        """
        parts = [self.statement_list(node['body'])]
        trailing = node.get('trailing')
        if trailing:
            if node['body']:
                parts.append(HARDLINE)
            parts.append(self.comments(trailing))
        return parts

    def comments(self, texts):
        """
        Print comments that stand on their own lines.

        Args:
            texts (list): Comment texts.

        Returns:
            object: The document, without a line break after the last comment.
        """
        lines = []
        for text in texts:
            lines.extend(comment_lines(text))
        return join(HARDLINE, lines)

    def statement_list(self, statements):
        """
        Print statements one per line, with blank lines around functions and classes.

        Args:
            statements (list): Statement nodes.

        Returns:
            object: The document.
        """
        parts = []
        previous = None
        for statement in statements:
            if previous is not None:
                parts.append(HARDLINE)
                if self.blank_between(previous, statement):
                    parts.append(HARDLINE)
            parts.append(self.statement(statement))
            previous = statement
        return parts

    def blank_between(self, previous, statement):
        """
        Whether a blank line separates two statements.

        Args:
            previous (dict): The earlier statement.
            statement (dict): The later statement.

        Returns:
            bool: True around functions and classes and after directives and imports.
        """
        if self.function_like(previous) or self.function_like(statement):
            return True
        if 'directive' in previous and 'directive' not in statement:
            return True
        return previous['type'] == 'ImportDeclaration' and statement['type'] != 'ImportDeclaration'

    def function_like(self, statement):
        """
        Whether a statement declares a function or class.

        Args:
            statement (dict): The statement.

        Returns:
            bool: True for declarations and for variables bound to block functions or classes.
        """
        kind = statement['type']
        if kind in ('ExportNamedDeclaration', 'ExportDefaultDeclaration'):
            declaration = statement.get('declaration')
            if declaration is None:
                return False
            statement = declaration
            kind = statement['type']
        if kind in FUNCTION_LIKE:
            return True
        if kind == 'VariableDeclaration' and len(statement['declarations']) == 1:
            init = statement['declarations'][0]['init']
            if init is None:
                return False
            if init['type'] in ('FunctionExpression', 'ClassExpression'):
                return True
            return init['type'] == 'ArrowFunctionExpression' and not init['expression']
        return False

    def statement(self, node):
        """
        Print one statement with its comments.

        Args:
            node (dict): The statement.

        Returns:
            object: The document.
        """
        printed = self.statements_by_type[node['type']](node)
        comments = node.get('comments')
        if comments:
            return [self.comments(comments), HARDLINE, printed]
        return printed

    def expr(self, node, minimum=PREC_SEQUENCE):
        """
        Print an expression, wrapped in parentheses when its level is below the minimum.

        Args:
            node (dict): The expression.
            minimum (int): Lowest level allowed without parentheses.

        Returns:
            object: The document.
        """
        printed = self.expressions_by_type[node['type']](node)
        if precedence(node) < minimum:
            printed = ['(', printed, ')']
        comments = node.get('comments')
        if comments:
            texts = [inline_comment(text) for text in comments]
            prefix = [[text, ' '] for text in texts if text]
            if prefix:
                return [prefix, printed]
        return printed

    def wrapped(self, node, minimum):
        """
        Print an expression that must be in parentheses.

        Args:
            node (dict): The expression.
            minimum (int): Level passed down when no parentheses would be needed.

        Returns:
            object: The document.
        """
        if precedence(node) < minimum:
            return self.expr(node, minimum)
        return ['(', self.expr(node, PREC_SEQUENCE), ')']

    def block(self, node):
        """
        Print a block statement.

        Args:
            node (dict): The BlockStatement node.

        Returns:
            object: The document.
        """
        return self.braced(node['body'], node.get('inner'))

    def braced(self, statements, inner=None):
        """
        Print statements inside braces.

        Args:
            statements (list): Statement nodes.
            inner (list|None): Comments before the closing brace.

        Returns:
            object: The document.
        """
        if not statements and not inner:
            return '{}'
        body = [self.statement_list(statements)]
        if inner:
            if statements:
                body.append(HARDLINE)
            body.append(self.comments(inner))
        return ['{', indent([HARDLINE, body]), HARDLINE, '}']

    def clause(self, node):
        """
        Print the body of an if, loop or label.

        Args:
            node (dict): The statement.

        Returns:
            object: The document, starting with the space or line break it needs.
        """
        kind = node['type']
        if kind == 'BlockStatement':
            return [' ', self.statement(node)]
        if kind == 'EmptyStatement':
            return ';'
        return indent([HARDLINE, self.statement(node)])

    def expression_statement(self, node):
        """
        Print an expression statement.

        Args:
            node (dict): The ExpressionStatement node.

        Returns:
            object: The document.
        """
        if 'directive' in node:
            return [node['directive'], ';']
        expression = node['expression']
        first = leftmost(expression)
        if first['type'] in STATEMENT_START_WRAP or (
                first['type'] == 'Identifier' and first['name'] == 'let' and first is not expression):
            return ['(', self.expr(expression), ');']
        return [self.expr(expression), ';']

    def declaration(self, node, in_head=False):
        """
        Print a variable declaration without its semicolon.

        Args:
            node (dict): The VariableDeclaration node.
            in_head (bool): Whether it sits in a for head, where `in` must be wrapped.

        Returns:
            object: The document.
        """
        printed = []
        for declarator in node['declarations']:
            target = self.pattern(declarator['id'])
            init = declarator['init']
            if init is None:
                printed.append(target)
            elif in_head and contains_in(init):
                printed.append([target, ' = (', self.expr(init, PREC_ASSIGN), ')'])
            else:
                printed.append(self.assign_like(target, ' =', init))
        if len(printed) == 1:
            return [node['kind'], ' ', printed[0]]
        return group([node['kind'], ' ', indent(join([',', LINE], printed))])

    def variable_statement(self, node):
        """
        Print a variable declaration statement.

        Args:
            node (dict): The VariableDeclaration node.

        Returns:
            object: The document.
        """
        return [self.declaration(node), ';']

    def assign_like(self, left, operator, right):
        """
        Print `left op right`, breaking after the operator for long operator chains.

        Args:
            left (object): Printed left side.
            operator (str): The operator, with its leading space if any.
            right (dict): The right side expression.

        Returns:
            object: The document.
        """
        printed = self.expr(right, PREC_ASSIGN)
        kind = right['type']
        if kind in BREAK_AFTER_OPERATOR or (kind == 'ConditionalExpression' and
                                             right['test']['type'] in BREAK_AFTER_OPERATOR):
            return group([left, operator, group(indent([LINE, printed]))])
        return [left, operator, ' ', printed]

    def pattern(self, node):
        """
        Print a binding target.

        Args:
            node (dict): The pattern.

        Returns:
            object: The document.
        """
        return self.expr(node, PREC_LHS)

    def if_statement(self, node):
        """
        Print an if statement and its else chain.

        Args:
            node (dict): The IfStatement node.

        Returns:
            object: The document.
        """
        consequent = node['consequent']
        parts = ['if (', group(self.expr(node['test'])), ')', self.clause(consequent)]
        alternate = node['alternate']
        if alternate is not None:
            parts.append(' else' if consequent['type'] == 'BlockStatement' else [HARDLINE, 'else'])
            if alternate['type'] == 'IfStatement' and not alternate.get('comments'):
                parts.append([' ', self.if_statement(alternate)])
            else:
                parts.append(self.clause(alternate))
        return parts

    def for_statement(self, node):
        """
        Print a classic for loop.

        Args:
            node (dict): The ForStatement node.

        Returns:
            object: The document.
        """
        init = node['init']
        if init is None:
            head_init = ''
        elif init['type'] == 'VariableDeclaration':
            head_init = self.declaration(init, True)
        elif contains_in(init):
            head_init = ['(', self.expr(init), ')']
        else:
            head_init = self.expr(init)
        test = '' if node['test'] is None else self.expr(node['test'])
        update = '' if node['update'] is None else self.expr(node['update'])
        if init is None and node['test'] is None and node['update'] is None:
            head = 'for (;;)'
        else:
            head = group(['for (', indent([SOFTLINE, head_init, ';', LINE, test, ';', LINE, update]), SOFTLINE, ')'])
        return [head, self.clause(node['body'])]

    def for_in_statement(self, node):
        """
        Print a for-in, for-of or for-await-of loop.

        Args:
            node (dict): The ForInStatement or ForOfStatement node.

        Returns:
            object: The document.
        """
        left = node['left']
        if left['type'] == 'VariableDeclaration':
            printed_left = self.declaration(left)
        else:
            printed_left = self.pattern(left)
        if node['type'] == 'ForOfStatement':
            keyword = 'for await (' if node['await'] else 'for ('
            right = self.expr(node['right'], PREC_ASSIGN)
            return [keyword, printed_left, ' of ', right, ')', self.clause(node['body'])]
        return ['for (', printed_left, ' in ', self.expr(node['right']), ')', self.clause(node['body'])]

    def while_statement(self, node):
        """
        Print a while loop.

        Args:
            node (dict): The WhileStatement node.

        Returns:
            object: The document.
        """
        return ['while (', group(self.expr(node['test'])), ')', self.clause(node['body'])]

    def do_while_statement(self, node):
        """
        Print a do-while loop.

        Args:
            node (dict): The DoWhileStatement node.

        Returns:
            object: The document.
        """
        body = node['body']
        if body['type'] == 'BlockStatement':
            return ['do ', self.statement(body), ' while (', group(self.expr(node['test'])), ');']
        return ['do', self.clause(body), HARDLINE, 'while (', group(self.expr(node['test'])), ');']

    def return_statement(self, node):
        """
        Print a return or throw statement.

        Args:
            node (dict): The ReturnStatement or ThrowStatement node.

        Returns:
            object: The document.
        """
        keyword = 'return' if node['type'] == 'ReturnStatement' else 'throw'
        argument = node['argument']
        if argument is None:
            return keyword + ';'
        printed = self.expr(argument)
        if argument['type'] in BREAK_AFTER_OPERATOR:
            printed = group([IfBreak('('), indent([SOFTLINE, printed]), SOFTLINE, IfBreak(')')])
        return [keyword, ' ', printed, ';']

    def jump_statement(self, node):
        """
        Print a break or continue statement.

        Args:
            node (dict): The BreakStatement or ContinueStatement node.

        Returns:
            object: The document.
        """
        keyword = 'break' if node['type'] == 'BreakStatement' else 'continue'
        if node['label']:
            return [keyword, ' ', node['label'], ';']
        return keyword + ';'

    def labeled_statement(self, node):
        """
        Print a labelled statement.

        Args:
            node (dict): The LabeledStatement node.

        Returns:
            object: The document.
        """
        body = node['body']
        if body['type'] == 'EmptyStatement':
            return [node['label'], ':;']
        return [node['label'], ': ', self.statement(body)]

    def try_statement(self, node):
        """
        Print a try statement.

        Args:
            node (dict): The TryStatement node.

        Returns:
            object: The document.
        """
        parts = ['try ', self.block(node['block'])]
        if node['handler'] is not None:
            if node['param'] is not None:
                parts.append([' catch (', self.pattern(node['param']), ') ', self.block(node['handler'])])
            else:
                parts.append([' catch ', self.block(node['handler'])])
        if node['finalizer'] is not None:
            parts.append([' finally ', self.block(node['finalizer'])])
        return parts

    def switch_statement(self, node):
        """
        Print a switch statement.

        Args:
            node (dict): The SwitchStatement node.

        Returns:
            object: The document.
        """
        cases = []
        for case in node['cases']:
            head = 'default:' if case['test'] is None else ['case ', self.expr(case['test']), ':']
            consequent = case['consequent']
            if len(consequent) == 1 and consequent[0]['type'] == 'BlockStatement' and not consequent[0].get('comments'):
                printed = [head, ' ', self.block(consequent[0])]
            elif consequent:
                printed = [head, indent([HARDLINE, self.statement_list(consequent)])]
            else:
                printed = head
            if case.get('comments'):
                printed = [self.comments(case['comments']), HARDLINE, printed]
            cases.append(printed)
        head = ['switch (', group(self.expr(node['discriminant'])), ') ']
        if not cases:
            return [head, '{}']
        return [head, '{', indent([HARDLINE, join(HARDLINE, cases)]), HARDLINE, '}']

    def with_statement(self, node):
        """
        Print a with statement.

        Args:
            node (dict): The WithStatement node.

        Returns:
            object: The document.
        """
        return ['with (', self.expr(node['object']), ')', self.clause(node['body'])]

    def module_name(self, node):
        """
        Print an imported or exported name.

        Args:
            node (dict): An Identifier or string Literal node.

        Returns:
            object: The document.
        """
        if node['type'] == 'Literal':
            return string_literal(node['value'])
        return node['name']

    def attributes(self, node):
        """
        Print import attributes after a module source.

        Args:
            node (dict|None): The attributes object.

        Returns:
            object: The document, empty when there are none.
        """
        if node is None:
            return ''
        return [' ', node.get('keyword', 'with'), ' ', self.object_node(node)]

    def import_declaration(self, node):
        """
        Print an import declaration.

        Args:
            node (dict): The ImportDeclaration node.

        Returns:
            object: The document.
        """
        source = self.literal(node['source'])
        specifiers = node['specifiers']
        if not specifiers:
            return ['import ', source, self.attributes(node['attributes']), ';']
        parts = []
        named = []
        for specifier in specifiers:
            kind = specifier['type']
            if kind == 'ImportDefaultSpecifier':
                parts.append(specifier['local']['name'])
            elif kind == 'ImportNamespaceSpecifier':
                parts.append('* as ' + specifier['local']['name'])
            else:
                imported = specifier['imported']
                local = specifier['local']['name']
                if imported['type'] == 'Identifier' and imported['name'] == local:
                    named.append(local)
                else:
                    named.append([self.module_name(imported), ' as ', local])
        if named:
            parts.append(group(['{', indent([LINE, join([',', LINE], named)]), IfBreak(','), LINE, '}']))
        return ['import ', join(', ', parts), ' from ', source, self.attributes(node['attributes']), ';']

    def export_named(self, node):
        """
        Print a named export.

        Args:
            node (dict): The ExportNamedDeclaration node.

        Returns:
            object: The document.
        """
        if node['declaration'] is not None:
            return ['export ', self.statement(node['declaration'])]
        names = []
        for specifier in node['specifiers']:
            local = self.module_name(specifier['local'])
            exported = self.module_name(specifier['exported'])
            names.append(local if local == exported else [local, ' as ', exported])
        if names:
            listing = group(['{', indent([LINE, join([',', LINE], names)]), IfBreak(','), LINE, '}'])
        else:
            listing = '{}'
        if node['source'] is None:
            return ['export ', listing, ';']
        return ['export ', listing, ' from ', self.literal(node['source']), self.attributes(node['attributes']), ';']

    def export_default(self, node):
        """
        Print a default export.

        Args:
            node (dict): The ExportDefaultDeclaration node.

        Returns:
            object: The document.
        """
        declaration = node['declaration']
        if declaration['type'] in FUNCTION_LIKE:
            return ['export default ', self.statements_by_type[declaration['type']](declaration)]
        if leftmost(declaration)['type'] in EXPORT_START_WRAP:
            return ['export default (', self.expr(declaration), ');']
        return ['export default ', self.expr(declaration, PREC_ASSIGN), ';']

    def export_all(self, node):
        """
        Print an `export *` declaration.

        Args:
            node (dict): The ExportAllDeclaration node.

        Returns:
            object: The document.
        """
        exported = '' if node['exported'] is None else [' as ', self.module_name(node['exported'])]
        return ['export *', exported, ' from ', self.literal(node['source']), self.attributes(node['attributes']), ';']

    def literal(self, node):
        """
        Print a literal.

        Args:
            node (dict): The Literal node.

        Returns:
            str: The source text.
        """
        kind = node['kind']
        if kind == 'string':
            return string_literal(node['value'])
        if kind == 'number':
            if node.get('raw') is None:
                return number_text(node['value'])
            return number_literal(node['raw'])
        if kind == 'bigint':
            return node['raw'].lower()
        if kind == 'boolean':
            return 'true' if node['value'] else 'false'
        if kind == 'null':
            return 'null'
        return node['raw']

    def template(self, node):
        """
        Print a template literal.

        Args:
            node (dict): The TemplateLiteral node.

        Returns:
            object: The document.
        """
        parts = ['`']
        quasis = node['quasis']
        expressions = node['expressions']
        for index, quasi in enumerate(quasis):
            parts.append(quasi[1])
            if index < len(expressions):
                parts.append(['${', self.expr(expressions[index]), '}'])
        parts.append('`')
        return parts

    def tagged_template(self, node):
        """
        Print a tagged template.

        Args:
            node (dict): The TaggedTemplateExpression node.

        Returns:
            object: The document.
        """
        return [self.callee(node['tag']), self.template(node['quasi'])]

    def callee(self, node):
        """
        Print the callee of a call or tag, or the object of a member access.

        Args:
            node (dict): The expression.

        Returns:
            object: The document.
        """
        kind = node['type']
        if kind in FUNCTIONS or kind == 'ChainExpression' or kind == 'ClassExpression':
            return self.wrapped(node, PREC_LHS)
        if kind == 'Literal' and node['kind'] == 'number':
            return ['(', self.literal(node), ')']
        return self.expr(node, PREC_LHS)

    def array(self, node):
        """
        Print an array literal or pattern.

        Args:
            node (dict): The ArrayExpression or ArrayPattern node.

        Returns:
            object: The document.
        """
        elements = node['elements']
        if not elements:
            return '[]'
        printed = ['' if element is None else self.expr(element, PREC_ASSIGN) for element in elements]
        trailing_hole = elements[-1] is None
        rest = elements[-1] is not None and elements[-1]['type'] in ('RestElement', 'SpreadElement')
        trailing = ',' if trailing_hole else ('' if rest else IfBreak(','))
        if len(elements) >= FILL_MINIMUM and all(self.fillable(element) for element in elements):
            parts = []
            for index, item in enumerate(printed):
                if index:
                    parts.append(LINE)
                parts.append([item, ','] if index < len(printed) - 1 else item)
            return group(['[', indent([SOFTLINE, Fill(parts)]), trailing, SOFTLINE, ']'])
        return group(['[', indent([SOFTLINE, join([',', LINE], printed)]), trailing, SOFTLINE, ']'])

    def fillable(self, node):
        """
        Whether an array element is a short literal that can share lines with others.

        Args:
            node (dict|None): The element.

        Returns:
            bool: True for numbers, short strings, booleans and null.
        """
        if node is None:
            return False
        kind = node['type']
        if kind == 'UnaryExpression' and node['operator'] in '-+':
            node = node['argument']
            kind = node['type']
        if kind != 'Literal':
            return False
        if node['kind'] == 'string':
            return len(node['value']) <= FILL_STRING_LIMIT
        return node['kind'] in ('number', 'boolean', 'null', 'bigint')

    def property_key(self, node):
        """
        Print the key of a property or class member.

        Args:
            node (dict): The Property, MethodDefinition or PropertyDefinition node.

        Returns:
            object: The document.
        """
        key = node['key']
        if node['computed']:
            return ['[', self.expr(key, PREC_ASSIGN), ']']
        if key['type'] == 'Identifier':
            return key['name']
        if key['type'] == 'PrivateName':
            return '#' + key['name']
        return self.literal(key)

    def object_node(self, node):
        """
        Print an object literal or pattern.

        Args:
            node (dict): The ObjectExpression or ObjectPattern node.

        Returns:
            object: The document.
        """
        properties = node['properties']
        if not properties:
            return '{}'
        printed = []
        for prop in properties:
            if prop['type'] == 'Property':
                item = self.property(prop)
            else:
                item = self.expr(prop, PREC_ASSIGN)
            comments = prop.get('comments')
            if comments:
                item = [self.comments(comments), HARDLINE, item]
            printed.append(item)
        last = properties[-1]['type']
        trailing = '' if last == 'RestElement' else IfBreak(',')
        return group(['{', indent([LINE, join([',', LINE], printed)]), trailing, LINE, '}'])

    def property(self, node):
        """
        Print one property of an object literal or pattern.

        Args:
            node (dict): The Property node.

        Returns:
            object: The document.
        """
        value = node['value']
        if node['kind'] != 'init' or node['method']:
            return self.method_like(node, node['kind'] if node['kind'] != 'init' else 'method', False)
        key = self.property_key(node)
        if not node['computed'] and node['key']['type'] == 'Identifier':
            name = node['key']['name']
            if value['type'] == 'Identifier' and value['name'] == name:
                return name
            if value['type'] == 'AssignmentPattern' and value['left']['type'] == 'Identifier' and \
                    value['left']['name'] == name:
                return self.assignment_pattern(value)
        return self.assign_like(key, ':', value)

    def method_like(self, node, kind, is_static):
        """
        Print a method, getter or setter of an object or class.

        Args:
            node (dict): The Property or MethodDefinition node.
            kind (str): `method`, `get`, `set` or `constructor`.
            is_static (bool): Whether the class member is static.

        Returns:
            object: The document.
        """
        function = node['value']
        parts = []
        if is_static:
            parts.append('static ')
        if function['async']:
            parts.append('async ')
        if kind in ('get', 'set'):
            parts.append(kind + ' ')
        if function['generator']:
            parts.append('*')
        parts.append(self.property_key(node))
        parts.append(self.params(function['params']))
        parts.append(' ')
        parts.append(self.block(function['body']))
        return parts

    def params(self, params):
        """
        Print a parameter list.

        Args:
            params (list): Pattern nodes.

        Returns:
            object: The document.
        """
        if not params:
            return '()'
        if len(params) == 1:
            only = params[0]
            target = only['left'] if only['type'] == 'AssignmentPattern' else only
            if target['type'] in ('ObjectPattern', 'ArrayPattern', 'Identifier'):
                return ['(', self.pattern(only), ')']
        printed = [self.pattern(param) for param in params]
        trailing = '' if params[-1]['type'] == 'RestElement' else IfBreak(',')
        return group(['(', indent([SOFTLINE, join([',', LINE], printed)]), trailing, SOFTLINE, ')'])

    def function(self, node):
        """
        Print a function declaration or expression.

        Args:
            node (dict): The FunctionDeclaration or FunctionExpression node.

        Returns:
            object: The document.
        """
        parts = []
        if node['async']:
            parts.append('async ')
        parts.append('function* ' if node['generator'] else 'function ')
        if node['id'] is not None:
            parts.append(node['id']['name'])
        parts.append(self.params(node['params']))
        parts.append(' ')
        parts.append(self.block(node['body']))
        return parts

    def arrow(self, node):
        """
        Print an arrow function.

        Args:
            node (dict): The ArrowFunctionExpression node.

        Returns:
            object: The document.
        """
        head = ['async ' if node['async'] else '', self.params(node['params']), ' =>']
        body = node['body']
        if not node['expression']:
            return [head, ' ', self.block(body)]
        kind = body['type']
        if leftmost(body)['type'] in ('ObjectExpression', 'ObjectPattern'):
            return [head, ' (', self.expr(body), ')']
        if kind == 'SequenceExpression':
            return [head, ' (', self.expr(body), ')']
        printed = self.expr(body, PREC_ASSIGN)
        if kind in ('ArrayExpression', 'CallExpression', 'TemplateLiteral', 'TaggedTemplateExpression',
                    'ArrowFunctionExpression', 'FunctionExpression', 'NewExpression', 'ClassExpression',
                    'ObjectExpression') or (kind == 'MemberExpression'):
            return [head, ' ', printed]
        return group([head, group(indent([LINE, printed]))])

    def class_node(self, node):
        """
        Print a class declaration or expression.

        Args:
            node (dict): The ClassDeclaration or ClassExpression node.

        Returns:
            object: The document.
        """
        parts = ['class']
        if node['id'] is not None:
            parts.append(' ' + node['id']['name'])
        if node['superClass'] is not None:
            parts.append(' extends ')
            parts.append(self.callee(node['superClass']))
        parts.append(' ')
        members = node['body']
        inner = node.get('inner')
        if not members and not inner:
            parts.append('{}')
            return parts
        body = []
        previous = None
        for member in members:
            if previous is not None:
                body.append(HARDLINE)
                if not (previous['type'] == 'PropertyDefinition' and member['type'] == 'PropertyDefinition'):
                    body.append(HARDLINE)
            printed = self.class_member(member)
            if member.get('comments'):
                printed = [self.comments(member['comments']), HARDLINE, printed]
            body.append(printed)
            previous = member
        if inner:
            if members:
                body.append(HARDLINE)
            body.append(self.comments(inner))
        parts.append(['{', indent([HARDLINE, body]), HARDLINE, '}'])
        return parts

    def class_member(self, node):
        """
        Print one class member.

        Args:
            node (dict): A MethodDefinition, PropertyDefinition or StaticBlock node.

        Returns:
            object: The document.
        """
        kind = node['type']
        if kind == 'MethodDefinition':
            return self.method_like(node, node['kind'], node['static'])
        if kind == 'StaticBlock':
            return ['static ', self.braced(node['body'])]
        key = ['static ' if node['static'] else '', self.property_key(node)]
        if node['value'] is None:
            return [key, ';']
        return [self.assign_like(key, ' =', node['value']), ';']

    def unary(self, node):
        """
        Print a unary operator.

        Args:
            node (dict): The UnaryExpression node.

        Returns:
            object: The document.
        """
        operator = node['operator']
        argument = node['argument']
        if operator in WORD_OPERATORS:
            return [operator, ' ', self.expr(argument, PREC_UNARY)]
        if operator in '+-' and argument['type'] in ('UnaryExpression', 'UpdateExpression') and \
                argument['operator'][0] == operator:
            return [operator, '(', self.expr(argument), ')']
        return [operator, self.expr(argument, PREC_UNARY)]

    def update(self, node):
        """
        Print `++` or `--`.

        Args:
            node (dict): The UpdateExpression node.

        Returns:
            object: The document.
        """
        argument = self.expr(node['argument'], PREC_LHS)
        if node['prefix']:
            return [node['operator'], argument]
        return [argument, node['operator']]

    def await_expression(self, node):
        """
        Print an await expression.

        Args:
            node (dict): The AwaitExpression node.

        Returns:
            object: The document.
        """
        return ['await ', self.expr(node['argument'], PREC_UNARY)]

    def yield_expression(self, node):
        """
        Print a yield expression.

        Args:
            node (dict): The YieldExpression node.

        Returns:
            object: The document.
        """
        keyword = 'yield*' if node['delegate'] else 'yield'
        if node['argument'] is None:
            return keyword
        return [keyword, ' ', self.expr(node['argument'], PREC_ASSIGN)]

    def operand(self, node, minimum, parent_operator):
        """
        Print an operand of a binary operator.

        Args:
            node (dict): The operand.
            minimum (int): Lowest level allowed without parentheses.
            parent_operator (str): The operator it belongs to.

        Returns:
            object: The document.
        """
        kind = node['type']
        if kind == 'LogicalExpression':
            child = node['operator']
            if (parent_operator == '??') != (child == '??') or (parent_operator == '||' and child == '&&'):
                return self.wrapped(node, minimum)
        elif kind == 'BinaryExpression' and node['operator'] != parent_operator and \
                (node['operator'], parent_operator) in CLARIFIED:
            return self.wrapped(node, minimum)
        return self.expr(node, minimum)

    def binary(self, node):
        """
        Print a chain of binary or logical operators of one level.

        Args:
            node (dict): The BinaryExpression or LogicalExpression node.

        Returns:
            object: The document.
        """
        level = precedence(node)
        operator = node['operator']
        if operator == '**':
            left = self.operand(node['left'], PREC_POSTFIX, operator)
            return [left, ' ** ', self.operand(node['right'], level, operator)]
        links = []
        current = node
        while current['type'] in ('BinaryExpression', 'LogicalExpression') and precedence(current) == level and \
                current['operator'] != '**' and (current is node or not current.get('comments')):
            links.append(current)
            current = current['left']
        first = self.operand(current, level, links[-1]['operator'])
        rest = []
        for link in reversed(links):
            rest.append([' ', link['operator'], LINE, self.operand(link['right'], level + 1, link['operator'])])
        return group([first, indent(rest)])

    def assignment(self, node):
        """
        Print an assignment.

        Args:
            node (dict): The AssignmentExpression node.

        Returns:
            object: The document.
        """
        return self.assign_like(self.pattern(node['left']), ' ' + node['operator'], node['right'])

    def assignment_pattern(self, node):
        """
        Print a binding with a default value.

        Args:
            node (dict): The AssignmentPattern node.

        Returns:
            object: The document.
        """
        return [self.pattern(node['left']), ' = ', self.expr(node['right'], PREC_ASSIGN)]

    def conditional(self, node):
        """
        Print a conditional expression.

        Args:
            node (dict): The ConditionalExpression node.

        Returns:
            object: The document.
        """
        return group([
            self.expr(node['test'], PREC_CONDITIONAL + 1),
            indent([LINE, '? ', self.expr(node['consequent'], PREC_ASSIGN),
                    LINE, ': ', self.expr(node['alternate'], PREC_ASSIGN)]),
        ])

    def sequence(self, node):
        """
        Print a comma sequence.

        Args:
            node (dict): The SequenceExpression node.

        Returns:
            object: The document.
        """
        return group(join([',', LINE], [self.expr(item, PREC_ASSIGN) for item in node['expressions']]))

    def spread(self, node):
        """
        Print a spread or rest element.

        Args:
            node (dict): The SpreadElement or RestElement node.

        Returns:
            object: The document.
        """
        return ['...', self.expr(node['argument'], PREC_ASSIGN)]

    def import_expression(self, node):
        """
        Print a dynamic import.

        Args:
            node (dict): The ImportExpression node.

        Returns:
            object: The document.
        """
        arguments = [node['source']]
        if node['options'] is not None:
            arguments.append(node['options'])
        return ['import', self.arguments(arguments)]

    def new_expression(self, node):
        """
        Print a new expression.

        Args:
            node (dict): The NewExpression node.

        Returns:
            object: The document.
        """
        callee = node['callee']
        if contains_call(callee) or callee['type'] == 'ChainExpression':
            printed = self.wrapped(callee, PREC_LHS)
        else:
            printed = self.callee(callee)
        return ['new ', printed, self.arguments(node['arguments'])]

    def arguments(self, arguments):
        """
        Print call arguments, hugging a last or first function or literal.

        Args:
            arguments (list): Argument nodes.

        Returns:
            object: The document.
        """
        if not arguments:
            return '()'
        printed = [self.expr(argument, PREC_ASSIGN) for argument in arguments]
        last = arguments[-1]
        if self.huggable(last) and not any(self.huggable(argument) for argument in arguments[:-1]):
            return ['(', join(', ', printed), ')']
        first = arguments[0]
        if len(arguments) > 1 and first['type'] in FUNCTIONS and self.huggable(first) and all(
                is_simple_argument(argument) for argument in arguments[1:]):
            return ['(', join(', ', printed), ')']
        trailing = '' if last['type'] == 'SpreadElement' else IfBreak(',')
        return group(['(', indent([SOFTLINE, join([',', LINE], printed)]), trailing, SOFTLINE, ')'])

    def huggable(self, node):
        """
        Whether an argument can open on the call's line and close with it.

        Args:
            node (dict): The argument.

        Returns:
            bool: True for functions and non-empty object or array literals.
        """
        kind = node['type']
        if kind == 'ObjectExpression':
            return bool(node['properties'])
        if kind == 'ArrayExpression':
            return bool(node['elements'])
        return kind in FUNCTIONS

    def call_or_member(self, node):
        """
        Print a call or member access, as a broken chain when it holds enough calls.

        Args:
            node (dict): The CallExpression or MemberExpression node.

        Returns:
            object: The document.
        """
        links = []
        current = node
        calls = 0
        while True:
            kind = current['type']
            if kind == 'CallExpression':
                links.append(current)
                if current['callee']['type'] == 'MemberExpression' and not current['callee']['computed']:
                    calls += 1
                current = current['callee']
            elif kind == 'MemberExpression':
                links.append(current)
                current = current['object']
            else:
                break
            if current.get('comments'):
                break
        links.reverse()
        if calls >= CHAIN_MINIMUM:
            return self.member_chain(current, links, calls)
        printed = self.callee(current)
        for link in links:
            printed = [printed, self.link(link)]
        return printed

    def link(self, node):
        """
        Print the part a call or member access adds to the expression before it.

        Args:
            node (dict): The CallExpression or MemberExpression node.

        Returns:
            object: The document.
        """
        optional = '?.' if node['optional'] else ''
        if node['type'] == 'CallExpression':
            return [optional, self.arguments(node['arguments'])]
        prop = node['property']
        if node['computed']:
            return [optional, '[', self.expr(prop), ']']
        name = '#' + prop['name'] if prop['type'] == 'PrivateName' else prop['name']
        return [optional or '.', name]

    def member_chain(self, head, links, calls):
        """
        Print a chain of member calls with one call per line when it does not fit.

        Args:
            head (dict): The expression the chain starts from.
            links (list): The calls and member accesses in source order.
            calls (int): Number of method calls in the chain.

        Returns:
            object: The document.
        """
        groups = []
        current = []
        for link in links:
            starts = link['type'] == 'MemberExpression' and not link['computed']
            if starts and current:
                groups.append(current)
                current = []
            current.append(link)
        if current:
            groups.append(current)
        first = [self.callee(head)]
        index = 0
        if groups and not (groups[0][0]['type'] == 'MemberExpression' and not groups[0][0]['computed']):
            first.extend(self.link(link) for link in groups[0])
            index = 1
        head_short = head['type'] == 'ThisExpression' or (head['type'] == 'Identifier' and len(head['name']) <= SHORT_HEAD)
        if head_short and index < len(groups) and index == 0:
            first.extend(self.link(link) for link in groups[0])
            index = 1
        rest = [[SOFTLINE, [self.link(link) for link in chunk]] for chunk in groups[index:]]
        if not rest:
            return first
        complex_arguments = any(
            link['type'] == 'CallExpression' and not all(is_simple_argument(argument) for argument in link['arguments'])
            for link in links)
        return group([first, indent(rest)], broken=complex_arguments and calls > CHAIN_MINIMUM - 1)
