"""
Values of expressions built only from constants.

Obfuscators hide strings behind expressions that always give the same
value: concatenations of pieces, `String.fromCharCode` lists, `atob`,
`unescape` and `decodeURIComponent` of literals, and reversed strings. These
are computed here with JavaScript semantics, never by running code, and only
when the global function involved is not rebound by the program.
"""

import base64
import binascii
import re
import urllib.parse

from ..lexer import join_surrogates
from ..literals import number_text

UNESCAPE = re.compile(r'%u([0-9a-fA-F]{4})|%([0-9a-fA-F]{2})')
RESERVED_ESCAPE = re.compile(r'%(?:2[346BbCcFf]|3[AaBbDdFf]|40)')
DECODERS = frozenset(('unescape', 'decodeURIComponent', 'decodeURI', 'atob'))
MAX_CHAR_CODE = 0xFFFF
SAFE_INTEGER = 2 ** 53


def string_node(value):
    """
    Make a string Literal node.

    Args:
        value (str): The value.

    Returns:
        dict: The node.
    """
    return {'type': 'Literal', 'kind': 'string', 'value': value, 'raw': None}


def number_node(value):
    """
    Make a number Literal node, negative values as unary minus.

    Args:
        value (object): int or float.

    Returns:
        dict: The node.
    """
    if value < 0 or (value == 0 and str(value).startswith('-')):
        return {'type': 'UnaryExpression', 'operator': '-', 'argument': number_node(-value)}
    return {'type': 'Literal', 'kind': 'number', 'value': value, 'raw': None}


def js_unescape(text):
    """
    JavaScript's `unescape`.

    Args:
        text (str): The argument.

    Returns:
        str: The result.
    """
    return join_surrogates(UNESCAPE.sub(lambda found: chr(int(found.group(1) or found.group(2), 16)), text))


def js_decode_uri(text, component):
    """
    JavaScript's `decodeURIComponent` or `decodeURI`.

    Args:
        text (str): The argument.
        component (bool): Whether reserved characters are decoded too.

    Returns:
        str: The result, or None where JavaScript would throw or `decodeURI` would keep an escape.
    """
    if re.search(r'%(?![0-9a-fA-F]{2})', text):
        return None
    if not component and RESERVED_ESCAPE.search(text):
        return None
    try:
        return urllib.parse.unquote_to_bytes(text).decode('utf-8')
    except UnicodeDecodeError:
        return None


