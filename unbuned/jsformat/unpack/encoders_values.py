"""
A small model of JavaScript values for evaluating encoded scripts statically.

JSFuck and its relatives build every character from coercions: `![]` is
false, `[]+[]` is an empty string, `[]["filter"]+[]` is the source text of a
native function, and `(+(11))["toString"](20)` is "b". This module gives
those values and conversions the exact results a browser engine gives, so
the encoded text can be read without running it.

Only the builtins such encoders reach are modelled. Anything else raises
`Unsupported`, and a call that would run decoded code raises `Executed`
carrying that code instead of running it.
"""

import datetime
import math
import re
from decimal import Decimal


class Unsupported(Exception):
    """
    Raised when the input reaches behaviour this model does not cover.
    """


class Executed(Exception):
    """
    Raised when the encoded script would run code, carrying that code.
    """

    def __init__(self, source):
        """
        Hold the code that would run.

        Args:
            source (str): The JavaScript source.
        """
        super().__init__('executed')
        self.source = source


class Undefined(object):
    """
    The JavaScript `undefined` value.
    """

    __slots__ = ()


UNDEFINED = Undefined()


class JSArray(object):
    """
    A JavaScript array.
    """

    __slots__ = ('items',)

    def __init__(self, items):
        """
        Hold the elements.

        Args:
            items (list): Element values.
        """
        self.items = items


class JSObject(object):
    """
    A non-array, non-function object: the global object, a date, a regular expression or an iterator.
    """

    __slots__ = ('kind', 'value')

    def __init__(self, kind, value):
        """
        Hold the object.

        Args:
            kind (str): `global`, `date`, `regexp`, `iterator` or `object`.
            value (object): Time in milliseconds for dates, source text for regular expressions.
        """
        self.kind = kind
        self.value = value


class JSFunction(object):
    """
    A native or constructed function.
    """

    __slots__ = ('name', 'impl', 'body', 'members')

    def __init__(self, name, impl=None, body=None, members=None):
        """
        Make a function.

        Args:
            name (str): Its name, `anonymous` for functions built from source text.
            impl (callable|None): Called as impl(this, args) for native functions.
            body (str|None): Source text of a constructed function.
            members (dict|None): Own properties.
        """
        self.name = name
        self.impl = impl
        self.body = body
        self.members = members or {}


WHITESPACE = (' \t\n\r\x0b\x0c\xa0\ufeff\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009'
              '\u200a\u2028\u2029\u202f\u205f\u3000')
DECIMAL = re.compile(r'[+-]?(?:(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|Infinity)$')
DIGITS = '0123456789abcdefghijklmnopqrstuvwxyz'
ESCAPE_KEEP = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@*_+-./')
ESCAPE = re.compile(r'\\(u\{[0-9a-fA-F]{1,6}\}|u[0-9a-fA-F]{1,4}|x[0-9a-fA-F]{2}|[0-3][0-7]{0,2}|[4-7][0-7]?'
                    r'|\r\n|[\s\S])')
SIMPLE_ESCAPES = {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f', 'v': '\x0b', '\n': '', '\r': '', '\r\n': '',
                  '\u2028': '', '\u2029': ''}
UNESCAPE = re.compile(r'%u([0-9A-Fa-f]{4})|%([0-9A-Fa-f]{2})')
HTML_METHODS = {
    'anchor': ('a', 'name'), 'big': ('big', None), 'blink': ('blink', None), 'bold': ('b', None),
    'fixed': ('tt', None), 'fontcolor': ('font', 'color'), 'fontsize': ('font', 'size'), 'italics': ('i', None),
    'link': ('a', 'href'), 'small': ('small', None), 'strike': ('strike', None), 'sub': ('sub', None),
    'sup': ('sup', None),
}
FIXED_TIME = 0
GLOBAL_TEXT = '[object Window]'


def number_text(value):
    """
    JavaScript's Number::toString for radix 10.

    Args:
        value (float): The number.

    Returns:
        str: Its text, such as `1e+21`, `1.5` or `NaN`.
    """
    if value != value:
        return 'NaN'
    if value == 0:
        return '0'
    if math.isinf(value):
        return 'Infinity' if value > 0 else '-Infinity'
    if value < 0:
        return '-' + number_text(-value)
    sign, digits, exponent = Decimal(repr(value)).normalize().as_tuple()
    text = ''.join(str(digit) for digit in digits)
    count = len(text)
    point = exponent + count
    if count <= point <= 21:
        return text + '0' * (point - count)
    if 0 < point <= 21:
        return text[:point] + '.' + text[point:]
    if -6 < point <= 0:
        return '0.' + '0' * -point + text
    power = point - 1
    mark = '+' if power >= 0 else '-'
    if count == 1:
        return text + 'e' + mark + str(abs(power))
    return text[0] + '.' + text[1:] + 'e' + mark + str(abs(power))


