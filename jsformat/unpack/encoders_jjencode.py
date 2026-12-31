"""
Decode JJEncode without running it.

JJEncode stores the script as the body of a string literal, `return"..."`,
assembled from a `+` chain of plain string literals and properties of one
global variable: `$.___` to `$.$$$$` are the hex digits 0 to f, `$._$` is
"o", `$.__` is "t", `$._` is "u" and `(![]+"")[$._$_]` is "l". Joining the
chain gives the literal's body, with characters the encoder could not spell
written as octal or `\\u` escapes; reading those escapes the way JavaScript
does gives the script that `Function` would have run.

The palindrome variant writes the encoded text, a separator and its mirror
image; only the first copy is read.
"""

import re

from .encoders_values import SIMPLE_ESCAPES, cook_literal

HEAD = re.compile(r'\s*(?:"\'\\"\+\'\+",)?([A-Za-z_$][\w$]*)=~\[\];\1=\{___:\+\+\1,')
LOOSE_HEAD = re.compile(r'\s*(?:var\s+)?([A-Za-z_$][\w$]*)\s*=\s*~\s*\[\s*\]\s*;\s*\1\s*=\s*\{\s*___\s*:')
LEADING_VAR = re.compile(r'\s*var\s+')
SQUEEZE = re.compile(r'"(?:\\[\s\S]|[^"\\])*"|\s+')
DIGIT_KEYS = ('___', '__$', '_$_', '_$$', '$__', '$_$', '$$_', '$$$', '$___', '$__$', '$_$_', '$_$$', '$$__', '$$_$',
              '$$$_', '$$$$')
LETTER_KEYS = {'_$': 'o', '__': 't', '_': 'u'}
PAYLOAD_START = '.$({0}.$({0}.$$+"\\""+'
HEAD_LIMIT = 256
STEP_LIMIT = 50000000


def is_jjencode(text):
    """
    Whether text looks like JJEncode output, compact or reformatted.

    Args:
        text (str): The text.

    Returns:
        bool: True when it opens with the JJEncode setup.
    """
    head = text[:HEAD_LIMIT]
    return HEAD.match(head) is not None or LOOSE_HEAD.match(head) is not None


def squeeze(text):
    """
    Remove white space outside string literals, undoing a reformatter.

    Args:
        text (str): The reformatted script.

    Returns:
        str: The script in the encoder's compact form.
    """
    text = LEADING_VAR.sub('', text, 1)
    return SQUEEZE.sub(lambda found: found.group(0) if found.group(0)[0] == '"' else '', text)


def read_literal(text, index):
    """
    Read a double-quoted string literal of the chain.

    Args:
        text (str): The chain text.
        index (int): Index of the opening quote.

    Returns:
        tuple: (value, index after the closing quote), or None when the literal is cut off.
    """
    parts = []
    position = index + 1
    length = len(text)
    while position < length:
        character = text[position]
        if character == '\\':
            if position + 1 >= length:
                return None
            following = text[position + 1]
            parts.append(SIMPLE_ESCAPES.get(following, following))
            position += 2
            continue
        if character == '"':
            return ''.join(parts), position + 1
        parts.append(character)
        position += 1
    return None


def read_chain(text, index, variable):
    """
    Join the `+` chain that holds the encoded body.

    The chain ends with the literal `"\\""` that closes the inner string,
    followed by `)`; that literal is not part of the body.

    Args:
        text (str): The script.
        index (int): Index of the chain's first term.
        variable (str): The global variable the encoder used.

    Returns:
        str: The joined body text, or None when a term is not one JJEncode writes.
    """
    prefix = variable + '.'
    letter_l = '(![]+"")[' + variable + '._$_]'
    digits = {key: '0123456789abcdef'[position] for position, key in enumerate(DIGIT_KEYS)}
    keys = sorted(list(DIGIT_KEYS) + list(LETTER_KEYS), key=len, reverse=True)
    parts = []
    length = len(text)
    steps = 0
    while index < length:
        steps += 1
        if steps > STEP_LIMIT:
            return None
        literal = False
        if text[index] == '"':
            read = read_literal(text, index)
            if read is None:
                return None
            parts.append(read[0])
            index = read[1]
            literal = True
        elif text.startswith(letter_l, index):
            parts.append('l')
            index += len(letter_l)
        elif text.startswith(prefix, index):
            start = index + len(prefix)
            for key in keys:
                end = start + len(key)
                if text.startswith(key, start) and (end >= length or text[end] in '+)'):
                    parts.append(digits.get(key) or LETTER_KEYS[key])
                    index = end
                    break
            else:
                return None
        else:
            return None
        if index >= length:
            return None
        if text[index] == ')':
            if not literal or parts[-1] != '"':
                return None
            return ''.join(parts[:-1])
        if text[index] != '+':
            return None
        index += 1
    return None


def decode_jjencode(text):
    """
    Decode a JJEncode script.

    Args:
        text (str): The whole script.

    Returns:
        str: The script it runs, or None when it is not JJEncode output.
    """
    head = HEAD.match(text[:HEAD_LIMIT])
    if head is None:
        if LOOSE_HEAD.match(text[:HEAD_LIMIT]) is None:
            return None
        text = squeeze(text)
        head = HEAD.match(text[:HEAD_LIMIT])
        if head is None:
            return None
    variable = head.group(1)
    marker = variable + PAYLOAD_START.format(variable)
    start = text.find(marker, head.end())
    if start < 0:
        return None
    body = read_chain(text, start + len(marker), variable)
    if body is None:
        return None
    return cook_literal(body)
