"""
Tokens of JavaScript source.

The lexer reads one token at a time when the parser asks for it. Whether a
`/` starts a regular expression and where a template literal continues after
`}` depend on the grammar, so the parser asks for those explicitly with
`regex()` and `template_continue()` instead of the lexer guessing.

Comments are kept in `comments` as (start, end, text) in source order, and
each token records whether a line break came before it, which is what
automatic semicolon insertion and the restricted productions look at.
"""

import re

from .errors import ParseError

NAME = 'name'
NUMBER = 'number'
STRING = 'string'
TEMPLATE = 'template'
REGEX = 'regex'
PUNCT = 'punct'
PRIVATE = 'private'
EOF = 'eof'

COMMENT = re.compile(r'//[^\n\r\u2028\u2029]*|/\*[\s\S]*?\*/')
LINE_BREAK = re.compile(r'[\n\r\u2028\u2029]')
HASHBANG = re.compile(r'#![^\n\r\u2028\u2029]*')
TOKEN = re.compile(r'''
    (?P<trivia>(?:[\s\ufeff]+|//[^\n\r\u2028\u2029]*|/\*[\s\S]*?\*/)*)
    (?:(?P<name>(?:[^\W\d]|[$\u1885\u1886\u2118\u212e\u309b\u309c])[\w$\u200c\u200d\u00b7\u0387\u1369-\u1371\u19da\u1885\u1886\u2118\u212e\u309b\u309c]*)
  | (?P<number>(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+
      |(?:[0-9][0-9_]*\.?[0-9_]*|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9][0-9_]*)?)n?)
  | (?P<string>"(?:[^"\\\n\r]|\\(?:\r\n|[\s\S]))*"|'(?:[^'\\\n\r]|\\(?:\r\n|[\s\S]))*')
  | (?P<template>`)
  | (?P<private>\#(?:[^\W\d]|[$\u1885\u1886\u2118\u212e\u309b\u309c])[\w$\u200c\u200d\u00b7\u0387\u1369-\u1371\u19da\u1885\u1886\u2118\u212e\u309b\u309c]*)
  | (?P<punct>>>>=|\.\.\.|===|!==|\*\*=|<<=|>>=|>>>|&&=|\|\|=|\?\?=|=>|==|!=|<=|>=|&&|\|\||\?\?
      |\?\.(?![0-9])|\+\+|--|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<|>>|\*\*|[{}()\[\];,<>+\-*/%&|^!~?:=.@]))?
''', re.X)
TEMPLATE_PART = re.compile(r'(?:[^`\\$]|\\[\s\S]|\$(?!\{))*')
REGEX_BODY = re.compile(r'/(?:[^\\/\[\n\r\u2028\u2029]|\\[^\n\r\u2028\u2029]|\[(?:[^\]\\\n\r\u2028\u2029]|\\[^\n\r\u2028\u2029])*\])+/[\w$]*')
ESCAPE = re.compile(r'\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|[0-7]{1,3}|\r\n|[\s\S])')
NAME_ESCAPE = re.compile(r'(?:[^\W\d]|[$\u1885\u1886\u2118\u212e\u309b\u309c]|\\u[0-9a-fA-F]{4}|\\u\{[0-9a-fA-F]+\})(?:[\w$\u200c\u200d\u00b7\u0387\u1369-\u1371\u19da\u1885\u1886\u2118\u212e\u309b\u309c]|\\u[0-9a-fA-F]{4}|\\u\{[0-9a-fA-F]+\})*')
SURROGATE_PAIR = re.compile('[\ud800-\udbff][\udc00-\udfff]')
SIMPLE_ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f', 'v': '\x0b', '\n': '', '\r': '',
                  '\r\n': '', '\u2028': '', '\u2029': ''}


class Token(object):
    """
    One token.
    """

    __slots__ = ('type', 'value', 'start', 'end', 'newline', 'raw')

    def __init__(self, kind, value, start, end, newline, raw=None):
        """
        Hold a token.

        Args:
            kind (str): One of the token type names of this module.
            value (object): Name, punctuator, cooked string, or (cooked, raw, tail) for template parts.
            start (int): Index of its first character.
            end (int): Index after its last character.
            newline (bool): Whether a line break came before it.
            raw (str|None): Source text of literals.
        """
        self.type = kind
        self.value = value
        self.start = start
        self.end = end
        self.newline = newline
        self.raw = raw