def radix_text(value, radix):
    """
    JavaScript's Number::toString for another radix.

    Args:
        value (float): The number, which must be an integer.
        radix (int): Base from 2 to 36.

    Returns:
        str: Its digits.
    """
    if radix == 10:
        return number_text(value)
    if not 2 <= radix <= 36:
        raise Unsupported('radix out of range')
    if value != value:
        return 'NaN'
    if math.isinf(value):
        return 'Infinity' if value > 0 else '-Infinity'
    if value != int(value):
        raise Unsupported('fractional radix conversion')
    number = int(value)
    negative = number < 0
    number = abs(number)
    digits = []
    while True:
        number, digit = divmod(number, radix)
        digits.append(DIGITS[digit])
        if not number:
            break
    return ('-' if negative else '') + ''.join(reversed(digits))


def string_number(text):
    """
    JavaScript's StringToNumber.

    Args:
        text (str): The string.

    Returns:
        float: The number, NaN when the text is not one.
    """
    text = text.strip(WHITESPACE)
    if not text:
        return 0.0
    lower = text[:2].lower()
    if lower in ('0x', '0o', '0b'):
        try:
            return float(int(text[2:], {'0x': 16, '0o': 8, '0b': 2}[lower]))
        except ValueError:
            return float('nan')
    if DECIMAL.match(text):
        if text.endswith('Infinity'):
            return float('-inf') if text.startswith('-') else float('inf')
        return float(text)
    return float('nan')


def date_text(milliseconds):
    """
    The text `Date.prototype.toString` gives, in UTC.

    Args:
        milliseconds (float): Time value.

    Returns:
        str: Text such as `Thu Jan 01 1970 00:00:00 GMT+0000 (Coordinated Universal Time)`.
    """
    moment = datetime.datetime(1970, 1, 1) + datetime.timedelta(milliseconds=milliseconds)
    return moment.strftime('%a %b %d %Y %H:%M:%S') + ' GMT+0000 (Coordinated Universal Time)'


def function_text(function):
    """
    The text `Function.prototype.toString` gives.

    Args:
        function (JSFunction): The function.

    Returns:
        str: Its source text.
    """
    if function.body is not None:
        return 'function anonymous(\n) {\n' + function.body + '\n}'
    return 'function ' + function.name + '() { [native code] }'


def to_string(value):
    """
    JavaScript's ToString.

    Args:
        value (object): The value.

    Returns:
        str: The string.
    """
    kind = value.__class__
    if kind is str:
        return value
    if kind is float:
        return number_text(value)
    if kind is bool:
        return 'true' if value else 'false'
    if value is UNDEFINED:
        return 'undefined'
    if value is None:
        return 'null'
    if kind is JSArray:
        return ','.join('' if item is UNDEFINED or item is None else to_string(item) for item in value.items)
    if kind is JSFunction:
        return function_text(value)
    if kind is JSObject:
        if value.kind == 'date':
            return date_text(value.value)
        if value.kind == 'regexp':
            return value.value
        if value.kind == 'global':
            return GLOBAL_TEXT
        if value.kind == 'iterator':
            return '[object Array Iterator]'
        return '[object Object]'
    raise Unsupported('cannot convert to string')


def to_number(value):
    """
    JavaScript's ToNumber.

    Args:
        value (object): The value.

    Returns:
        float: The number.
    """
    kind = value.__class__
    if kind is float:
        return value
    if kind is bool:
        return 1.0 if value else 0.0
    if kind is str:
        return string_number(value)
    if value is UNDEFINED:
        return float('nan')
    if value is None:
        return 0.0
    if kind is JSObject and value.kind == 'date':
        return float(value.value)
    return string_number(to_string(value))


def to_boolean(value):
    """
    JavaScript's ToBoolean.

    Args:
        value (object): The value.

    Returns:
        bool: The truthiness.
    """
    kind = value.__class__
    if kind is bool:
        return value
    if kind is str:
        return bool(value)
    if kind is float:
        return value == value and value != 0
    return value is not UNDEFINED and value is not None


