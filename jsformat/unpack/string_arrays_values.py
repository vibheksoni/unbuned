"""
Static values of the small expressions string array calls are made of.

Call arguments are literals, arithmetic on literals, parameters of a wrapper
function, or properties of a constant object table (the obfuscator's calls
transform). The rotation check adds `parseInt(call)`. Anything else is
unknown, and the call that needs it is left alone.
"""

import math

from .string_arrays_codecs import NAN, js_parse_int, to_js_string, to_number


class Unknown(Exception):
    """
    Raised when an expression has no static value.
    """


UNDEFINED = object()


def js_add(left, right):
    """
    JavaScript `+` on strings and numbers.

    Args:
        left (object): Left value.
        right (object): Right value.

    Returns:
        object: The sum or concatenation.

    Raises:
        Unknown: When a value cannot be converted.
    """
    if left.__class__ is str or right.__class__ is str:
        left_text = to_js_string(left)
        right_text = to_js_string(right)
        if left_text is None or right_text is None:
            raise Unknown()
        return left_text + right_text
    return to_number(left) + to_number(right)


def js_divide(left, right):
    """
    JavaScript `/` on numbers.

    Args:
        left (float): Dividend.
        right (float): Divisor.

    Returns:
        float: The quotient, with JavaScript's results for division by zero.
    """
    if right == 0:
        if left != left or left == 0:
            return NAN
        negative = (left < 0) != (math.copysign(1.0, right) < 0)
        return -math.inf if negative else math.inf
    return left / right


def js_remainder(left, right):
    """
    JavaScript `%` on numbers.

    Args:
        left (float): Dividend.
        right (float): Divisor.

    Returns:
        float: The remainder, with the sign of the dividend.
    """
    if right == 0 or left != left or right != right or math.isinf(left):
        return NAN
    if math.isinf(right):
        return left
    return math.fmod(left, right)


class Evaluator(object):
    """
    Computes static values of expressions.
    """

    def __init__(self, analysis, tables, call_value=None):
        """
        Set up an evaluator.

        Args:
            analysis (Analysis): Scope analysis of the program.
            tables (dict): Constant object tables by binding: dict of property name to literal node.
            call_value (callable|None): Value of a call node in an environment, for `parseInt(call)`.
        """
        self.analysis = analysis
        self.tables = tables
        self.call_value = call_value

    def value(self, node, env):
        """
        Static value of an expression.

        Args:
            node (dict): The expression.
            env (dict): Values of wrapper parameters by binding.

        Returns:
            object: A str, a float, or UNDEFINED.

        Raises:
            Unknown: When it has none.
        """
        kind = node['type']
        if kind == 'Literal':
            if node['kind'] == 'number':
                return float(node['value'])
            if node['kind'] == 'string':
                return node['value']
            raise Unknown()
        if kind == 'Identifier':
            binding = self.analysis.binding_of(node)
            if binding is not None and binding in env:
                return env[binding]
            raise Unknown()
        if kind == 'UnaryExpression':
            argument = self.value(node['argument'], env)
            operator = node['operator']
            if operator == '-':
                return -to_number(argument)
            if operator == '+':
                return to_number(argument)
            raise Unknown()
        if kind == 'BinaryExpression':
            operator = node['operator']
            left = self.value(node['left'], env)
            right = self.value(node['right'], env)
            if operator == '+':
                return js_add(left, right)
            left_number = to_number(left)
            right_number = to_number(right)
            if operator == '-':
                return left_number - right_number
            if operator == '*':
                return left_number * right_number
            if operator == '/':
                return js_divide(left_number, right_number)
            if operator == '%':
                return js_remainder(left_number, right_number)
            raise Unknown()
        if kind == 'MemberExpression':
            return self.member(node)
        if kind == 'CallExpression':
            return self.call(node, env)
        raise Unknown()

    def member(self, node):
        """
        Value of a property of a constant object table.

        Args:
            node (dict): The MemberExpression node.

        Returns:
            object: The property's value.

        Raises:
            Unknown: When the object is not a known table or lacks the property.
        """
        target = node['object']
        if target['type'] != 'Identifier':
            raise Unknown()
        binding = self.analysis.binding_of(target)
        table = self.tables.get(binding)
        if table is None:
            raise Unknown()
        prop = node['property']
        if node['computed']:
            if prop['type'] != 'Literal' or prop['kind'] != 'string':
                raise Unknown()
            name = prop['value']
        elif prop['type'] == 'Identifier':
            name = prop['name']
        else:
            raise Unknown()
        if name not in table:
            raise Unknown()
        return self.value(table[name], {})

    def call(self, node, env):
        """
        Value of `parseInt(x)` or of a string array call.

        Args:
            node (dict): The CallExpression node.
            env (dict): Values of wrapper parameters by binding.

        Returns:
            object: The value.

        Raises:
            Unknown: When the call has no static value.
        """
        callee = node['callee']
        if callee['type'] == 'Identifier' and callee['name'] == 'parseInt' and \
                self.analysis.binding_of(callee) is None and len(node['arguments']) == 1:
            return js_parse_int(self.value(node['arguments'][0], env))
        if self.call_value is None:
            raise Unknown()
        result = self.call_value(node, env)
        if result is None:
            raise Unknown()
        return result
