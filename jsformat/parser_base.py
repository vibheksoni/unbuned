"""
Token handling shared by the parts of the parser.

Nodes are plain dicts in the ESTree shape, with `type` naming the node. The
parser keeps one current token, can peek one further, and attaches comments
that sit between two tokens to the statement, member or expression that
starts after them.
"""

from .errors import ParseError
from .lexer import EOF, NAME, PUNCT, Lexer

RESERVED = frozenset((
    'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger', 'default', 'delete', 'do', 'else',
    'export', 'extends', 'finally', 'for', 'function', 'if', 'import', 'in', 'instanceof', 'new', 'return',
    'super', 'switch', 'this', 'throw', 'try', 'typeof', 'var', 'void', 'while', 'with', 'null', 'true',
    'false', 'enum',
))


class ParserBase(object):
    """
    Current token, lookahead and comment attachment.
    """

    def __init__(self, source):
        """
        Start parsing a source text.

        Args:
            source (str): JavaScript text.
        """
        self.lexer = Lexer(source)
        self.source = source
        self.prev_end = 0
        self.comment_index = 0
        self.in_async = False
        self.in_generator = False
        self.function_depth = 0
        self.bindings = set()
        self.tok = self.lexer.next()

    def error(self, message=None):
        """
        Raise a parse error at the current token.

        Args:
            message (str|None): What went wrong, default names the token.

        Raises:
            ParseError: Always.
        """
        token = self.tok
        if message is None:
            message = 'unexpected {}'.format('end of input' if token.type == EOF else repr(token.value))
        raise ParseError(message, token.start)

    def advance(self):
        """
        Move to the next token.

        Returns:
            Token: The token that was current.
        """
        token = self.tok
        self.prev_end = token.end
        self.tok = self.lexer.next()
        return token

    def peek(self):
        """
        The token after the current one, without moving.

        Returns:
            Token: The next token.
        """
        state = self.lexer.save()
        token = self.lexer.next()
        self.lexer.restore(state)
        return token

    def at(self, value):
        """
        Whether the current token is a punctuator.

        Args:
            value (str): The punctuator.

        Returns:
            bool: True when it matches.
        """
        token = self.tok
        return token.type is PUNCT and token.value == value

    def at_name(self, value):
        """
        Whether the current token is a name.

        Args:
            value (str): The name.

        Returns:
            bool: True when it matches.
        """
        token = self.tok
        return token.type is NAME and token.value == value

    def eat(self, value):
        """
        Move past a punctuator when it is current.

        Args:
            value (str): The punctuator.

        Returns:
            bool: True when it was there.
        """
        token = self.tok
        if token.type is PUNCT and token.value == value:
            self.advance()
            return True
        return False

    def expect(self, value):
        """
        Move past a punctuator that must be current.

        Args:
            value (str): The punctuator.

        Raises:
            ParseError: When it is not there.
        """
        token = self.tok
        if token.type is not PUNCT or token.value != value:
            self.error('expected {!r}'.format(value))
        self.advance()

    def expect_name(self, value):
        """
        Move past a name that must be current.

        Args:
            value (str): The name.

        Raises:
            ParseError: When it is not there.
        """
        if not self.at_name(value):
            self.error('expected {!r}'.format(value))
        self.advance()

    def semicolon(self):
        """
        Move past a statement's end, inserting the semicolon where the language allows.

        Raises:
            ParseError: When no semicolon can end the statement here.
        """
        token = self.tok
        if token.type is PUNCT:
            if token.value == ';':
                self.advance()
                return
            if token.value == '}':
                return
        if token.type == EOF or token.newline:
            return
        self.error()

    def identifier_name(self):
        """
        Read any name, keywords included, as used after `.` and as property keys.

        Returns:
            str: The name.
        """
        token = self.tok
        if token.type is not NAME:
            self.error('expected a name')
        self.advance()
        return token.value

    def binding_name(self):
        """
        Read a name that a declaration binds.

        Returns:
            dict: An Identifier node.
        """
        token = self.tok
        if token.type is not NAME or token.value in RESERVED:
            self.error('expected an identifier')
        self.advance()
        self.bindings.add(token.value)
        return {'type': 'Identifier', 'name': token.value}

    def take_comments(self, before):
        """
        Comments that sit directly before a token, after the token preceding it.

        Comments further back belong inside constructs already read and are dropped.

        Args:
            before (Token): The token the comments precede.

        Returns:
            list: Comment texts, or None when there are none.
        """
        comments = self.lexer.comments
        index = self.comment_index
        count = len(comments)
        if index >= count or comments[index][0] >= before.start:
            return None
        found = []
        while index < count and comments[index][0] < before.start:
            start, end, text = comments[index]
            if start >= self.prev_end:
                found.append(text)
            index += 1
        self.comment_index = index
        return found or None

    def enter_function(self, is_async, is_generator):
        """
        Enter a function body, remembering the outer context.

        Args:
            is_async (bool): Whether the function is async.
            is_generator (bool): Whether it is a generator.

        Returns:
            tuple: State for `leave_function`.
        """
        state = (self.in_async, self.in_generator)
        self.in_async = is_async
        self.in_generator = is_generator
        self.function_depth += 1
        return state

    def leave_function(self, state):
        """
        Leave a function body.

        Args:
            state (tuple): Value from `enter_function`.
        """
        self.in_async, self.in_generator = state
        self.function_depth -= 1