def join_surrogates(text):
    """
    Combine UTF-16 surrogate pairs into single characters.

    Args:
        text (str): Text that may hold pairs from `\\u` escapes.

    Returns:
        str: The text with each pair replaced by its character; lone halves stay.
    """
    if not SURROGATE_PAIR.search(text):
        return text
    return SURROGATE_PAIR.sub(
        lambda found: chr(0x10000 + ((ord(found.group(0)[0]) - 0xD800) << 10) + (ord(found.group(0)[1]) - 0xDC00)),
        text)


def cook(raw):
    """
    The value of a string or template body with its escapes applied.

    Args:
        raw (str): Body text without the quotes.

    Returns:
        str: The value, or None when an escape is invalid, which templates allow when tagged.
    """
    if '\\' not in raw:
        return raw
    invalid = []

    def replace(found):
        """
        Value of one escape.

        Args:
            found (Match): The escape.

        Returns:
            str: Its value.
        """
        body = found.group(1)
        first = body[0]
        if first == 'u':
            code = int(body[2:-1] if body[1] == '{' else body[1:], 16)
            if code > 0x10FFFF:
                invalid.append(body)
                return ''
            return chr(code)
        if first == 'x' and len(body) == 3:
            return chr(int(body[1:], 16))
        if first in '01234567':
            if int(body, 8) > 0xFF:
                return chr(int(body[:2], 8)) + body[2]
            return chr(int(body, 8))
        if first in 'ux':
            invalid.append(body)
            return ''
        return SIMPLE_ESCAPES.get(body, body)

    value = ESCAPE.sub(replace, raw)
    if invalid:
        return None
    return join_surrogates(value)


def number_value(raw):
    """
    Numeric value of a number literal.

    Args:
        raw (str): Literal text.

    Returns:
        object: int or float, or None for BigInt literals.
    """
    text = raw.replace('_', '')
    if text.endswith('n'):
        return None
    lower = text[:2].lower()
    if lower == '0x':
        return int(text[2:], 16)
    if lower == '0o':
        return int(text[2:], 8)
    if lower == '0b':
        return int(text[2:], 2)
    if len(text) > 1 and text[0] == '0' and text.isdigit():
        return int(text, 8) if all(digit in '01234567' for digit in text) else int(text)
    if text.isdigit():
        return int(text)
    value = float(text)
    if value.is_integer() and abs(value) < 2 ** 53:
        return int(value)
    return value


