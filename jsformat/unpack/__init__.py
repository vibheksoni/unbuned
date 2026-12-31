"""
Static deobfuscation: undo packers, encoders and string hiding without
running any of the code.

Text-level decoders turn a whole input that is URL-encoded, JSFuck, AAEncode
or JJEncode back into source. Tree-level passes then inline `eval` and
`Function` payloads (Dean Edwards' packer included), decode obfuscator.io
string arrays, and fold constant strings. Every pass leaves code alone when
it cannot prove what the code evaluates to.
"""

import re

from .constants import Constants
from .evals import EvalInliner
from .folding import Folder

URL_ENCODED = re.compile(r'(?:%u[0-9a-fA-F]{4}|%[0-9a-fA-F]{2}|[^%\s])+')
URL_ESCAPE = re.compile(r'%u([0-9a-fA-F]{4})|%([0-9a-fA-F]{2})')
OBFUSCATED_NAME = re.compile(r'\b_0x[0-9a-f]{4,6}\b')
EVAL_HINT = re.compile(r'\b(?:eval|Function)\s*\(')
FOLD_HINT = re.compile(r'fromCharCode|\batob\(|\bunescape\(|\bdecodeURI|!\[\]|["\'`]\s*\+\s*["\'`]|\.reverse\(\)')
MIN_URL_ESCAPES = 4
MAX_ROUNDS = 8
MAX_PASSES = 4

try:
    from .encoders import decode_encoded
except ImportError:
    decode_encoded = None

try:
    from .string_arrays import inline_string_arrays
except ImportError:
    inline_string_arrays = None


def url_decoded(text):
    """
    The source a wholly URL-encoded input stands for.

    Args:
        text (str): The input.

    Returns:
        str: The decoded source, or None when the input is not URL-encoded.
    """
    stripped = text.strip()
    if text.count('%') < MIN_URL_ESCAPES or not URL_ENCODED.fullmatch(stripped):
        return None
    if '%2B' in stripped or '%2b' in stripped:
        stripped = stripped.replace('+', '%20')
    return URL_ESCAPE.sub(lambda found: chr(int(found.group(1) or found.group(2), 16)), stripped)


def unpack_text(text):
    """
    Undo encodings that cover a whole input.

    Args:
        text (str): The input.

    Returns:
        str: The decoded source, or the input when nothing applies.
    """
    for _ in range(MAX_ROUNDS):
        decoded = url_decoded(text)
        if decoded is None and decode_encoded is not None:
            decoded = decode_encoded(text)
        if decoded is None or decoded == text:
            return text
        text = decoded
    return text


def unpack_program(program, bindings, source, parse):
    """
    Undo string hiding and inline eval payloads in a parsed program.

    Args:
        program (dict): The Program node, changed in place.
        bindings (set): Every name a declaration in the program binds.
        source (str): The source it was parsed from.
        parse (callable): Parser from source text to (Program, bindings).

    Returns:
        int: Number of changes made.
    """
    constants = Constants(bindings)
    obfuscated = OBFUSCATED_NAME.search(source) is not None
    has_eval = EVAL_HINT.search(source) is not None
    has_constants = obfuscated or FOLD_HINT.search(source) is not None
    total = 0
    for _ in range(MAX_PASSES):
        changes = 0
        if has_eval:
            changes += EvalInliner(constants, bindings, parse).run(program)
        if inline_string_arrays is not None and obfuscated:
            changes += inline_string_arrays(program)
        if has_constants or changes:
            changes += Folder(constants, obfuscated).run(program)
        total += changes
        if not changes:
            break
    return total
