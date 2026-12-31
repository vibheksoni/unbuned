"""
Decode JSFuck without running it.

JSFuck writes any script with six characters, `[]()!+`. The text is an
expression in a tiny grammar: array literals, grouping, unary `!` and `+`,
binary `+`, member access and calls. Evaluating that grammar over the value
model in `encoders_values` gives the strings it builds, and the final
`[]["filter"]["constructor"](code)()` hands over the code it would have run.

Member access and calls bind `this` the way JavaScript does, so
`([]+[])["constructor"]["fromCharCode"](65)` and `""["italics"]()` work.
Evaluation results of bracketed groups that are primitive are cached by
their text, since the encoder repeats the same snippets for every character.
"""

import sys

from .encoders_values import (
    ARRAY, ARRAY_METHODS, BOOLEAN, BOOLEAN_METHODS, DATE, FUNCTION, GLOBALS, NUMBER, NUMBER_METHODS, OBJECT,
    REGEXP, STRING, STRING_METHODS, UNDEFINED, Executed, JSArray, JSFunction, JSObject, Unsupported, add,
    cook_literal, to_boolean, to_number, to_primitive, to_string,
)

ALPHABET = frozenset('[]()!+')
IGNORED = frozenset(' \t\r\n')
REMOVED = {ord(character): None for character in IGNORED}
REMOVED_ALL = {ord(character): None for character in ALPHABET | IGNORED}
RETURN_PREFIX = 'return'
CACHE_MINIMUM = 24
RECURSION_LIMIT = 10000
MAX_DEPTH = 1000
PRIMITIVES = (str, float, bool)
QUOTES = ('"', "'")


def is_index(key):
    """
    Whether a property key is a canonical array index.

    Args:
        key (str): The key.

    Returns:
        bool: True for `0`, `1`, `25` and the like.
    """
    return key.isdigit() and (key == '0' or key[0] != '0')


def own_property(value, key):
    """
    JavaScript property lookup on a value.

    Args:
        value (object): The object or primitive.
        key (str): The property key.

    Returns:
        object: The property value, UNDEFINED when missing.
    """
    kind = value.__class__
    if kind is str:
        if is_index(key):
            index = int(key)
            return value[index] if index < len(value) else UNDEFINED
        if key == 'length':
            return float(len(value))
        if key == 'constructor':
            return STRING
        return STRING_METHODS.get(key, UNDEFINED)
    if kind is float:
        if key == 'constructor':
            return NUMBER
        return NUMBER_METHODS.get(key, UNDEFINED)
    if kind is bool:
        if key == 'constructor':
            return BOOLEAN
        return BOOLEAN_METHODS.get(key, UNDEFINED)
    if kind is JSArray:
        if is_index(key):
            index = int(key)
            return value.items[index] if index < len(value.items) else UNDEFINED
        if key == 'length':
            return float(len(value.items))
        if key == 'constructor':
            return ARRAY
        return ARRAY_METHODS.get(key, UNDEFINED)
    if kind is JSFunction:
        if key in value.members:
            return value.members[key]
        if key == 'constructor':
            return FUNCTION
        if key == 'name':
            return value.name
        if key == 'toString':
            return TO_SOURCE
        if key == 'call':
            return CALL
        return UNDEFINED
    if kind is JSObject:
        if key == 'constructor':
            return {'date': DATE, 'regexp': REGEXP}.get(value.kind, OBJECT)
        if key == 'toString':
            return TO_SOURCE
        if value.kind == 'regexp' and key == 'source':
            return value.value[1:value.value.rindex('/')]
        return UNDEFINED
    raise Unsupported('property of undefined or null')


TO_SOURCE = JSFunction('toString', lambda this, args: to_string(this))


def call_with_this(this, args):
    """
    Function.prototype.call.

    Args:
        this (object): The function to call.
        args (list): The receiver followed by the arguments.

    Returns:
        object: The result.
    """
    receiver = args[0] if args else UNDEFINED
    return invoke(this, receiver, list(args[1:]))


CALL = JSFunction('call', call_with_this)


def string_literal_value(expression):
    """
    The value of an expression that is one string literal.

    Args:
        expression (str): The expression text.

    Returns:
        str: The string, or None when the expression is anything else.
    """
    if len(expression) < 2 or expression[0] not in QUOTES or expression[-1] != expression[0]:
        return None
    quote = expression[0]
    inner = expression[1:-1]
    index = 0
    length = len(inner)
    while index < length:
        character = inner[index]
        if character == '\\':
            index += 2
            continue
        if character == quote or character == '\n' or character == '\r':
            return None
        index += 1
    if index > length:
        return None
    return cook_literal(inner)


def run_body(body):
    """
    The result of calling a function built from source text.

    Bodies that only return a builtin, `this`, a string, a regular expression
    literal or a date are answered from the model; any other body is code the
    encoder wants to run, so it is handed back through `Executed`.

    Args:
        body (str): The function body.

    Returns:
        object: The returned value.

    Raises:
        Executed: When the body is real code.
    """
    text = body.strip()
    if text.startswith(RETURN_PREFIX):
        expression = text[len(RETURN_PREFIX):].strip().rstrip(';').strip()
        if expression in GLOBALS:
            return GLOBALS[expression]
        if expression == 'this':
            return JSObject('global', None)
        literal = string_literal_value(expression)
        if literal is not None:
            return literal
        if len(expression) >= 2 and expression[0] == '/' and expression.rfind('/') > 0:
            return JSObject('regexp', expression)
        if expression.startswith('new Date(') and expression.endswith(')'):
            inner = expression[len('new Date('):-1].strip()
            try:
                return JSObject('date', float(int(inner)))
            except ValueError:
                pass
    raise Executed(body)