def to_primitive(value):
    """
    JavaScript's ToPrimitive with the default hint.

    Args:
        value (object): The value.

    Returns:
        object: A string, number, boolean, undefined or null.
    """
    kind = value.__class__
    if kind is JSArray or kind is JSFunction or kind is JSObject:
        return to_string(value)
    return value


def add(left, right):
    """
    JavaScript's binary `+`.

    Args:
        left (object): Left operand.
        right (object): Right operand.

    Returns:
        object: The sum or concatenation.
    """
    left = to_primitive(left)
    right = to_primitive(right)
    if left.__class__ is str or right.__class__ is str:
        return to_string(left) + to_string(right)
    return to_number(left) + to_number(right)


def to_integer(value, default=0):
    """
    JavaScript's ToIntegerOrInfinity, for method arguments.

    Args:
        value (object): The argument, UNDEFINED when missing.
        default (int): Value when the argument is missing.

    Returns:
        int: The integer.
    """
    if value is UNDEFINED:
        return default
    number = to_number(value)
    if number != number:
        return 0
    if math.isinf(number):
        return 10 ** 9 if number > 0 else -10 ** 9
    return int(number)


def argument(args, index):
    """
    One call argument.

    Args:
        args (list): The arguments.
        index (int): Its position.

    Returns:
        object: The value, UNDEFINED when missing.
    """
    return args[index] if index < len(args) else UNDEFINED


def relative(index, length):
    """
    Resolve a possibly negative index against a length.

    Args:
        index (int): The index.
        length (int): The length.

    Returns:
        int: The index clamped into [0, length].
    """
    if index < 0:
        return max(0, length + index)
    return min(index, length)


def cook_literal(body):
    """
    The value of a JavaScript string literal body, accepting the short `\\u` escapes JJEncode writes.

    Args:
        body (str): The text between the quotes.

    Returns:
        str: The value.
    """

    def replace(found):
        """
        Value of one escape.

        Args:
            found (Match): The escape.

        Returns:
            str: Its value.
        """
        escape = found.group(1)
        first = escape[0]
        if first == 'u' and escape[1:2] == '{':
            return chr(int(escape[2:-1], 16))
        if first == 'u' and len(escape) > 1:
            return chr(int(escape[1:], 16))
        if first == 'x' and len(escape) == 3:
            return chr(int(escape[1:], 16))
        if first in '01234567':
            return chr(int(escape, 8))
        return SIMPLE_ESCAPES.get(escape, escape)

    return ESCAPE.sub(replace, body)


def js_escape(text):
    """
    The global `escape` function.

    Args:
        text (str): The text.

    Returns:
        str: The escaped text.
    """
    parts = []
    for character in text:
        code = ord(character)
        if character in ESCAPE_KEEP:
            parts.append(character)
        elif code < 256:
            parts.append('%{:02X}'.format(code))
        else:
            parts.append('%u{:04X}'.format(code))
    return ''.join(parts)


def js_unescape(text):
    """
    The global `unescape` function.

    Args:
        text (str): The text.

    Returns:
        str: The unescaped text.
    """
    return UNESCAPE.sub(lambda found: chr(int(found.group(1) or found.group(2), 16)), text)


def native(name, impl=None, members=None):
    """
    Make a native function.

    Args:
        name (str): Its name.
        impl (callable|None): Called as impl(this, args); None makes calls unsupported.
        members (dict|None): Own properties.

    Returns:
        JSFunction: The function.
    """
    return JSFunction(name, impl, None, members)


def html_method(name, tag, attribute):
    """
    Make one of the String.prototype HTML methods such as `italics` or `fontcolor`.

    Args:
        name (str): The method name.
        tag (str): The element it wraps the string in.
        attribute (str|None): The attribute its argument sets.

    Returns:
        JSFunction: The method.
    """

    def impl(this, args):
        """
        Wrap the string in the element.

        Args:
            this (object): The string.
            args (list): The arguments.

        Returns:
            str: The markup.
        """
        text = to_string(this)
        if attribute is None:
            return '<{0}>{1}</{0}>'.format(tag, text)
        value = to_string(argument(args, 0)).replace('"', '&quot;')
        return '<{0} {1}="{2}">{3}</{0}>'.format(tag, attribute, value, text)

    return native(name, impl)


