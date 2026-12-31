"""
Expressions, patterns, functions and classes.

Arrow functions and destructuring assignments are read with the cover
grammar: a parenthesised list or an object or array literal is parsed as an
expression first and turned into parameters or a pattern once `=>` or `=`
shows what it was.
"""

import re

from .lexer import EOF, NAME, NUMBER, PRIVATE, PUNCT, STRING, TEMPLATE
from .parser_base import RESERVED

BINARY_PRECEDENCE = {
    '??': 1, '||': 2, '&&': 3, '|': 4, '^': 5, '&': 6,
    '==': 7, '!=': 7, '===': 7, '!==': 7,
    '<': 8, '>': 8, '<=': 8, '>=': 8, 'instanceof': 8, 'in': 8,
    '<<': 9, '>>': 9, '>>>': 9,
    '+': 10, '-': 10, '*': 11, '/': 11, '%': 11, '**': 12,
}
LOGICAL = frozenset(('&&', '||', '??'))
ASSIGNMENT = frozenset(('=', '+=', '-=', '*=', '/=', '%=', '**=', '<<=', '>>=', '>>>=', '&=', '|=', '^=',
                        '&&=', '||=', '??='))
UNARY_PUNCT = frozenset(('!', '~', '+', '-'))
UNARY_NAMES = frozenset(('typeof', 'void', 'delete'))
EXPRESSION_START_PUNCT = frozenset(('(', '[', '{', '!', '~', '+', '-', '++', '--', '/', '/=', '`'))
PROPERTY_END = frozenset(('(', ':', ',', '}', '=', ';', ')'))
ARROW_AHEAD = re.compile(r'[ \t]*=>')
AWAIT_NOT_BEFORE = frozenset(('+', '-', '/', '/='))