def js_atob(text):
    """
    JavaScript's `atob`.

    Args:
        text (str): The argument.

    Returns:
        str: The result as Latin-1 characters, or None where JavaScript would throw.
    """
    cleaned = re.sub(r'[\t\n\f\r ]', '', text)
    if len(cleaned) % 4 == 1 or re.search(r'[^A-Za-z0-9+/=]', cleaned):
        return None
    cleaned = cleaned.rstrip('=')
    try:
        data = base64.b64decode(cleaned + '=' * (-len(cleaned) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None
    return data.decode('latin-1')


def to_js_string(value):
    """
    JavaScript's `String(value)` for the constant kinds handled here.

    Args:
        value (object): A str, int, float, bool or None for null.

    Returns:
        str: The text.
    """
    if isinstance(value, str):
        return value
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if value is None:
        return 'null'
    return number_text(value)


class Constants(object):
    """
    Evaluates constant expressions for one program.
    """

    def __init__(self, bindings):
        """
        Note which globals the program leaves alone.

        Args:
            bindings (set): Every name a declaration in the program binds.
        """
        self.free = {name for name in DECODERS | {'String'} if name not in bindings}

    def value(self, node):
        """
        The constant value of an expression.

        Args:
            node (dict): The expression.

        Returns:
            tuple: (True, value) for a constant, (False, None) otherwise. Values are str, int, float, bool or None.
        """
        kind = node['type']
        if kind == 'Literal':
            literal = node['kind']
            if literal in ('string', 'number', 'boolean'):
                return True, node['value']
            if literal == 'null':
                return True, None
            return False, None
        if kind == 'TemplateLiteral':
            if node['expressions'] or node['quasis'][0][0] is None:
                return False, None
            return True, node['quasis'][0][0]
        if kind == 'BinaryExpression' and node['operator'] == '+':
            known, left = self.value(node['left'])
            if not known:
                return False, None
            known, right = self.value(node['right'])
            if not known:
                return False, None
            if isinstance(left, str) or isinstance(right, str):
                return True, to_js_string(left) + to_js_string(right)
            return False, None
        if kind == 'CallExpression':
            text = self.call(node)
            if text is not None:
                return True, text
        return False, None

    def string(self, node):
        """
        The constant string value of an expression.

        Args:
            node (dict): The expression.

        Returns:
            str: The value, or None when it is not a constant string.
        """
        known, value = self.value(node)
        return value if known and isinstance(value, str) else None

    def call(self, node):
        """
        The string a call of a known decoding function returns.

        Args:
            node (dict): The CallExpression node.

        Returns:
            str: The result, or None.
        """
        if node['optional']:
            return None
        callee = node['callee']
        arguments = node['arguments']
        if callee['type'] == 'Identifier' and callee['name'] in self.free and callee['name'] in DECODERS:
            if len(arguments) != 1:
                return None
            text = self.string(arguments[0])
            if text is None:
                return None
            name = callee['name']
            if name == 'unescape':
                return js_unescape(text)
            if name == 'atob':
                return js_atob(text)
            return js_decode_uri(text, name == 'decodeURIComponent')
        if callee['type'] != 'MemberExpression' or callee['computed'] or callee['optional']:
            return None
        method = callee['property']['name']
        target = callee['object']
        if method == 'fromCharCode' and target['type'] == 'Identifier' and target['name'] == 'String' and \
                'String' in self.free:
            codes = []
            for argument in arguments:
                known, value = self.value(argument)
                if not known or isinstance(value, (str, bool)) or value is None or value != int(value):
                    return None
                codes.append(int(value) & MAX_CHAR_CODE)
            return join_surrogates(''.join(chr(code) for code in codes))
        if method == 'join' and len(arguments) == 1:
            separator = self.string(arguments[0])
            reversed_text = self.reversed_split(target)
            if separator == '' and reversed_text is not None:
                return reversed_text
        return None

    def reversed_split(self, node):
        """
        The string of `"...".split("").reverse()`.

        Args:
            node (dict): The expression before `.join("")`.

        Returns:
            str: The reversed string, or None.
        """
        if node['type'] != 'CallExpression' or node['arguments'] or node['callee']['type'] != 'MemberExpression':
            return None
        callee = node['callee']
        if callee['computed'] or callee['property']['name'] != 'reverse':
            return None
        split = callee['object']
        if split['type'] != 'CallExpression' or split['callee']['type'] != 'MemberExpression' or \
                split['callee']['computed'] or split['callee']['property']['name'] != 'split' or \
                len(split['arguments']) != 1 or self.string(split['arguments'][0]) != '':
            return None
        text = self.string(split['callee']['object'])
        if text is None or any('\ud800' <= character <= '\udfff' for character in text):
            return None
        return text[::-1]


def fold_number(operator, left, right):
    """
    Value of an arithmetic operator on two numbers, when it is exact.

    Args:
        operator (str): The operator.
        left (object): Left int or float.
        right (object): Right int or float.

    Returns:
        object: The int result, or None when it is not an exact safe integer.
    """
    if not (isinstance(left, int) and isinstance(right, int)) or isinstance(left, bool) or isinstance(right, bool):
        return None
    if operator == '+':
        result = left + right
    elif operator == '-':
        result = left - right
    elif operator == '*':
        result = left * right
    elif operator == '/':
        if right == 0 or left % right:
            return None
        result = left // right
    elif operator == '%':
        if right == 0 or left < 0 or right < 0:
            return None
        result = left % right
    else:
        return None
    if abs(result) >= SAFE_INTEGER or (result == 0 and operator in '*/' and (left < 0) != (right < 0)):
        return None
    return result