def string_slice(this, args):
    """
    String.prototype.slice.

    Args:
        this (object): The string.
        args (list): start, end.

    Returns:
        str: The slice.
    """
    text = to_string(this)
    start = relative(to_integer(argument(args, 0)), len(text))
    end = relative(to_integer(argument(args, 1), len(text)), len(text))
    return text[start:end]


def string_substr(this, args):
    """
    String.prototype.substr.

    Args:
        this (object): The string.
        args (list): start, length.

    Returns:
        str: The part.
    """
    text = to_string(this)
    start = relative(to_integer(argument(args, 0)), len(text))
    count = to_integer(argument(args, 1), len(text) - start)
    return text[start:start + max(0, count)]


def string_substring(this, args):
    """
    String.prototype.substring.

    Args:
        this (object): The string.
        args (list): start, end.

    Returns:
        str: The part.
    """
    text = to_string(this)
    start = min(max(to_integer(argument(args, 0)), 0), len(text))
    end = min(max(to_integer(argument(args, 1), len(text)), 0), len(text))
    return text[min(start, end):max(start, end)]


def string_char_at(this, args):
    """
    String.prototype.charAt.

    Args:
        this (object): The string.
        args (list): index.

    Returns:
        str: The character or an empty string.
    """
    text = to_string(this)
    index = to_integer(argument(args, 0))
    return text[index] if 0 <= index < len(text) else ''


def string_at(this, args):
    """
    String.prototype.at.

    Args:
        this (object): The string.
        args (list): index, negative from the end.

    Returns:
        object: The character or UNDEFINED.
    """
    text = to_string(this)
    index = to_integer(argument(args, 0))
    if index < 0:
        index += len(text)
    return text[index] if 0 <= index < len(text) else UNDEFINED


def string_char_code_at(this, args):
    """
    String.prototype.charCodeAt.

    Args:
        this (object): The string.
        args (list): index.

    Returns:
        float: The code, NaN out of range.
    """
    text = to_string(this)
    index = to_integer(argument(args, 0))
    return float(ord(text[index])) if 0 <= index < len(text) else float('nan')


def string_split(this, args):
    """
    String.prototype.split with a string separator.

    Args:
        this (object): The string.
        args (list): separator.

    Returns:
        JSArray: The parts.
    """
    text = to_string(this)
    separator = argument(args, 0)
    if separator is UNDEFINED:
        return JSArray([text])
    separator = to_string(separator)
    if separator == '':
        return JSArray(list(text))
    return JSArray(text.split(separator))


def string_replace(this, args):
    """
    String.prototype.replace with a string pattern and string replacement.

    Args:
        this (object): The string.
        args (list): pattern, replacement.

    Returns:
        str: The text with the first match replaced.
    """
    pattern = argument(args, 0)
    if pattern.__class__ is JSObject:
        raise Unsupported('replace with a regular expression')
    replacement = argument(args, 1)
    if replacement.__class__ is JSFunction:
        raise Unsupported('replace with a function')
    return to_string(this).replace(to_string(pattern), to_string(replacement), 1)


def string_concat(this, args):
    """
    String.prototype.concat.

    Args:
        this (object): The string.
        args (list): Values to append.

    Returns:
        str: The joined text.
    """
    return to_string(this) + ''.join(to_string(item) for item in args)


STRING_METHODS = {
    'slice': native('slice', string_slice),
    'substr': native('substr', string_substr),
    'substring': native('substring', string_substring),
    'charAt': native('charAt', string_char_at),
    'at': native('at', string_at),
    'charCodeAt': native('charCodeAt', string_char_code_at),
    'split': native('split', string_split),
    'replace': native('replace', string_replace),
    'concat': native('concat', string_concat),
    'toUpperCase': native('toUpperCase', lambda this, args: to_string(this).upper()),
    'toLowerCase': native('toLowerCase', lambda this, args: to_string(this).lower()),
    'trim': native('trim', lambda this, args: to_string(this).strip(WHITESPACE)),
    'toString': native('toString', lambda this, args: to_string(this)),
    'valueOf': native('valueOf', lambda this, args: to_string(this)),
    'indexOf': native('indexOf', lambda this, args: float(to_string(this).find(to_string(argument(args, 0))))),
    'includes': native('includes', lambda this, args: to_string(argument(args, 0)) in to_string(this)),
    'repeat': native('repeat', lambda this, args: to_string(this) * max(0, to_integer(argument(args, 0)))),
    'startsWith': native('startsWith', lambda this, args: to_string(this).startswith(to_string(argument(args, 0)))),
    'endsWith': native('endsWith', lambda this, args: to_string(this).endswith(to_string(argument(args, 0)))),
}
STRING_METHODS.update({name: html_method(name, tag, attribute) for name, (tag, attribute) in HTML_METHODS.items()})