class ExpressionParser(object):
    """
    Reads expressions into ESTree nodes.
    """

    def parse_expression(self, no_in=False):
        """
        Read an expression, comma sequences included.

        Args:
            no_in (bool): Whether `in` is not an operator here, as in a `for` head.

        Returns:
            dict: The node.
        """
        expression = self.parse_assign(no_in)
        if not self.at(','):
            return expression
        expressions = [expression]
        while self.eat(','):
            expressions.append(self.parse_assign(no_in))
        return {'type': 'SequenceExpression', 'expressions': expressions}

    def parse_assign(self, no_in=False):
        """
        Read an assignment expression: arrows, yield, conditionals and assignments.

        Args:
            no_in (bool): Whether `in` is not an operator here.

        Returns:
            dict: The node.
        """
        token = self.tok
        comments = self.take_comments(token) if self.comment_index < len(self.lexer.comments) else None
        if token.type is NAME:
            if token.value == 'yield' and self.in_generator:
                node = self.parse_yield(no_in)
                if comments:
                    node['comments'] = comments
                return node
            arrow = self.parse_simple_arrow(no_in)
            if arrow is not None:
                if comments:
                    arrow['comments'] = comments
                return arrow
        left = self.parse_conditional(no_in)
        token = self.tok
        if token.type is PUNCT and token.value in ASSIGNMENT:
            operator = token.value
            if operator == '=' and left['type'] in ('ObjectExpression', 'ArrayExpression'):
                left = self.to_pattern(left)
            elif left['type'] not in ('Identifier', 'MemberExpression', 'ObjectPattern', 'ArrayPattern'):
                self.error('invalid assignment target')
            self.advance()
            left = {'type': 'AssignmentExpression', 'operator': operator, 'left': left,
                    'right': self.parse_assign(no_in)}
        if comments:
            left['comments'] = comments
        return left

    def parse_simple_arrow(self, no_in):
        """
        Read `x => ...` and `async x => ...` when the current name starts one.

        Args:
            no_in (bool): Whether `in` is not an operator in the body.

        Returns:
            dict: The arrow node, or None when the name does not start an arrow.
        """
        token = self.tok
        if ARROW_AHEAD.match(self.source, token.end):
            if token.value in RESERVED:
                return None
            self.advance()
            self.bindings.add(token.value)
            return self.parse_arrow_body([{'type': 'Identifier', 'name': token.value}], False, no_in)
        if token.value != 'async':
            return None
        following = self.peek()
        if following.type is NAME and not following.newline and following.value != 'function':
            state = self.lexer.save()
            saved = (self.tok, self.prev_end)
            self.advance()
            name = self.tok
            self.advance()
            if self.at('=>') and not self.tok.newline:
                self.bindings.add(name.value)
                return self.parse_arrow_body([{'type': 'Identifier', 'name': name.value}], True, no_in)
            self.lexer.restore(state)
            self.tok, self.prev_end = saved
        return None

    def parse_arrow_body(self, params, is_async, no_in):
        """
        Read `=> body` once the parameters are known.

        Args:
            params (list): Parameter pattern nodes.
            is_async (bool): Whether the arrow is async.
            no_in (bool): Whether `in` is not an operator in an expression body.

        Returns:
            dict: An ArrowFunctionExpression node.
        """
        self.expect('=>')
        state = self.enter_function(is_async, False)
        if self.at('{'):
            body = self.parse_function_body()
            expression = False
        else:
            body = self.parse_assign(no_in)
            expression = True
        self.leave_function(state)
        return {'type': 'ArrowFunctionExpression', 'params': params, 'body': body, 'async': is_async,
                'expression': expression}

    def parse_yield(self, no_in):
        """
        Read a yield expression.

        Args:
            no_in (bool): Whether `in` is not an operator here.

        Returns:
            dict: A YieldExpression node.
        """
        self.advance()
        delegate = False
        argument = None
        token = self.tok
        if not token.newline:
            if self.at('*'):
                self.advance()
                delegate = True
                argument = self.parse_assign(no_in)
            elif self.starts_expression(token):
                argument = self.parse_assign(no_in)
        return {'type': 'YieldExpression', 'argument': argument, 'delegate': delegate}

    def starts_expression(self, token):
        """
        Whether a token can start an expression.

        Args:
            token (Token): The token.

        Returns:
            bool: True when it can.
        """
        kind = token.type
        if kind is PUNCT:
            return token.value in EXPRESSION_START_PUNCT
        if kind is NAME:
            return token.value not in ('in', 'of', 'instanceof')
        return kind is not EOF

    def parse_conditional(self, no_in):
        """
        Read a conditional expression.

        Args:
            no_in (bool): Whether `in` is not an operator here.

        Returns:
            dict: The node.
        """
        test = self.parse_binary(0, no_in)
        if not self.at('?'):
            return test
        self.advance()
        consequent = self.parse_assign(False)
        self.expect(':')
        alternate = self.parse_assign(no_in)
        return {'type': 'ConditionalExpression', 'test': test, 'consequent': consequent, 'alternate': alternate}

    def parse_binary(self, minimum, no_in):
        """
        Read binary and logical operators by precedence climbing.

        Args:
            minimum (int): Lowest precedence this call may consume.
            no_in (bool): Whether `in` is not an operator here.

        Returns:
            dict: The node.
        """
        if self.tok.type is PRIVATE:
            name = self.advance().value
            left = {'type': 'PrivateName', 'name': name}
            if not self.at_name('in'):
                self.error('private name outside a member access')
        else:
            left = self.parse_unary()
        while True:
            token = self.tok
            kind = token.type
            if kind is PUNCT:
                operator = token.value
            elif kind is NAME and (token.value == 'instanceof' or (token.value == 'in' and not no_in)):
                operator = token.value
            else:
                return left
            precedence = BINARY_PRECEDENCE.get(operator)
            if precedence is None or precedence <= minimum:
                return left
            self.advance()
            if operator == '**':
                right = self.parse_binary(precedence - 1, no_in)
            else:
                right = self.parse_binary(precedence, no_in)
            left = {'type': 'LogicalExpression' if operator in LOGICAL else 'BinaryExpression',
                    'operator': operator, 'left': left, 'right': right}

    def parse_unary(self):
        """
        Read prefix operators, await and postfix updates.

        Returns:
            dict: The node.
        """
        token = self.tok
        kind = token.type
        if kind is PUNCT:
            value = token.value
            if value in UNARY_PUNCT:
                self.advance()
                return {'type': 'UnaryExpression', 'operator': value, 'argument': self.parse_unary()}
            if value == '++' or value == '--':
                self.advance()
                argument = self.parse_unary()
                return {'type': 'UpdateExpression', 'operator': value, 'prefix': True, 'argument': argument}
        elif kind is NAME:
            value = token.value
            if value in UNARY_NAMES:
                self.advance()
                return {'type': 'UnaryExpression', 'operator': value, 'argument': self.parse_unary()}
            if value == 'await' and (self.in_async or self.function_depth == 0):
                if self.in_async or self.top_level_await():
                    self.advance()
                    return {'type': 'AwaitExpression', 'argument': self.parse_unary()}
        expression = self.parse_lhs()
        token = self.tok
        if token.type is PUNCT and (token.value == '++' or token.value == '--') and not token.newline:
            self.advance()
            return {'type': 'UpdateExpression', 'operator': token.value, 'prefix': False, 'argument': expression}
        return expression

    def top_level_await(self):
        """
        Whether `await` outside any function is an operator rather than a name.

        Returns:
            bool: True when an operand follows it on the same line.
        """
        following = self.peek()
        if following.newline or not self.starts_expression(following):
            return False
        return not (following.type is PUNCT and following.value in AWAIT_NOT_BEFORE)

    def parse_arguments(self):
        """
        Read a call's argument list, from `(` to `)`.

        Returns:
            list: Argument nodes, SpreadElement for `...x`.
        """
        self.expect('(')
        arguments = []
        while not self.at(')'):
            if self.at('...'):
                self.advance()
                arguments.append({'type': 'SpreadElement', 'argument': self.parse_assign()})
            else:
                arguments.append(self.parse_assign())
            if not self.eat(','):
                break
        self.expect(')')
        return arguments

    def parse_lhs(self):
        """
        Read a primary expression with its member accesses, calls and tagged templates.

        Returns:
            dict: The node.
        """
        if self.at_name('new'):
            expression = self.parse_new()
        else:
            expression = self.parse_primary()
        return self.parse_suffixes(expression, True)

    def parse_suffixes(self, expression, calls):
        """
        Read the `.x`, `[x]`, `?.`, call and template suffixes after an expression.

        Args:
            expression (dict): The expression so far.
            calls (bool): Whether calls are read, False for the callee of `new`.

        Returns:
            dict: The node, wrapped in a ChainExpression when it holds `?.`.
        """
        chain = False
        while True:
            token = self.tok
            kind = token.type
            if kind is PUNCT:
                value = token.value
                if value == '.':
                    self.advance()
                    if self.tok.type is PRIVATE:
                        prop = {'type': 'PrivateName', 'name': self.advance().value}
                    else:
                        prop = {'type': 'Identifier', 'name': self.identifier_name()}
                    expression = {'type': 'MemberExpression', 'object': expression, 'property': prop,
                                  'computed': False, 'optional': False}
                    continue
                if value == '[':
                    self.advance()
                    prop = self.parse_expression()
                    self.expect(']')
                    expression = {'type': 'MemberExpression', 'object': expression, 'property': prop,
                                  'computed': True, 'optional': False}
                    continue
                if value == '(' and calls:
                    expression = {'type': 'CallExpression', 'callee': expression,
                                  'arguments': self.parse_arguments(), 'optional': False}
                    continue
                if value == '?.' and calls:
                    self.advance()
                    chain = True
                    if self.at('('):
                        expression = {'type': 'CallExpression', 'callee': expression,
                                      'arguments': self.parse_arguments(), 'optional': True}
                    elif self.at('['):
                        self.advance()
                        prop = self.parse_expression()
                        self.expect(']')
                        expression = {'type': 'MemberExpression', 'object': expression, 'property': prop,
                                      'computed': True, 'optional': True}
                    else:
                        if self.tok.type is PRIVATE:
                            prop = {'type': 'PrivateName', 'name': self.advance().value}
                        else:
                            prop = {'type': 'Identifier', 'name': self.identifier_name()}
                        expression = {'type': 'MemberExpression', 'object': expression, 'property': prop,
                                      'computed': False, 'optional': True}
                    continue
            elif kind is TEMPLATE:
                if chain:
                    self.error('tagged template in an optional chain')
                expression = {'type': 'TaggedTemplateExpression', 'tag': expression,
                              'quasi': self.parse_template()}
                continue
            break
        if chain:
            return {'type': 'ChainExpression', 'expression': expression}
        return expression

    def parse_new(self):
        """
        Read a `new` expression or `new.target`.

        Returns:
            dict: The node.
        """
        self.advance()
        if self.at('.'):
            self.advance()
            return {'type': 'MetaProperty', 'meta': 'new', 'property': self.identifier_name()}
        if self.at_name('new'):
            callee = self.parse_new()
        else:
            callee = self.parse_primary()
        callee = self.parse_suffixes(callee, False)
        arguments = self.parse_arguments() if self.at('(') else []
        return {'type': 'NewExpression', 'callee': callee, 'arguments': arguments}

    def parse_template(self):
        """
        Read a template literal starting at the current template token.

        Returns:
            dict: A TemplateLiteral node with `quasis` as (cooked, raw) pairs.
        """
        token = self.tok
        quasis = []
        expressions = []
        while True:
            cooked, raw, tail = token.value
            quasis.append((cooked, raw))
            if tail:
                self.advance()
                break
            self.advance()
            expressions.append(self.parse_expression())
            if not self.at('}'):
                self.error('expected the end of a template interpolation')
            token = self.lexer.template_continue(self.tok)
            self.tok = token
        return {'type': 'TemplateLiteral', 'quasis': quasis, 'expressions': expressions}

    def parse_primary(self):
        """
        Read a primary expression.

        Returns:
            dict: The node.
        """
        token = self.tok
        kind = token.type
        if kind is NAME:
            value = token.value
            handler = self.PRIMARY_NAMES.get(value)
            if handler is not None:
                return handler(self)
            if value in RESERVED:
                self.error()
            if value == 'async':
                following = self.peek()
                if following.type is NAME and following.value == 'function' and not following.newline:
                    self.advance()
                    return self.parse_function(True, True)
                if following.type is PUNCT and following.value == '(' and not following.newline:
                    return self.parse_async_call()
            self.advance()
            return {'type': 'Identifier', 'name': value}
        if kind is NUMBER:
            self.advance()
            if token.value is None:
                return {'type': 'Literal', 'kind': 'bigint', 'value': None, 'raw': token.raw}
            return {'type': 'Literal', 'kind': 'number', 'value': token.value, 'raw': token.raw}
        if kind is STRING:
            self.advance()
            return {'type': 'Literal', 'kind': 'string', 'value': token.value, 'raw': token.raw}
        if kind is TEMPLATE:
            return self.parse_template()
        if kind is PUNCT:
            value = token.value
            if value == '(':
                return self.parse_paren()
            if value == '[':
                return self.parse_array()
            if value == '{':
                return self.parse_object()
            if value == '/' or value == '/=':
                regex = self.lexer.regex(token)
                self.tok = regex
                self.advance()
                return {'type': 'Literal', 'kind': 'regex', 'value': None, 'raw': regex.raw}
        self.error()

    def parse_keyword_literal(self):
        """
        Read `this`, `null`, `true`, `false` or `super`.

        Returns:
            dict: The node.
        """
        value = self.advance().value
        if value == 'this':
            return {'type': 'ThisExpression'}
        if value == 'super':
            return {'type': 'Super'}
        if value == 'null':
            return {'type': 'Literal', 'kind': 'null', 'value': None, 'raw': 'null'}
        return {'type': 'Literal', 'kind': 'boolean', 'value': value == 'true', 'raw': value}

    def parse_function_expression(self):
        """
        Read a function expression.

        Returns:
            dict: A FunctionExpression node.
        """
        return self.parse_function(False, True)

    def parse_class_expression(self):
        """
        Read a class expression.

        Returns:
            dict: A ClassExpression node.
        """
        return self.parse_class(True)

    def parse_import_expression(self):
        """
        Read `import(...)` or `import.meta`.

        Returns:
            dict: The node.
        """
        self.advance()
        if self.at('.'):
            self.advance()
            return {'type': 'MetaProperty', 'meta': 'import', 'property': self.identifier_name()}
        arguments = self.parse_arguments()
        if not arguments:
            self.error('import() needs a source')
        return {'type': 'ImportExpression', 'source': arguments[0], 'options': arguments[1] if len(arguments) > 1 else None}

    PRIMARY_NAMES = {
        'this': parse_keyword_literal,
        'super': parse_keyword_literal,
        'null': parse_keyword_literal,
        'true': parse_keyword_literal,
        'false': parse_keyword_literal,
        'function': parse_function_expression,
        'class': parse_class_expression,
        'import': parse_import_expression,
    }

    def parse_async_call(self):
        """
        Read `async(...)`, which is a call or the parameters of an async arrow.

        Returns:
            dict: A CallExpression or ArrowFunctionExpression node.
        """
        self.advance()
        arguments = self.parse_arguments()
        if self.at('=>') and not self.tok.newline:
            return self.parse_arrow_body(self.to_params(arguments), True, False)
        return {'type': 'CallExpression', 'callee': {'type': 'Identifier', 'name': 'async'},
                'arguments': arguments, 'optional': False}

    def parse_paren(self):
        """
        Read a parenthesised expression or the parameters of an arrow.

        Returns:
            dict: The node.
        """
        self.expect('(')
        items = []
        trailing = False
        while not self.at(')'):
            if self.at('...'):
                self.advance()
                items.append({'type': 'SpreadElement', 'argument': self.parse_assign()})
            else:
                items.append(self.parse_assign())
            if not self.eat(','):
                break
            if self.at(')'):
                trailing = True
        self.expect(')')
        if self.at('=>') and not self.tok.newline:
            return self.parse_arrow_body(self.to_params(items), False, False)
        if not items or trailing or any(item['type'] == 'SpreadElement' for item in items):
            self.error('invalid parenthesised expression')
        if len(items) == 1:
            return items[0]
        return {'type': 'SequenceExpression', 'expressions': items}

    def to_params(self, items):
        """
        Turn a parsed list into arrow parameters.

        Args:
            items (list): Expression nodes.

        Returns:
            list: Pattern nodes.
        """
        return [self.to_pattern(item) for item in items]

    def to_pattern(self, node):
        """
        Turn an expression read with the cover grammar into a pattern.

        Args:
            node (dict): The expression.

        Returns:
            dict: The pattern.
        """
        kind = node['type']
        if kind == 'Identifier':
            self.bindings.add(node['name'])
            return node
        if kind in ('MemberExpression', 'ObjectPattern', 'ArrayPattern', 'AssignmentPattern', 'RestElement'):
            return node
        if kind == 'SpreadElement':
            return {'type': 'RestElement', 'argument': self.to_pattern(node['argument'])}
        if kind == 'AssignmentExpression' and node['operator'] == '=':
            return {'type': 'AssignmentPattern', 'left': self.to_pattern(node['left']), 'right': node['right']}
        if kind == 'ArrayExpression':
            return {'type': 'ArrayPattern',
                    'elements': [None if item is None else self.to_pattern(item) for item in node['elements']]}
        if kind == 'ObjectExpression':
            properties = []
            for item in node['properties']:
                if item['type'] == 'SpreadElement':
                    properties.append({'type': 'RestElement', 'argument': self.to_pattern(item['argument'])})
                elif item['kind'] != 'init' or item['method']:
                    self.error('invalid destructuring target')
                else:
                    converted = dict(item)
                    converted['value'] = self.to_pattern(item['value'])
                    properties.append(converted)
            return {'type': 'ObjectPattern', 'properties': properties}
        self.error('invalid destructuring target')

    def parse_array(self):
        """
        Read an array literal.

        Returns:
            dict: An ArrayExpression node; holes are None.
        """
        self.expect('[')
        elements = []
        while not self.at(']'):
            if self.at(','):
                self.advance()
                elements.append(None)
                continue
            if self.at('...'):
                self.advance()
                elements.append({'type': 'SpreadElement', 'argument': self.parse_assign()})
            else:
                elements.append(self.parse_assign())
            if not self.eat(','):
                break
        self.expect(']')
        return {'type': 'ArrayExpression', 'elements': elements}

    def parse_property_key(self):
        """
        Read a property key.

        Returns:
            tuple: (key node, computed flag).
        """
        token = self.tok
        kind = token.type
        if kind is NAME:
            self.advance()
            return {'type': 'Identifier', 'name': token.value}, False
        if kind is STRING:
            self.advance()
            return {'type': 'Literal', 'kind': 'string', 'value': token.value, 'raw': token.raw}, False
        if kind is NUMBER:
            self.advance()
            if token.value is None:
                return {'type': 'Literal', 'kind': 'bigint', 'value': None, 'raw': token.raw}, False
            return {'type': 'Literal', 'kind': 'number', 'value': token.value, 'raw': token.raw}, False
        if kind is PRIVATE:
            self.advance()
            return {'type': 'PrivateName', 'name': token.value}, False
        if self.at('['):
            self.advance()
            key = self.parse_assign()
            self.expect(']')
            return key, True
        self.error('expected a property name')

    def modifier_follows(self):
        """
        Whether the current name is a modifier such as `get` rather than a key.

        Returns:
            bool: True when a key or `*` follows it on the same line.
        """
        following = self.peek()
        if following.type is PUNCT:
            return following.value in ('[', '*')
        return following.type is not EOF

    def parse_object(self):
        """
        Read an object literal.

        Returns:
            dict: An ObjectExpression node.
        """
        self.expect('{')
        properties = []
        while not self.at('}'):
            comments = self.take_comments(self.tok)
            if self.at('...'):
                self.advance()
                prop = {'type': 'SpreadElement', 'argument': self.parse_assign()}
            else:
                prop = self.parse_object_member()
            if comments:
                prop['comments'] = comments
            properties.append(prop)
            if not self.eat(','):
                break
        self.expect('}')
        return {'type': 'ObjectExpression', 'properties': properties}

    def parse_object_member(self):
        """
        Read one property, method or accessor of an object literal.

        Returns:
            dict: A Property node.
        """
        is_async = False
        is_generator = False
        kind = 'init'
        token = self.tok
        if token.type is NAME and token.value in ('get', 'set', 'async') and self.modifier_follows():
            if token.value == 'async':
                if self.peek().newline:
                    self.error('line break after async')
                is_async = True
            else:
                kind = token.value
            self.advance()
        if self.at('*'):
            self.advance()
            is_generator = True
        key_token = self.tok
        key, computed = self.parse_property_key()
        if self.at('('):
            value = self.parse_method(is_async, is_generator)
            return {'type': 'Property', 'key': key, 'value': value, 'kind': kind, 'computed': computed,
                    'shorthand': False, 'method': kind == 'init'}
        if kind != 'init' or is_async or is_generator:
            self.error('expected a method')
        if self.eat(':'):
            return {'type': 'Property', 'key': key, 'value': self.parse_assign(), 'kind': 'init',
                    'computed': computed, 'shorthand': False, 'method': False}
        if computed or key_token.type is not NAME or key['name'] in RESERVED:
            self.error('expected a property value')
        value = {'type': 'Identifier', 'name': key['name']}
        if self.at('='):
            self.advance()
            self.bindings.add(key['name'])
            value = {'type': 'AssignmentPattern', 'left': value, 'right': self.parse_assign()}
        return {'type': 'Property', 'key': key, 'value': value, 'kind': 'init', 'computed': False,
                'shorthand': True, 'method': False}

    def parse_method(self, is_async, is_generator):
        """
        Read the parameters and body of a method.

        Args:
            is_async (bool): Whether it is async.
            is_generator (bool): Whether it is a generator.

        Returns:
            dict: A FunctionExpression node without a name.
        """
        state = self.enter_function(is_async, is_generator)
        params = self.parse_params()
        body = self.parse_function_body()
        self.leave_function(state)
        return {'type': 'FunctionExpression', 'id': None, 'params': params, 'body': body, 'async': is_async,
                'generator': is_generator}

    def parse_params(self):
        """
        Read a parameter list, from `(` to `)`.

        Returns:
            list: Pattern nodes.
        """
        self.expect('(')
        params = []
        while not self.at(')'):
            if self.at('...'):
                self.advance()
                params.append({'type': 'RestElement', 'argument': self.parse_binding()})
                break
            params.append(self.parse_binding_element())
            if not self.eat(','):
                break
        self.expect(')')
        return params

    def parse_binding_element(self):
        """
        Read a binding pattern with an optional default.

        Returns:
            dict: The pattern.
        """
        target = self.parse_binding()
        if self.at('='):
            self.advance()
            return {'type': 'AssignmentPattern', 'left': target, 'right': self.parse_assign()}
        return target

    def parse_binding(self):
        """
        Read a binding target: a name, an object pattern or an array pattern.

        Returns:
            dict: The pattern.
        """
        if self.at('['):
            self.advance()
            elements = []
            while not self.at(']'):
                if self.at(','):
                    self.advance()
                    elements.append(None)
                    continue
                if self.at('...'):
                    self.advance()
                    elements.append({'type': 'RestElement', 'argument': self.parse_binding()})
                else:
                    elements.append(self.parse_binding_element())
                if not self.eat(','):
                    break
            self.expect(']')
            return {'type': 'ArrayPattern', 'elements': elements}
        if self.at('{'):
            self.advance()
            properties = []
            while not self.at('}'):
                if self.at('...'):
                    self.advance()
                    properties.append({'type': 'RestElement', 'argument': self.parse_binding()})
                else:
                    key_token = self.tok
                    key, computed = self.parse_property_key()
                    if self.eat(':'):
                        value = self.parse_binding_element()
                        shorthand = False
                    else:
                        if computed or key_token.type is not NAME:
                            self.error('expected a binding')
                        self.bindings.add(key['name'])
                        value = {'type': 'Identifier', 'name': key['name']}
                        if self.at('='):
                            self.advance()
                            value = {'type': 'AssignmentPattern', 'left': value, 'right': self.parse_assign()}
                        shorthand = True
                    properties.append({'type': 'Property', 'key': key, 'value': value, 'kind': 'init',
                                       'computed': computed, 'shorthand': shorthand, 'method': False})
                if not self.eat(','):
                    break
            self.expect('}')
            return {'type': 'ObjectPattern', 'properties': properties}
        return self.binding_name()

    def parse_function_body(self):
        """
        Read a function body block, directives included.

        Returns:
            dict: A BlockStatement node.
        """
        self.expect('{')
        body = self.parse_statement_list(True)
        inner = self.take_comments(self.tok)
        self.expect('}')
        block = {'type': 'BlockStatement', 'body': body}
        if inner:
            block['inner'] = inner
        return block

    def parse_function(self, is_async, expression):
        """
        Read a function declaration or expression from the `function` keyword.

        Args:
            is_async (bool): Whether `async` came before it.
            expression (bool): Whether it is an expression, where the name is optional.

        Returns:
            dict: A FunctionDeclaration or FunctionExpression node.
        """
        self.expect_name('function')
        is_generator = self.eat('*')
        name = None
        if self.tok.type is NAME:
            name = self.binding_name()
        elif not expression:
            self.error('function declaration needs a name')
        state = self.enter_function(is_async, is_generator)
        params = self.parse_params()
        body = self.parse_function_body()
        self.leave_function(state)
        return {'type': 'FunctionExpression' if expression else 'FunctionDeclaration', 'id': name,
                'params': params, 'body': body, 'async': is_async, 'generator': is_generator}

    def parse_class(self, expression):
        """
        Read a class declaration or expression from the `class` keyword.

        Args:
            expression (bool): Whether it is an expression, where the name is optional.

        Returns:
            dict: A ClassDeclaration or ClassExpression node.
        """
        self.expect_name('class')
        name = None
        if self.tok.type is NAME and not self.at_name('extends'):
            name = self.binding_name()
        elif not expression:
            self.error('class declaration needs a name')
        superclass = None
        if self.at_name('extends'):
            self.advance()
            superclass = self.parse_lhs()
        self.expect('{')
        members = []
        while not self.at('}'):
            if self.eat(';'):
                continue
            comments = self.take_comments(self.tok)
            member = self.parse_class_member()
            if comments:
                member['comments'] = comments
            members.append(member)
        inner = self.take_comments(self.tok)
        self.expect('}')
        node = {'type': 'ClassExpression' if expression else 'ClassDeclaration', 'id': name,
                'superClass': superclass, 'body': members}
        if inner:
            node['inner'] = inner
        return node

    def parse_class_member(self):
        """
        Read one class member: a method, accessor, field or static block.

        Returns:
            dict: A MethodDefinition, PropertyDefinition or StaticBlock node.
        """
        is_static = False
        if self.at_name('static'):
            following = self.peek()
            if following.type is PUNCT and following.value == '{':
                self.advance()
                state = self.enter_function(False, False)
                block = self.parse_function_body()
                self.leave_function(state)
                return {'type': 'StaticBlock', 'body': block['body']}
            if not (following.type is PUNCT and following.value in PROPERTY_END):
                self.advance()
                is_static = True
        is_async = False
        is_generator = False
        kind = 'method'
        token = self.tok
        if token.type is NAME and token.value in ('get', 'set', 'async'):
            following = self.peek()
            if not (following.type is PUNCT and following.value in PROPERTY_END) and (
                    token.value != 'async' or not following.newline):
                if token.value == 'async':
                    is_async = True
                else:
                    kind = token.value
                self.advance()
        if self.at('*'):
            self.advance()
            is_generator = True
        key, computed = self.parse_property_key()
        if self.at('('):
            if not computed and not is_static and key['type'] == 'Identifier' and key['name'] == 'constructor':
                kind = 'constructor'
            value = self.parse_method(is_async, is_generator)
            return {'type': 'MethodDefinition', 'key': key, 'computed': computed, 'kind': kind,
                    'static': is_static, 'value': value}
        value = None
        if self.eat('='):
            state = self.enter_function(False, False)
            value = self.parse_assign()
            self.leave_function(state)
        self.semicolon()
        return {'type': 'PropertyDefinition', 'key': key, 'computed': computed, 'static': is_static,
                'value': value}
