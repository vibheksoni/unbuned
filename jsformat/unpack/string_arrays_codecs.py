"""
The string encodings of obfuscator.io, and the JavaScript conversions its checks use.

Strings in an encoded array are base64 in the obfuscator's own alphabet,
then percent-decoded as UTF-8; the rc4 variant decrypts that result with a
per-call key. Both are reproduced here exactly as the generated decoder
computes them, on UTF-16 code units, so the output matches what the code
would see at run time.
"""

import math
import re

JS_SPACE = ' \t\n\x0b\x0c\r\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a' \
           '\u2028\u2029\u202f\u205f\u3000\ufeff'
DECIMAL_PREFIX = re.compile(r'[0-9]+')
HEX_PREFIX = re.compile(r'[0-9a-fA-F]+')
NUMBER_TEXT = re.compile(r'^[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$')
NAN = float('nan')
RC4_SIZE = 256


def code_units(text):
    """
    UTF-16 code units of a string, as JavaScript's charCodeAt sees them.

    Args:
        text (str): The string.

    Returns:
        list: The code units.
    """
    units = []
    for character in text:
        code = ord(character)
        if code > 0xFFFF:
            code -= 0x10000
            units.append(0xD800 + (code >> 10))
            units.append(0xDC00 + (code & 0x3FF))
        else:
            units.append(code)
    return units


def from_code_units(units):
    """
    The string for UTF-16 code units, joining surrogate pairs.

    Args:
        units (list): The code units.

    Returns:
        str: The string; unpaired surrogates stay as single code points.
    """
    out = []
    index = 0
    count = len(units)
    while index < count:
        unit = units[index]
        if 0xD800 <= unit < 0xDC00 and index + 1 < count and 0xDC00 <= units[index + 1] < 0xE000:
            out.append(chr(0x10000 + ((unit - 0xD800) << 10) + (units[index + 1] - 0xDC00)))
            index += 2
            continue
        out.append(chr(unit))
        index += 1
    return ''.join(out)


def to_int32(value):
    """
    JavaScript ToInt32 of an integer.

    Args:
        value (int): The value.

    Returns:
        int: The value wrapped to a signed 32-bit integer.
    """
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


def base64_bytes(text, alphabet):
    """
    Byte values of obfuscator.io base64, computed the way its decoder loop does.

    Args:
        text (str): The encoded string.
        alphabet (str): The 65-character alphabet from the decoder.

    Returns:
        list: Byte values, each 0 to 255.
    """
    output = []
    count = 0
    bits = 0
    for character in text:
        value = alphabet.find(character)
        if value == -1:
            continue
        bits = to_int32(bits * 64 + value) if count % 4 else value
        position = count
        count += 1
        if position % 4:
            output.append(0xFF & (bits >> ((-2 * count) & 6)))
    return output


def percent_decode(values):
    """
    decodeURIComponent of `%xx` escapes for each byte, which is a strict UTF-8 decode.

    Args:
        values (list): Byte values.

    Returns:
        str: The text, or None where decodeURIComponent would throw.
    """
    try:
        return bytes(values).decode('utf-8')
    except UnicodeDecodeError:
        return None


def decode_base64(text, alphabet):
    """
    Decode one string of a base64-encoded array.

    Args:
        text (str): The array element.
        alphabet (str): The decoder's alphabet.

    Returns:
        str: The decoded string, or None when it does not decode.
    """
    return percent_decode(base64_bytes(text, alphabet))


def decode_rc4(text, key, alphabet):
    """
    Decode one string of an rc4-encoded array.

    Args:
        text (str): The array element.
        key (str): The key passed at the call site.
        alphabet (str): The decoder's base64 alphabet.

    Returns:
        str: The decoded string, or None when it does not decode.
    """
    data = decode_base64(text, alphabet)
    if data is None or not key:
        return None
    units = code_units(data)
    key_units = code_units(key)
    state = list(range(RC4_SIZE))
    j = 0
    for i in range(RC4_SIZE):
        j = (j + state[i] + key_units[i % len(key_units)]) % RC4_SIZE
        state[i], state[j] = state[j], state[i]
    i = 0
    j = 0
    out = []
    for unit in units:
        i = (i + 1) % RC4_SIZE
        j = (j + state[i]) % RC4_SIZE
        state[i], state[j] = state[j], state[i]
        out.append(unit ^ state[(state[i] + state[j]) % RC4_SIZE])
    return from_code_units(out)


def js_parse_int(value):
    """
    JavaScript parseInt with no radix.

    Args:
        value (object): A string or number.

    Returns:
        float: The parsed integer, or NaN.
    """
    if value.__class__ is not str:
        value = to_js_string(value)
        if value is None:
            return NAN
    text = value.lstrip(JS_SPACE)
    sign = 1.0
    if text[:1] in ('+', '-'):
        if text[0] == '-':
            sign = -1.0
        text = text[1:]
    if text[:2] in ('0x', '0X'):
        found = HEX_PREFIX.match(text, 2)
        return sign * int(found.group(0), 16) if found else NAN
    found = DECIMAL_PREFIX.match(text)
    return sign * int(found.group(0)) if found else NAN


def to_number(value):
    """
    JavaScript ToNumber of a string or number.

    Args:
        value (object): The value.

    Returns:
        float: The number, NaN when the string is not numeric.
    """
    if value.__class__ in (int, float):
        return float(value)
    if value.__class__ is bool:
        return 1.0 if value else 0.0
    if value.__class__ is not str:
        return NAN
    text = value.strip(JS_SPACE)
    if not text:
        return 0.0
    lower = text.lower()
    for prefix, base in (('0x', 16), ('0o', 8), ('0b', 2)):
        if lower.startswith(prefix):
            try:
                return float(int(text[2:], base))
            except ValueError:
                return NAN
    if NUMBER_TEXT.match(text):
        return float(text)
    if text in ('Infinity', '+Infinity'):
        return math.inf
    if text == '-Infinity':
        return -math.inf
    return NAN


def to_js_string(value):
    """
    JavaScript ToString of a string or number, for the values string arrays use.

    Args:
        value (object): The value.

    Returns:
        str: The string, or None when the value is not a string or a plain number.
    """
    if value.__class__ is str:
        return value
    if value.__class__ is bool:
        return 'true' if value else 'false'
    if value.__class__ in (int, float):
        if value != value:
            return 'NaN'
        if math.isinf(value):
            return 'Infinity' if value > 0 else '-Infinity'
        if float(value).is_integer() and abs(value) < 1e21:
            return str(int(value))
        return None
    return None