def number_to_string(this, args):
    """
    Number.prototype.toString.

    Args:
        this (object): The number.
        args (list): radix.

    Returns:
        str: The digits.
    """
    radix = argument(args, 0)
    return radix_text(to_number(this), 10 if radix is UNDEFINED else to_integer(radix))


NUMBER_METHODS = {
    'toString': native('toString', number_to_string),
    'valueOf': native('valueOf', lambda this, args: to_number(this)),
}
BOOLEAN_METHODS = {
    'toString': native('toString', lambda this, args: to_string(this)),
    'valueOf': native('valueOf', lambda this, args: this),
}


def array_concat(this, args):
    """
    Array.prototype.concat.

    Args:
        this (object): The array.
        args (list): Arrays or values to append.

    Returns:
        JSArray: The new array.
    """
    items = list(this.items)
    for item in args:
        if item.__class__ is JSArray:
            items.extend(item.items)
        else:
            items.append(item)
    return JSArray(items)


def array_join(this, args):
    """
    Array.prototype.join.

    Args:
        this (object): The array.
        args (list): separator.

    Returns:
        str: The joined text.
    """
    separator = argument(args, 0)
    glue = ',' if separator is UNDEFINED else to_string(separator)
    return glue.join('' if item is UNDEFINED or item is None else to_string(item) for item in this.items)


def array_slice(this, args):
    """
    Array.prototype.slice.

    Args:
        this (object): The array.
        args (list): start, end.

    Returns:
        JSArray: The new array.
    """
    length = len(this.items)
    start = relative(to_integer(argument(args, 0)), length)
    end = relative(to_integer(argument(args, 1), length), length)
    return JSArray(this.items[start:end])


def array_at(this, args):
    """
    Array.prototype.at.

    Args:
        this (object): The array.
        args (list): index, negative from the end.

    Returns:
        object: The element or UNDEFINED.
    """
    index = to_integer(argument(args, 0))
    if index < 0:
        index += len(this.items)
    return this.items[index] if 0 <= index < len(this.items) else UNDEFINED


def array_flat(this, args):
    """
    Array.prototype.flat, one level deep.

    Args:
        this (object): The array.
        args (list): Unused depth.

    Returns:
        JSArray: The new array.
    """
    items = []
    for item in this.items:
        if item.__class__ is JSArray:
            items.extend(item.items)
        else:
            items.append(item)
    return JSArray(items)


ITERATOR = native('entries', lambda this, args: JSObject('iterator', None))
ARRAY_METHODS = {
    'concat': native('concat', array_concat),
    'join': native('join', array_join),
    'slice': native('slice', array_slice),
    'at': native('at', array_at),
    'flat': native('flat', array_flat),
    'reverse': native('reverse', lambda this, args: JSArray(list(reversed(this.items)))),
    'toString': native('toString', lambda this, args: to_string(this)),
    'entries': ITERATOR,
    'keys': native('keys', lambda this, args: JSObject('iterator', None)),
    'values': native('values', lambda this, args: JSObject('iterator', None)),
    'includes': native('includes', lambda this, args: any(
        same_value(item, argument(args, 0)) for item in this.items)),
    'indexOf': native('indexOf', lambda this, args: float(next(
        (index for index, item in enumerate(this.items) if same_value(item, argument(args, 0))), -1))),
}
ARRAY_METHODS.update({name: native(name) for name in (
    'filter', 'fill', 'find', 'findIndex', 'map', 'sort', 'some', 'every', 'forEach', 'reduce', 'push', 'pop',
    'shift', 'unshift', 'splice', 'flatMap', 'findLast', 'copyWithin', 'lastIndexOf', 'reduceRight')})


def same_value(left, right):
    """
    JavaScript's strict equality for primitives.

    Args:
        left (object): One value.
        right (object): The other value.

    Returns:
        bool: True when they are equal.
    """
    if left.__class__ is not right.__class__:
        return False
    if left.__class__ in (JSArray, JSObject, JSFunction):
        return left is right
    return left == right


