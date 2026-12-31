"""
Decode AAEncode without running it.

AAEncode writes each character of the script as a backslash escape built from
emoticon variables: the `CHARACTER` expression is the backslash, then octal
digits follow for ASCII, or the `UNICODE` expression (the letter u) and four
hex digits for the rest. Every
digit is one fixed expression, so reading the digit expressions in order gives
the escapes, and the escapes give the script. White space inside the digit
expressions varies between encoder copies, so it is removed before matching.
"""

import re

MARKER = '\uff9f\u03c9\uff9f\uff89'
FACE = '(\uff9f\u0414\uff9f)'
DATA_START = "(\uff9f\u0414\uff9f)['_']((\uff9f\u0414\uff9f)['_'](\uff9f\u03b5\uff9f+(\uff9f\u0414\uff9f)[\uff9fo\uff9f]+"
DATA_ENDS = ("(\uff9f\u0414\uff9f)[\uff9fo\uff9f])(\uff9f\u0398\uff9f))('_');", "(\uff9f\u0414\uff9f)[\uff9fo\uff9f])(\uff9f\u0398\uff9f))('_')", "(\uff9f\u0414\uff9f)[\uff9fo\uff9f])(\uff9f\u0398\uff9f))")
CHARACTER = '(\uff9f\u0414\uff9f)[\uff9f\u03b5\uff9f]+'
UNICODE = '(o\uff9f\uff70\uff9fo)+'
DIGIT_TOKENS = (
    '(c^_^o)',
    '(\uff9f\u0398\uff9f)',
    '((o^_^o)-(\uff9f\u0398\uff9f))',
    '(o^_^o)',
    '(\uff9f\uff70\uff9f)',
    '((\uff9f\uff70\uff9f)+(\uff9f\u0398\uff9f))',
    '((o^_^o)+(o^_^o))',
    '((\uff9f\uff70\uff9f)+(o^_^o))',
    '((\uff9f\uff70\uff9f)+(\uff9f\uff70\uff9f))',
    '((\uff9f\uff70\uff9f)+(\uff9f\uff70\uff9f)+(\uff9f\u0398\uff9f))',
    '(\uff9f\u0414\uff9f).\uff9f\u03c9\uff9f\uff89',
    '(\uff9f\u0414\uff9f).\uff9f\u0398\uff9f\uff89',
    "(\uff9f\u0414\uff9f)['c']",
    '(\uff9f\u0414\uff9f).\uff9f\uff70\uff9f\uff89',
    '(\uff9f\u0414\uff9f).\uff9f\u0414\uff9f\uff89',
    '(\uff9f\u0414\uff9f)[\uff9f\u0398\uff9f]',
)
ORDERED_TOKENS = sorted(((token + '+', value) for value, token in enumerate(DIGIT_TOKENS)),
                        key=lambda pair: -len(pair[0]))
SPACE = re.compile(r'\s+')
HEAD_LIMIT = 4096


def is_aaencode(text):
    """
    Whether text looks like AAEncode output.

    Args:
        text (str): The text.

    Returns:
        bool: True when its opening holds the AAEncode setup.
    """
    head = text[:HEAD_LIMIT]
    return MARKER in head[:64] and FACE in head and "['_']" in head


def read_digits(segment):
    """
    Read the digit values of one encoded character.

    Args:
        segment (str): The digit expressions, each followed by `+`.

    Returns:
        list: The digit values, or None when the segment holds something else.
    """
    digits = []
    index = 0
    length = len(segment)
    while index < length:
        for token, value in ORDERED_TOKENS:
            if segment.startswith(token, index):
                digits.append(value)
                index += len(token)
                break
        else:
            return None
    return digits


def decode_aaencode(text):
    """
    Decode an AAEncode script.

    Args:
        text (str): The whole script.

    Returns:
        str: The script it runs, or None when it is not AAEncode output.
    """
    if not is_aaencode(text):
        return None
    compact = SPACE.sub('', text)
    start = compact.rfind(DATA_START)
    if start < 0:
        return None
    start += len(DATA_START)
    end = -1
    for ending in DATA_ENDS:
        end = compact.rfind(ending)
        if end >= start:
            break
    if end < start:
        return None
    data = compact[start:end]
    if data and not data.startswith(CHARACTER):
        return None
    characters = []
    for segment in data.split(CHARACTER)[1:]:
        if segment.startswith(UNICODE):
            digits = read_digits(segment[len(UNICODE):])
            if digits is None or not digits:
                return None
            code = 0
            for digit in digits:
                code = code * 16 + digit
        else:
            digits = read_digits(segment)
            if digits is None or not digits or any(digit > 7 for digit in digits):
                return None
            code = 0
            for digit in digits:
                code = code * 8 + digit
        characters.append(chr(code))
    return ''.join(characters)
