"""
Recognise and decode whole-file JavaScript encoders: JSFuck, AAEncode and JJEncode.

Each decoder reads the encoding statically and never runs the script. The
checks run from cheapest to dearest and each looks only at the opening of the
text first, so ordinary bundles of any size are turned away in microseconds.
"""

import re

from .encoders_aaencode import decode_aaencode, is_aaencode
from .encoders_jjencode import decode_jjencode, is_jjencode
from .encoders_jsfuck import decode_jsfuck, is_jsfuck

TRAILING = ' \t\r\n;'
LEADING = re.compile(r'\s*')
HEAD_LIMIT = 4096
SURROGATE = re.compile('[\ud800-\udfff]')


def join_surrogates(text):
    """
    Turn the UTF-16 surrogate pairs a JavaScript string holds into single characters.

    Args:
        text (str): The decoded text.

    Returns:
        str: The text with each valid pair joined and lone surrogates kept.
    """
    if text is None or SURROGATE.search(text) is None:
        return text
    return text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'surrogatepass')


def decode_encoded(text):
    """
    Decode a script that is wholly JSFuck, AAEncode or JJEncode.

    Args:
        text (str): The script.

    Returns:
        str: The source it runs, or for JSFuck written without the final call, the string it builds;
            None when the text is not one of these encodings or cannot be read statically.
    """
    if not text:
        return None
    start = LEADING.match(text).end()
    head = text[start:start + HEAD_LIMIT]
    if start + HEAD_LIMIT >= len(text):
        head = head.rstrip(TRAILING)
    if is_aaencode(head):
        decoder = decode_aaencode
    elif is_jjencode(head):
        decoder = decode_jjencode
    elif is_jsfuck(head):
        decoder = decode_jsfuck
    else:
        return None
    return join_surrogates(decoder(text[start:].rstrip(TRAILING)))
