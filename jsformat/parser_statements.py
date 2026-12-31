"""
Statements, declarations and modules.
"""

from .lexer import EOF, NAME, PUNCT, STRING

DECLARATION_KINDS = ('var', 'let', 'const')
NOT_USING_NAMES = ('in', 'of', 'instanceof')


class StatementParser(object):
    """
    Reads statements into ESTree nodes.
    """

    def parse_program(self):
        """
        Read a whole source text.

        Returns:
            dict: A Program node; `trailing` holds comments after the last statement.
        """
        body = self.parse_statement_list(True)
        if self.tok.type != EOF:
            self.error()
        program = {'type': 'Program', 'body': body}
        trailing = self.take_comments(self.tok)
        if trailing:
            program['trailing'] = trailing
        return program

    def parse_statement_list(self, directives):
        """
        Read statements up to `}` or the end of input.

        Args:
            directives (bool): Whether leading string statements are directives.

        Returns:
            list: Statement nodes.
        """
        body = []
        while True:
            token = self.tok
            if token.type == EOF or (token.type is PUNCT and token.value == '}'):
                return body
            statement = self.parse_statement()
            if directives:
                expression = statement.get('expression') if statement['type'] == 'ExpressionStatement' else None
                if expression is not None and expression['type'] == 'Literal' and expression['kind'] == 'string' and \
                        self.source[token.start] in '"\'' and self.source.startswith(expression['raw'], token.start):
                    statement['directive'] = expression['raw']
                else:
                    directives = False
            body.append(statement)

    def parse_statement(self):
        """
        Read one statement with the comments before it.

        Returns:
            dict: The node.
        """
        token = self.tok
        comments = self.take_comments(token) if self.comment_index < len(self.lexer.comments) else None
        statement = self.parse_statement_body()
        if comments:
            statement['comments'] = comments
        return statement

    def parse_statement_body(self):
        """
        Read one statement.

        Returns:
            dict: The node.
        """
        token = self.tok
        kind = token.type
        if kind is NAME:
            handler = self.STATEMENT_NAMES.get(token.value)
            if handler is not None:
                node = handler(self)
                if node is not None:
                    return node
        elif kind is PUNCT:
            if token.value == '{':
                return self.parse_block()
            if token.value == ';':
                self.advance()
                return {'type': 'EmptyStatement'}
        expression = self.parse_expression()
        if expression['type'] == 'Identifier' and self.at(':') and kind is NAME:
            self.advance()
            return {'type': 'LabeledStatement', 'label': expression['name'], 'body': self.parse_statement()}
        self.semicolon()
        return {'type': 'ExpressionStatement', 'expression': expression}

    def parse_block(self):
        """
        Read a block statement.

        Returns:
            dict: A BlockStatement node.
        """
        self.expect('{')
        body = self.parse_statement_list(False)
        inner = self.take_comments(self.tok)
        self.expect('}')
        block = {'type': 'BlockStatement', 'body': body}
        if inner:
            block['inner'] = inner
        return block

    def parse_var_statement(self):
        """
        Read a variable declaration statement, or nothing when `let` is a plain name.

        Returns:
            dict: A VariableDeclaration node, or None.
        """
        if self.at_name('let'):
            following = self.peek()
            if not (following.type is NAME or (following.type is PUNCT and following.value in ('[', '{'))):
                return None
        declaration = self.parse_declaration(False)
        self.semicolon()
        return declaration

    def parse_declaration(self, no_in):
        """
        Read `var`, `let`, `const`, `using` or `await using` and its declarators, without the semicolon.

        Args:
            no_in (bool): Whether `in` is not an operator in initialisers.

        Returns:
            dict: A VariableDeclaration node.
        """
        kind = self.advance().value
        if kind == 'await':
            self.advance()
            kind = 'await using'
        declarations = []
        while True:
            target = self.parse_binding()
            init = None
            if self.eat('='):
                init = self.parse_assign(no_in)
            declarations.append({'type': 'VariableDeclarator', 'id': target, 'init': init})
            if not self.eat(','):
                break
        return {'type': 'VariableDeclaration', 'kind': kind, 'declarations': declarations}

    def parse_using_statement(self):
        """
        Read a `using` or `await using` declaration, or nothing when the word starts an expression.

        Returns:
            dict: A VariableDeclaration node, or None.
        """
        if not self.using_declares():
            return None
        declaration = self.parse_declaration(False)
        self.semicolon()
        return declaration

    def using_declares(self):
        """
        Whether the current `using` or `await using` starts a declaration.

        A declaration needs a plain name after the word, on the same line.

        Returns:
            bool: True for a declaration.
        """
        state = self.lexer.save()
        try:
            following = self.lexer.next()
            if self.tok.value == 'await':
                if following.type is not NAME or following.value != 'using' or following.newline:
                    return False
                following = self.lexer.next()
            return following.type is NAME and not following.newline and following.value not in NOT_USING_NAMES
        finally:
            self.lexer.restore(state)

    def parse_function_statement(self):
        """
        Read a function declaration.

        Returns:
            dict: A FunctionDeclaration node.
        """
        return self.parse_function(False, False)

    def parse_async_statement(self):
        """
        Read an async function declaration, or nothing when `async` starts an expression.

        Returns:
            dict: A FunctionDeclaration node, or None.
        """
        following = self.peek()
        if following.type is NAME and following.value == 'function' and not following.newline:
            self.advance()
            return self.parse_function(True, False)
        return None

    def parse_class_statement(self):
        """
        Read a class declaration.

        Returns:
            dict: A ClassDeclaration node.
        """
        return self.parse_class(False)

    def parse_if(self):
        """
        Read an if statement.

        Returns:
            dict: An IfStatement node.
        """
        self.advance()
        self.expect('(')
        test = self.parse_expression()
        self.expect(')')
        consequent = self.parse_statement()
        alternate = None
        if self.at_name('else'):
            self.advance()
            alternate = self.parse_statement()
        return {'type': 'IfStatement', 'test': test, 'consequent': consequent, 'alternate': alternate}

    def parse_for(self):
        """
        Read a for, for-in, for-of or for-await-of statement.

        Returns:
            dict: The node.
        """
        self.advance()
        is_await = False
        if self.at_name('await'):
            self.advance()
            is_await = True
        self.expect('(')
        init = None
        if self.at(';'):
            pass
        elif self.tok.type is NAME and self.tok.value in DECLARATION_KINDS and (
                self.tok.value != 'let' or self.let_declares()):
            init = self.parse_declaration(True)
        elif self.tok.type is NAME and self.tok.value in ('using', 'await') and self.using_declares():
            init = self.parse_declaration(True)
        else:
            init = self.parse_expression(True)
        if init is not None and (self.at_name('of') or self.at_name('in')):
            operator = self.advance().value
            if init['type'] != 'VariableDeclaration':
                init = self.to_pattern(init)
            right = self.parse_assign() if operator == 'of' else self.parse_expression()
            self.expect(')')
            body = self.parse_statement()
            if operator == 'of':
                return {'type': 'ForOfStatement', 'left': init, 'right': right, 'body': body, 'await': is_await}
            return {'type': 'ForInStatement', 'left': init, 'right': right, 'body': body}
        self.expect(';')
        test = None if self.at(';') else self.parse_expression()
        self.expect(';')
        update = None if self.at(')') else self.parse_expression()
        self.expect(')')
        body = self.parse_statement()
        return {'type': 'ForStatement', 'init': init, 'test': test, 'update': update, 'body': body}

    def let_declares(self):
        """
        Whether the current `let` starts a declaration.

        Returns:
            bool: True when a name or pattern follows.
        """
        following = self.peek()
        if following.type is NAME:
            return following.value not in ('in', 'of', 'instanceof')
        return following.type is PUNCT and following.value in ('[', '{')

    def parse_while(self):
        """
        Read a while statement.

        Returns:
            dict: A WhileStatement node.
        """
        self.advance()
        self.expect('(')
        test = self.parse_expression()
        self.expect(')')
        return {'type': 'WhileStatement', 'test': test, 'body': self.parse_statement()}

    def parse_do(self):
        """
        Read a do-while statement.

        Returns:
            dict: A DoWhileStatement node.
        """
        self.advance()
        body = self.parse_statement()
        self.expect_name('while')
        self.expect('(')
        test = self.parse_expression()
        self.expect(')')
        self.eat(';')
        return {'type': 'DoWhileStatement', 'body': body, 'test': test}

    def parse_return(self):
        """
        Read a return statement.

        Returns:
            dict: A ReturnStatement node.
        """
        self.advance()
        argument = None
        token = self.tok
        if not (token.newline or token.type == EOF or (token.type is PUNCT and token.value in (';', '}'))):
            argument = self.parse_expression()
        self.semicolon()
        return {'type': 'ReturnStatement', 'argument': argument}

    def parse_throw(self):
        """
        Read a throw statement.

        Returns:
            dict: A ThrowStatement node.
        """
        self.advance()
        if self.tok.newline:
            self.error('line break after throw')
        argument = self.parse_expression()
        self.semicolon()
        return {'type': 'ThrowStatement', 'argument': argument}

    def parse_jump(self):
        """
        Read a break or continue statement.

        Returns:
            dict: A BreakStatement or ContinueStatement node.
        """
        keyword = self.advance().value
        label = None
        token = self.tok
        if token.type is NAME and not token.newline and token.value not in self.STATEMENT_NAMES:
            label = self.advance().value
        self.semicolon()
        return {'type': 'BreakStatement' if keyword == 'break' else 'ContinueStatement', 'label': label}

    def parse_try(self):
        """
        Read a try statement.

        Returns:
            dict: A TryStatement node.
        """
        self.advance()
        block = self.parse_block()
        param = None
        handler = None
        finalizer = None
        if self.at_name('catch'):
            self.advance()
            if self.eat('('):
                param = self.parse_binding()
                self.expect(')')
            handler = self.parse_block()
        if self.at_name('finally'):
            self.advance()
            finalizer = self.parse_block()
        if handler is None and finalizer is None:
            self.error('try without catch or finally')
        return {'type': 'TryStatement', 'block': block, 'param': param, 'handler': handler, 'finalizer': finalizer}

    def parse_switch(self):
        """
        Read a switch statement.

        Returns:
            dict: A SwitchStatement node.
        """
        self.advance()
        self.expect('(')
        discriminant = self.parse_expression()
        self.expect(')')
        self.expect('{')
        cases = []
        while not self.at('}'):
            comments = self.take_comments(self.tok)
            if self.at_name('case'):
                self.advance()
                test = self.parse_expression()
            else:
                self.expect_name('default')
                test = None
            self.expect(':')
            consequent = []
            while not (self.at('}') or self.at_name('case') or self.at_name('default')):
                consequent.append(self.parse_statement())
            case = {'type': 'SwitchCase', 'test': test, 'consequent': consequent}
            if comments:
                case['comments'] = comments
            cases.append(case)
        self.expect('}')
        return {'type': 'SwitchStatement', 'discriminant': discriminant, 'cases': cases}

    def parse_with(self):
        """
        Read a with statement.

        Returns:
            dict: A WithStatement node.
        """
        self.advance()
        self.expect('(')
        target = self.parse_expression()
        self.expect(')')
        return {'type': 'WithStatement', 'object': target, 'body': self.parse_statement()}

    def parse_debugger(self):
        """
        Read a debugger statement.

        Returns:
            dict: A DebuggerStatement node.
        """
        self.advance()
        self.semicolon()
        return {'type': 'DebuggerStatement'}

    def parse_import(self):
        """
        Read an import declaration, or nothing when `import` starts an expression.

        Returns:
            dict: An ImportDeclaration node, or None.
        """
        following = self.peek()
        if following.type is PUNCT and following.value in ('(', '.'):
            return None
        self.advance()
        specifiers = []
        if self.tok.type is STRING:
            source = self.parse_primary()
        else:
            if self.tok.type is NAME and not self.at_name('from'):
                specifiers.append({'type': 'ImportDefaultSpecifier', 'local': self.binding_name()})
                self.eat(',')
            elif self.at_name('from') and self.peek().type is NAME:
                specifiers.append({'type': 'ImportDefaultSpecifier', 'local': self.binding_name()})
                self.eat(',')
            if self.at('*'):
                self.advance()
                self.expect_name('as')
                specifiers.append({'type': 'ImportNamespaceSpecifier', 'local': self.binding_name()})
            elif self.at('{'):
                self.advance()
                while not self.at('}'):
                    imported = self.module_name()
                    if self.at_name('as'):
                        self.advance()
                        local = self.binding_name()
                    else:
                        local = {'type': 'Identifier', 'name': imported['name']}
                        self.bindings.add(imported['name'])
                    specifiers.append({'type': 'ImportSpecifier', 'imported': imported, 'local': local})
                    if not self.eat(','):
                        break
                self.expect('}')
            self.expect_name('from')
            source = self.parse_primary()
        attributes = self.parse_import_attributes()
        self.semicolon()
        return {'type': 'ImportDeclaration', 'specifiers': specifiers, 'source': source, 'attributes': attributes}

    def parse_import_attributes(self):
        """
        Read `with { type: "json" }` after a module source.

        Returns:
            dict: An ObjectExpression node, or None.
        """
        if (self.at_name('with') or self.at_name('assert')) and not self.tok.newline:
            keyword = self.advance().value
            attributes = self.parse_object()
            attributes['keyword'] = keyword
            return attributes
        return None

    def module_name(self):
        """
        Read an exported or imported name, which may be a string.

        Returns:
            dict: An Identifier or string Literal node.
        """
        token = self.tok
        if token.type is STRING:
            self.advance()
            return {'type': 'Literal', 'kind': 'string', 'value': token.value, 'raw': token.raw}
        return {'type': 'Identifier', 'name': self.identifier_name()}

    def parse_export(self):
        """
        Read an export declaration.

        Returns:
            dict: An Export*Declaration node.
        """
        self.advance()
        if self.at('*'):
            self.advance()
            exported = None
            if self.at_name('as'):
                self.advance()
                exported = self.module_name()
            self.expect_name('from')
            source = self.parse_primary()
            attributes = self.parse_import_attributes()
            self.semicolon()
            return {'type': 'ExportAllDeclaration', 'exported': exported, 'source': source, 'attributes': attributes}
        if self.at_name('default'):
            self.advance()
            if self.at_name('function'):
                declaration = self.parse_function(False, True)
                declaration['type'] = 'FunctionDeclaration'
            elif self.at_name('async') and self.peek().value == 'function':
                self.advance()
                declaration = self.parse_function(True, True)
                declaration['type'] = 'FunctionDeclaration'
            elif self.at_name('class'):
                declaration = self.parse_class(True)
                declaration['type'] = 'ClassDeclaration'
            else:
                declaration = self.parse_assign()
                self.semicolon()
            return {'type': 'ExportDefaultDeclaration', 'declaration': declaration}
        if self.at('{'):
            self.advance()
            specifiers = []
            while not self.at('}'):
                local = self.module_name()
                exported = local
                if self.at_name('as'):
                    self.advance()
                    exported = self.module_name()
                specifiers.append({'type': 'ExportSpecifier', 'local': local, 'exported': exported})
                if not self.eat(','):
                    break
            self.expect('}')
            source = None
            attributes = None
            if self.at_name('from'):
                self.advance()
                source = self.parse_primary()
                attributes = self.parse_import_attributes()
            self.semicolon()
            return {'type': 'ExportNamedDeclaration', 'declaration': None, 'specifiers': specifiers,
                    'source': source, 'attributes': attributes}
        declaration = self.parse_statement_body()
        return {'type': 'ExportNamedDeclaration', 'declaration': declaration, 'specifiers': [], 'source': None,
                'attributes': None}

    STATEMENT_NAMES = {
        'var': parse_var_statement,
        'let': parse_var_statement,
        'const': parse_var_statement,
        'using': parse_using_statement,
        'await': parse_using_statement,
        'function': parse_function_statement,
        'async': parse_async_statement,
        'class': parse_class_statement,
        'if': parse_if,
        'for': parse_for,
        'while': parse_while,
        'do': parse_do,
        'return': parse_return,
        'throw': parse_throw,
        'break': parse_jump,
        'continue': parse_jump,
        'try': parse_try,
        'switch': parse_switch,
        'with': parse_with,
        'debugger': parse_debugger,
        'import': parse_import,
        'export': parse_export,
    }