def construct_function(this, args):
    """
    The Function constructor, called with or without `new`.

    Args:
        this (object): Ignored.
        args (list): Parameter names and the body, as strings.

    Returns:
        JSFunction: A function whose body is the given source.
    """
    if not args:
        return JSFunction('anonymous', None, '')
    if len(args) > 1:
        raise Unsupported('Function with parameters')
    return JSFunction('anonymous', None, to_string(args[0]))


def construct_regexp(this, args):
    """
    The RegExp constructor called without `new`.

    Args:
        this (object): Ignored.
        args (list): pattern, flags.

    Returns:
        JSObject: The regular expression.
    """
    pattern = argument(args, 0)
    flags = argument(args, 1)
    source = '(?:)' if pattern is UNDEFINED or to_string(pattern) == '' else regexp_source(to_string(pattern))
    return JSObject('regexp', '/' + source + '/' + ('' if flags is UNDEFINED else to_string(flags)))


def regexp_source(pattern):
    """
    The `source` text a RegExp gives its pattern, with bare slashes and line breaks escaped.

    Args:
        pattern (str): The pattern.

    Returns:
        str: The escaped source.
    """
    parts = []
    escaped = False
    in_class = False
    for character in pattern:
        if escaped:
            parts.append(character)
            escaped = False
        elif character == '\\':
            parts.append(character)
            escaped = True
        elif character == '/' and not in_class:
            parts.append('\\/')
        elif character == '\n':
            parts.append('\\n')
        elif character == '\r':
            parts.append('\\r')
        elif character == '\u2028':
            parts.append('\\u2028')
        elif character == '\u2029':
            parts.append('\\u2029')
        else:
            if character == '[':
                in_class = True
            elif character == ']':
                in_class = False
            parts.append(character)
    return ''.join(parts)


def from_char_code(this, args):
    """
    String.fromCharCode.

    Args:
        this (object): Ignored.
        args (list): Character codes.

    Returns:
        str: The characters.
    """
    return ''.join(chr(int(to_number(item)) & 0xFFFF) for item in args)


def evaluate_eval(this, args):
    """
    The global `eval`, which hands its argument back as code instead of running it.

    Args:
        this (object): Ignored.
        args (list): The code.

    Raises:
        Executed: Always, when given a string.

    Returns:
        object: A non-string argument unchanged.
    """
    code = argument(args, 0)
    if code.__class__ is str:
        raise Executed(code)
    return code


FUNCTION = native('Function', construct_function)
STRING = native('String', lambda this, args: to_string(args[0]) if args else '',
                {'fromCharCode': native('fromCharCode', from_char_code)})
NUMBER = native('Number', lambda this, args: to_number(args[0]) if args else 0.0)
BOOLEAN = native('Boolean', lambda this, args: to_boolean(args[0]) if args else False)
ARRAY = native('Array', lambda this, args: JSArray(list(args)) if len(args) != 1 else JSArray([]))
OBJECT = native('Object', lambda this, args: JSObject('object', None))
REGEXP = native('RegExp', construct_regexp)
DATE = native('Date', lambda this, args: date_text(FIXED_TIME))
GLOBALS = {
    'escape': native('escape', lambda this, args: js_escape(to_string(argument(args, 0)))),
    'unescape': native('unescape', lambda this, args: js_unescape(to_string(argument(args, 0)))),
    'eval': native('eval', evaluate_eval),
    'Function': FUNCTION,
    'String': STRING,
    'Number': NUMBER,
    'Boolean': BOOLEAN,
    'Array': ARRAY,
    'Object': OBJECT,
    'RegExp': REGEXP,
    'Date': DATE,
    'parseInt': native('parseInt', lambda this, args: parse_int(args)),
    'isNaN': native('isNaN', lambda this, args: to_number(argument(args, 0)) != to_number(argument(args, 0))),
}


def parse_int(args):
    """
    The global `parseInt`.

    Args:
        args (list): string, radix.

    Returns:
        float: The integer, NaN when there is none.
    """
    text = to_string(argument(args, 0)).strip(WHITESPACE)
    radix = to_integer(argument(args, 1))
    negative = text.startswith('-')
    if text[:1] in '+-':
        text = text[1:]
    if radix in (0, 16) and text[:2].lower() == '0x':
        text = text[2:]
        radix = 16
    radix = radix or 10
    if not 2 <= radix <= 36:
        return float('nan')
    digits = ''
    for character in text.lower():
        if character in DIGITS[:radix]:
            digits += character
        else:
            break
    if not digits:
        return float('nan')
    value = float(int(digits, radix))
    return -value if negative else value
