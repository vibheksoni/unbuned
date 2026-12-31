"""
Fold constant expressions into the literals they always equal.

Always folded, because the result reads better and means the same:
concatenations of string constants (`(x + "a") + "b"` too, which is
`x + "ab"`), `String.fromCharCode` of numbers, `atob`, `unescape` and
`decodeURI*` of strings, reversed split strings, and `![]` and `!![]`.

Only folded in obfuscated code, where hex numbers and arithmetic are noise
added by the obfuscator: integer arithmetic on number literals, and hex
numbers written in decimal.
"""

from ..nodes import child_fields
from .constants import fold_number, number_node, string_node

ARITHMETIC = frozenset(('+', '-', '*', '/', '%'))


def number_of(node):
    """
    The value of a number literal or a negated one.

    Args:
        node (dict): The expression.

    Returns:
        object: int or float, or None.
    """
    if node['type'] == 'Literal' and node['kind'] == 'number':
        return node['value']
    if node['type'] == 'UnaryExpression' and node['operator'] == '-':
        inner = node['argument']
        if inner['type'] == 'Literal' and inner['kind'] == 'number':
            return -inner['value']
    return None


class Folder(object):
    """
    Folds the constant expressions of one program.
    """

    def __init__(self, constants, obfuscated):
        """
        Set up a fold.

        Args:
            constants (Constants): Constant evaluator.
            obfuscated (bool): Whether to fold arithmetic and rewrite hex numbers too.
        """
        self.constants = constants
        self.obfuscated = obfuscated
        self.changes = 0

    def run(self, node):
        """
        Fold a tree.

        Args:
            node (dict): The root node, changed in place.

        Returns:
            int: Number of folds made.
        """
        self.visit(node)
        return self.changes

    def visit(self, node):
        """
        Fold the children of a node, then the node.

        Args:
            node (dict): The node.

        Returns:
            dict: The node or the literal replacing it.
        """
        for field in child_fields(node):
            value = node[field]
            if value is None:
                continue
            if value.__class__ is list:
                node[field] = [None if item is None else self.visit(item) for item in value]
            else:
                node[field] = self.visit(value)
        return self.fold(node)

    def fold(self, node):
        """
        Fold one node whose children are folded.

        Args:
            node (dict): The node.

        Returns:
            dict: The node or its replacement.
        """
        kind = node['type']
        if kind == 'Literal':
            if self.obfuscated and node['kind'] == 'number' and node['raw'] and node['raw'][:2].lower() == '0x':
                node['raw'] = None
            return node
        if kind == 'BinaryExpression' and node['operator'] in ARITHMETIC:
            return self.fold_binary(node)
        if kind == 'CallExpression':
            text = self.constants.call(node)
            if text is not None:
                self.changes += 1
                return string_node(text)
            return node
        if kind == 'UnaryExpression' and node['operator'] == '!':
            argument = node['argument']
            if argument['type'] == 'ArrayExpression' and not argument['elements']:
                self.changes += 1
                return {'type': 'Literal', 'kind': 'boolean', 'value': False, 'raw': 'false'}
            if argument['type'] == 'Literal' and argument['kind'] == 'boolean':
                self.changes += 1
                value = not argument['value']
                return {'type': 'Literal', 'kind': 'boolean', 'value': value, 'raw': 'true' if value else 'false'}
        return node

    def fold_binary(self, node):
        """
        Fold string concatenation and, in obfuscated code, integer arithmetic.

        Args:
            node (dict): The BinaryExpression node.

        Returns:
            dict: The node or its replacement.
        """
        operator = node['operator']
        left = node['left']
        right = node['right']
        if operator == '+':
            right_text = self.constants.string(right)
            if right_text is not None and right['type'] == 'Literal':
                left_text = self.constants.string(left)
                if left_text is not None and left['type'] == 'Literal':
                    self.changes += 1
                    return string_node(left_text + right_text)
                if left['type'] == 'BinaryExpression' and left['operator'] == '+':
                    inner = left['right']
                    if inner['type'] == 'Literal' and inner['kind'] == 'string':
                        self.changes += 1
                        node['left'] = left['left']
                        node['right'] = string_node(inner['value'] + right_text)
                        return node
        if self.obfuscated:
            left_value = number_of(left)
            right_value = number_of(right)
            if left_value is not None and right_value is not None:
                result = fold_number(operator, left_value, right_value)
                if result is not None:
                    self.changes += 1
                    return number_node(result)
        return node
