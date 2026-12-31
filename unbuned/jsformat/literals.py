"""
Readable text for string and number literals.

Strings are printed from their value, so `\\x41` and `\\u0042` become the
letters they stand for. Only what must be escaped is escaped, plus characters
a reader could not see: control and format characters, separators, unpaired
surrogates and unassigned code points. The quote is double unless the value
holds more double quotes than single ones, the rule Prettier follows.

Numbers keep their source text, except that exponent forms of integers are
written out, a leading or trailing dot gets its zero, and prefixes and
exponent letters are lowercased.
"""

import re
import unicodedata

INVISIBLE = frozenset(('Cc', 'Cf', 'Cs', 'Co', 'Cn', 'Zl', 'Zp'))
NAMED = {'\n': '\\n', '\r': '\\r', '\t': '\\t', '\b': '\\b', '\f': '\\f', '\x0b': '\\v', '\\': '\\\\'}
NEEDS_ESCAPE = re.compile('[\\\\\'"\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u2000-\u200f\u2028-\u202f\u205f-\u206f'
                          '\ufeff\ufff9-\ufffb\ud800-\udfff]|[^\x00-\x7f]')
IDENTIFIER = re.compile(r'^(?:[^\W\d]|\$)[\w$]*$')
EXPONENT = re.compile(r'^([0-9]+)(?:\.([0-9]*))?[eE]([+-]?[0-9]+)$')
EXPANDED_LIMIT = 21


def escape_character(character, quote, following):
    """
    Source text for one character inside a string literal.

    Args:
        character (str): The character.
        quote (str): The quote the literal uses.
        following (str): The next character, or an empty string.

    Returns:
        str: The character itself or its escape.
    """
    if character == quote:
        return '\\' + quote
    named = NAMED.get(character)
    if named is not None:
        return named
    if character == '\0':
        return '\\x00' if following.isdigit() else '\\0'
    if character == '"' or character == "'":
        return character
    code = ord(character)
    if code < 0x80:
        if code < 0x20 or code == 0x7f:
            return '\\x{:02x}'.format(code)
        return character
    if unicodedata.category(character) in INVISIBLE:
        if code > 0xFFFF:
            return '\\u{{{:x}}}'.format(code)
        return '\\u{:04x}'.format(code)
    return character


def string_literal(value):
    """
    Source text of a string literal for a value.

    Args:
        value (str): The value, which may hold unpaired surrogates.

    Returns:
        str: The quoted literal.
    """
    doubles = value.count('"')
    quote = "'" if doubles > value.count("'") else '"'
    if not NEEDS_ESCAPE.search(value):
        return quote + value + quote
    parts = [quote]
    length = len(value)
    for index, character in enumerate(value):
        if character < '\x80' and character not in '\\"\'' and character >= ' ' and character != '\x7f':
            parts.append(character)
        else:
            parts.append(escape_character(character, quote, value[index + 1] if index + 1 < length else ''))
    parts.append(quote)
    return ''.join(parts)


def is_identifier_name(text):
    """
    Whether text can be written as a bare property name.

    Args:
        text (str): The text.

    Returns:
        bool: True for identifier names, reserved words included.
    """
    return bool(text) and IDENTIFIER.match(text) is not None and text.isprintable()


def number_literal(raw):
    """
    Readable source text of a number literal.

    Args:
        raw (str): The literal as written.

    Returns:
        str: The text to print.
    """
    lower = raw.lower()
    if lower[:2] in ('0x', '0o', '0b'):
        return lower
    if raw.endswith('n') or '_' in raw:
        return lower
    found = EXPONENT.match(raw)
    if found:
        whole, fraction, exponent = found.group(1), found.group(2) or '', int(found.group(3))
        digits = (whole + fraction).lstrip('0') or '0'
        shift = exponent - len(fraction)
        if digits == '0':
            return '0'
        if 0 <= shift and len(digits) + shift <= EXPANDED_LIMIT:
            return digits + '0' * shift
        return lower.replace('e+', 'e')
    if raw.startswith('.'):
        return '0' + lower
    if raw.endswith('.'):
        return raw[:-1]
    if 'e' in lower:
        return lower.replace('e+', 'e')
    return raw


def number_text(value):
    """
    Source text for a number value, as JavaScript's `String(n)` writes it.

    Args:
        value (object): int or float.

    Returns:
        str: The text; negative values keep their sign.
    """
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        return str(value)
    if value != value:
        return 'NaN'
    if value in (float('inf'), float('-inf')):
        return 'Infinity' if value > 0 else '-Infinity'
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    text = repr(value)
    if 'e' in text:
        mantissa, exponent = text.split('e')
        sign = exponent[0] if exponent[0] in '+-' else '+'
        digits = exponent.lstrip('+-').lstrip('0') or '0'
        return mantissa + 'e' + ('-' if sign == '-' else '+') + digits
    return text

