"""
Build expressions from the call templates of stub signatures.

A template is a tiny JavaScript expression with placeholders, such as
`{this}.{name}({arguments})` or `new {callee}({arguments})`. It is parsed as
an optional `new`, a primary and a chain of member reads and calls; each
placeholder is filled from a dictionary of values, and `{arguments}` expands
to the whole argument list.
"""

import re

from .ir import Call, Member, Name, Raw

TOKEN = re.compile(r'\s*(?:(\{[a-z_]+\})|(new\b)|([A-Za-z_$][A-Za-z0-9_$]*)|(\.\.\.)|([.\[\](),]))')
BUILTIN_CLASSES = (
    'AsyncGenerator', 'ArrayBuffer', 'TypedArray', 'Generator', 'Iterator', 'Promise', 'Reflect', 'Object',
    'RegExp', 'String', 'Symbol', 'Number', 'BigInt', 'WeakMap', 'WeakSet', 'Array', 'Boolean', 'Error',
    'Function', 'JSON', 'Math', 'Date', 'Map', 'Set',
)
STATIC_CLASSES = ('JSON', 'Math', 'Reflect', 'Object', 'Number', 'Array', 'Promise', 'Symbol', 'BigInt', 'String', 'Date')


def method_name(builtin):
    """
    JavaScript method name of an engine builtin name such as `ArrayConcat`.

    Args:
        builtin (str): Engine name of the builtin.

    Returns:
        str: The method name, such as `concat`.
    """
    if not builtin:
        return builtin
    for prefix in BUILTIN_CLASSES:
        if builtin.startswith(prefix) and len(builtin) > len(prefix) and builtin[len(prefix)].isupper():
            rest = builtin[len(prefix):]
            if rest.startswith('Prototype') and len(rest) > len('Prototype'):
                rest = rest[len('Prototype'):]
            return rest[0].lower() + rest[1:]
    return builtin[0].lower() + builtin[1:]


def static_name(builtin):
    """
    Qualified name of a static builtin function such as `JSONStringify`.

    Args:
        builtin (str): Engine name of the builtin.

    Returns:
        str: The qualified name, such as `JSON.stringify`, or the method name.
    """
    for prefix in STATIC_CLASSES:
        if builtin and builtin.startswith(prefix) and len(builtin) > len(prefix) and builtin[len(prefix)].isupper():
            rest = builtin[len(prefix):]
            return '{}.{}'.format(prefix, rest[0].lower() + rest[1:])
    return method_name(builtin)


class TemplateParser(object):
    """
    Parses one template against a set of values.
    """

    def __init__(self, template, values):
        """
        Tokenize the template.

        Args:
            template (str): The template.
            values (dict): Placeholder name to a node, a str or, for `arguments`, a list of nodes.
        """
        self.tokens = []
        position = 0
        while position < len(template):
            match = TOKEN.match(template, position)
            if match is None or match.end() == position:
                raise ValueError('cannot read template {!r}'.format(template))
            self.tokens.append(next(group for group in match.groups() if group is not None))
            position = match.end()
        self.values = values
        self.position = 0

    def peek(self):
        """
        The next token.

        Returns:
            str: The token, or None at the end.
        """
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def take(self):
        """
        Consume the next token.

        Returns:
            str: The token.
        """
        token = self.tokens[self.position]
        self.position += 1
        return token

    def value(self, token):
        """
        The value a placeholder stands for.

        Args:
            token (str): A `{name}` token.

        Returns:
            object: A node, a str or a list.
        """
        return self.values.get(token[1:-1], Raw(token[1:-1], pure=True))

    def parse(self):
        """
        Parse the whole template.

        Returns:
            Node: The expression.
        """
        construct = False
        if self.peek() == 'new':
            self.take()
            construct = True
        node = self.primary()
        while self.peek() in ('.', '[', '('):
            token = self.take()
            if token == '.':
                key = self.take()
                key = self.value(key) if key.startswith('{') else key
                node = Member(node, key if isinstance(key, str) else key)
            elif token == '[':
                key = self.expression_item()
                self.take()
                node = Member(node, key)
            else:
                arguments = self.argument_list()
                if construct:
                    node = Call(node, arguments, construct=True)
                    construct = False
                else:
                    node = Call(node, arguments)
        return node

    def primary(self):
        """
        Parse a primary: a placeholder or a name.

        Returns:
            Node: The node.
        """
        token = self.take()
        if token.startswith('{'):
            value = self.value(token)
            return Name(value) if isinstance(value, str) else value
        return Name(token)

    def expression_item(self):
        """
        Parse a placeholder or name inside brackets.

        Returns:
            Node: The node.
        """
        token = self.take()
        if token.startswith('{'):
            value = self.value(token)
            return Raw(value, pure=True) if isinstance(value, str) else value
        return Name(token)

    def argument_list(self):
        """
        Parse arguments up to the closing parenthesis.

        Returns:
            list: Argument nodes.
        """
        arguments = []
        while self.peek() != ')':
            token = self.take()
            if token == ',':
                continue
            if token == '{arguments}':
                value = self.value(token)
                arguments.extend(value if isinstance(value, list) else [value])
            elif token.startswith('{'):
                value = self.value(token)
                arguments.append(Raw(value, pure=True) if isinstance(value, str) else value)
            else:
                arguments.append(Name(token))
        self.take()
        return arguments


def build(template, values):
    """
    Build the expression a template describes.

    Args:
        template (str): The template.
        values (dict): Placeholder values.

    Returns:
        Node: The expression.
    """
    return TemplateParser(template, values).parse()