def invoke(function, this, args):
    """
    Call a function value.

    Args:
        function (object): The callee.
        this (object): The receiver.
        args (list): The arguments.

    Returns:
        object: The result.
    """
    if function.__class__ is not JSFunction:
        raise Unsupported('call of a non-function')
    if function.body is not None:
        return run_body(function.body)
    if function.impl is None:
        raise Unsupported('call of ' + function.name)
    return function.impl(this, args)


class Evaluator(object):
    """
    Evaluates JSFuck text, character by character.
    """

    def __init__(self, text):
        """
        Prepare to evaluate.

        Args:
            text (str): The JSFuck text without white space or semicolons.
        """
        self.text = text
        self.length = len(text)
        self.pos = 0
        self.closers = self.match_brackets()
        self.cache = {}

    def match_brackets(self):
        """
        Find the closing bracket of every opening one.

        Returns:
            dict: Index of each `[` or `(` mapped to the index of its partner.

        Raises:
            Unsupported: When brackets do not balance or nest deeper than MAX_DEPTH.
        """
        closers = {}
        stack = []
        pairs = {']': '[', ')': '('}
        for index, character in enumerate(self.text):
            if character == '[' or character == '(':
                stack.append(index)
                if len(stack) > MAX_DEPTH:
                    raise Unsupported('nesting too deep')
            elif character == ']' or character == ')':
                if not stack or self.text[stack[-1]] != pairs[character]:
                    raise Unsupported('unbalanced brackets')
                closers[stack.pop()] = index
        if stack:
            raise Unsupported('unbalanced brackets')
        return closers

    def expect(self, character):
        """
        Move past a character that must be next.

        Args:
            character (str): The character.
        """
        if self.pos >= self.length or self.text[self.pos] != character:
            raise Unsupported('expected ' + character)
        self.pos += 1

    def expression(self):
        """
        Evaluate a `+` chain.

        Returns:
            object: The value.
        """
        value = self.unary()
        text = self.text
        while self.pos < self.length and text[self.pos] == '+':
            self.pos += 1
            value = add(value, self.unary())
        return value

    def unary(self):
        """
        Evaluate prefix `!` and `+`.

        Returns:
            object: The value.
        """
        text = self.text
        operators = []
        while self.pos < self.length and text[self.pos] in '!+':
            operators.append(text[self.pos])
            self.pos += 1
        value = self.postfix()
        for operator in reversed(operators):
            if operator == '!':
                value = not to_boolean(value)
            else:
                value = to_number(to_primitive(value))
        return value

    def group(self, opener):
        """
        Evaluate the expression inside brackets, from cache when it was seen before.

        Args:
            opener (int): Index of the opening bracket.

        Returns:
            object: The value; the position ends after the closing bracket.
        """
        closer = self.closers[opener]
        size = closer - opener
        key = None
        if size >= CACHE_MINIMUM:
            key = self.text[opener + 1:closer]
            cached = self.cache.get(key)
            if cached is not None:
                self.pos = closer + 1
                return cached[0]
        self.pos = opener + 1
        value = self.expression()
        if self.pos != closer:
            raise Unsupported('unexpected text in a group')
        self.pos = closer + 1
        if key is not None and value.__class__ in PRIMITIVES:
            self.cache[key] = (value,)
        return value

    def primary(self):
        """
        Evaluate an array literal or a parenthesised expression.

        Returns:
            object: The value.
        """
        if self.pos >= self.length:
            raise Unsupported('unexpected end')
        character = self.text[self.pos]
        if character == '[':
            if self.closers[self.pos] == self.pos + 1:
                self.pos += 2
                return JSArray([])
            return JSArray([self.group(self.pos)])
        if character == '(':
            return self.group(self.pos)
        raise Unsupported('unexpected ' + character)

    def postfix(self):
        """
        Evaluate member accesses and calls after a primary expression.

        Returns:
            object: The value.
        """
        value = self.primary()
        receiver = UNDEFINED
        text = self.text
        while self.pos < self.length:
            character = text[self.pos]
            if character == '[':
                key = to_string(to_primitive(self.group(self.pos)))
                receiver = value
                value = own_property(value, key)
            elif character == '(':
                if self.closers[self.pos] == self.pos + 1:
                    self.pos += 2
                    args = []
                else:
                    args = [self.group(self.pos)]
                value = invoke(value, receiver, args)
                receiver = UNDEFINED
            else:
                break
        return value


def is_jsfuck(text):
    """
    Whether text is written only with the JSFuck alphabet.

    Args:
        text (str): The text.

    Returns:
        bool: True when it is, checking a short prefix before the whole text.
    """
    head = text[:256]
    if not head or any(character not in ALPHABET and character not in IGNORED for character in head):
        return False
    if '[' not in head:
        return False
    return not text.translate(REMOVED_ALL)


def decode_jsfuck(text):
    """
    Decode a JSFuck script.

    Args:
        text (str): The whole script.

    Returns:
        str: The code it runs, the string it builds when it only builds one, or None when it is not JSFuck
            or uses behaviour the model does not cover.
    """
    if not is_jsfuck(text):
        return None
    compact = text.translate(REMOVED)
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, RECURSION_LIMIT))
    try:
        evaluator = Evaluator(compact)
        value = evaluator.expression()
        if evaluator.pos != evaluator.length:
            return None
    except Executed as executed:
        return executed.source
    except (Unsupported, RecursionError, KeyError, ValueError, OverflowError):
        return None
    finally:
        sys.setrecursionlimit(limit)
    if value.__class__ is str:
        return value
    if value.__class__ is JSFunction and value.body is not None:
        return value.body
    return None