class Lexer(object):
    """
    Reads tokens from source text on demand.
    """

    def __init__(self, source):
        """
        Start at the beginning of the source.

        Args:
            source (str): JavaScript text.
        """
        self.source = source
        self.length = len(source)
        self.comments = []
        self.pos = 0
        hashbang = HASHBANG.match(source)
        if hashbang:
            self.comments.append((0, hashbang.end(), '//' + hashbang.group(0)[2:]))
            self.pos = hashbang.end()

    def error(self, message, position):
        """
        Raise a parse error.

        Args:
            message (str): What went wrong.
            position (int): Where.

        Raises:
            ParseError: Always.
        """
        raise ParseError(message, position)

    def record_comments(self, text, start):
        """
        Record the comments in a run of white space and comments.

        Args:
            text (str): The run.
            start (int): Index where it starts.
        """
        for comment in COMMENT.finditer(text):
            self.comments.append((start + comment.start(), start + comment.end(), comment.group(0)))

    def next(self):
        """
        Read the next token.

        Returns:
            Token: The token.
        """
        found = TOKEN.match(self.source, self.pos)
        trivia_end = found.end('trivia')
        newline = False
        if trivia_end > self.pos:
            trivia = found.group('trivia')
            if '/' in trivia:
                self.record_comments(trivia, self.pos)
            newline = LINE_BREAK.search(trivia) is not None
        start = trivia_end
        self.pos = start
        kind = found.lastgroup
        if kind == 'trivia' or kind is None:
            if start >= self.length:
                return Token(EOF, None, start, start, True)
            if self.source.startswith('/*', start):
                self.error('unterminated comment', start)
            return self.unusual(start, newline)
        end = found.end()
        self.pos = end
        text = found.group(kind)
        if kind == 'name':
            if end < self.length and self.source[end] == '\\':
                return self.escaped_name(start, newline)
            return Token(NAME, text, start, end, newline)
        if kind == 'punct':
            return Token(PUNCT, text, start, end, newline)
        if kind == 'string':
            value = cook(text[1:-1])
            if value is None:
                self.error('invalid escape in string', start)
            return Token(STRING, value, start, end, newline, text)
        if kind == 'number':
            if end < self.length and (self.source[end].isalnum() or self.source[end] in '_$'):
                self.error('identifier directly after number', end)
            return Token(NUMBER, number_value(text), start, end, newline, text)
        if kind == 'template':
            return self.template_part(start + 1, start, newline)
        return Token(PRIVATE, text[1:], start, end, newline)

    def unusual(self, start, newline):
        """
        Read a token the main pattern does not cover: escaped names and odd characters.

        Args:
            start (int): Where it starts.
            newline (bool): Whether a line break came before it.

        Returns:
            Token: The token.
        """
        character = self.source[start]
        if character == '\\':
            return self.escaped_name(start, newline)
        if character == '#' and start + 1 < self.length and self.source[start + 1] == '\\':
            token = self.escaped_name(start + 1, newline)
            return Token(PRIVATE, token.value, start, token.end, newline)
        self.error('unexpected character {!r}'.format(character), start)

    def escaped_name(self, start, newline):
        """
        Read a name that holds `\\u` escapes.

        Args:
            start (int): Where the name starts.
            newline (bool): Whether a line break came before it.

        Returns:
            Token: The name token, with `raw` set to its source text.
        """
        found = NAME_ESCAPE.match(self.source, start)
        if found is None:
            self.error('invalid identifier', start)
        self.pos = found.end()
        value = cook(found.group(0))
        if value is None or not (value.isidentifier() or value.replace('$', '_').isidentifier()):
            self.error('invalid identifier', start)
        return Token(NAME, value, start, found.end(), newline, found.group(0))

    def template_part(self, position, start, newline):
        """
        Read template text up to `${` or the closing backtick.

        Args:
            position (int): Index after the backtick or `}` that opens the part.
            start (int): Index the token starts at.
            newline (bool): Whether a line break came before it.

        Returns:
            Token: A template token whose value is (cooked, raw, tail).
        """
        found = TEMPLATE_PART.match(self.source, position)
        end = found.end()
        if end >= self.length:
            self.error('unterminated template', start)
        raw = found.group(0)
        if self.source[end] == '`':
            self.pos = end + 1
            tail = True
        else:
            self.pos = end + 2
            tail = False
        cooked = cook(raw.replace('\r\n', '\n').replace('\r', '\n'))
        return Token(TEMPLATE, (cooked, raw, tail), start, self.pos, newline)

    def template_continue(self, brace):
        """
        Read the template part that follows the `}` closing an interpolation.

        Args:
            brace (Token): The `}` token.

        Returns:
            Token: The template part.
        """
        return self.template_part(brace.start + 1, brace.start, brace.newline)

    def regex(self, slash):
        """
        Read a regular expression literal from a `/` or `/=` token.

        Args:
            slash (Token): The token the parser saw where an expression starts.

        Returns:
            Token: A regex token whose value is its source text.
        """
        found = REGEX_BODY.match(self.source, slash.start)
        if found is None:
            self.error('unterminated regular expression', slash.start)
        self.pos = found.end()
        return Token(REGEX, found.group(0), slash.start, found.end(), slash.newline, found.group(0))

    def save(self):
        """
        Remember the read position.

        Returns:
            tuple: State for `restore`.
        """
        return self.pos, len(self.comments)

    def restore(self, state):
        """
        Return to a remembered read position.

        Args:
            state (tuple): Value from `save`.
        """
        self.pos = state[0]
        del self.comments[state[1]:]
