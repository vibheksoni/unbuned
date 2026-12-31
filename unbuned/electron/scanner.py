"""
A light JavaScript scanner for finding where brackets close.

It skips strings, template literals with their interpolations, comments and
regular expression literals, so a `}` inside any of them is never mistaken for
the end of a block. A `/` starts a regular expression when the code before it
cannot end an operand: after punctuation, an operator, the start of the text,
a keyword such as `return`, or a `}` that closes a block rather than an object
literal. After `++` or `--` it is division, since a literal cannot be
incremented. A `{` opens a block when it follows `)`, `=>`, `;`, another brace, the
start of the text or a keyword such as `else`; elsewhere it opens an object.
That is the rule minifiers rely on, and it is the only guess the scanner makes.
"""

import re

from .errors import ArchiveError

INTERESTING = re.compile(r'[{}()\[\]"\'`/]')
TEMPLATE_STOP = re.compile(r'[`\\$]')
REGEX_KEYWORDS = frozenset((
    'return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'new', 'delete', 'void', 'throw', 'instanceof',
    'yield', 'await',
))
OPERAND_END = re.compile(r'[\w$)\]}]')
WORD_BEFORE = re.compile(r'([\w$]+)\s*$')
BLOCK_KEYWORDS = frozenset(('else', 'do', 'try', 'finally'))
BLOCK_BEFORE = frozenset('){};')
OPENERS = {'{': '}', '(': ')', '[': ']'}
CLOSERS = frozenset('})]')
LOOKBACK = 24


def skip_string(text, start):
    """
    Index just past a quoted string.

    Args:
        text (str): Source text.
        start (int): Index of the opening quote.

    Returns:
        int: Index after the closing quote.
    """
    quote = text[start]
    index = start + 1
    end = len(text)
    while index < end:
        character = text[index]
        if character == '\\':
            index += 2
            continue
        if character == quote:
            return index + 1
        if character == '\n':
            raise ArchiveError('unterminated string at {}'.format(start))
        index += 1
    raise ArchiveError('unterminated string at {}'.format(start))


def skip_template(text, start):
    """
    Index just past a template literal, interpolations included.

    Args:
        text (str): Source text.
        start (int): Index of the opening backtick.

    Returns:
        int: Index after the closing backtick.
    """
    index = start + 1
    while True:
        found = TEMPLATE_STOP.search(text, index)
        if found is None:
            raise ArchiveError('unterminated template at {}'.format(start))
        index = found.start()
        character = text[index]
        if character == '\\':
            index += 2
        elif character == '`':
            return index + 1
        elif text.startswith('${', index):
            index = match_bracket(text, index + 1)
        else:
            index += 1


def skip_comment(text, start):
    """
    Index just past a comment.

    Args:
        text (str): Source text.
        start (int): Index of the slash that opens it.

    Returns:
        int: Index after the comment, or None when the slash opens no comment.
    """
    following = text[start + 1:start + 2]
    if following == '/':
        end = text.find('\n', start)
        return len(text) if end < 0 else end
    if following == '*':
        end = text.find('*/', start + 2)
        if end < 0:
            raise ArchiveError('unterminated comment at {}'.format(start))
        return end + 2
    return None


def previous_index(text, start):
    """
    Index of the last character before `start` that is not white space.

    Args:
        text (str): Source text.
        start (int): Where to look back from.

    Returns:
        int: The index, or -1 at the start of the text.
    """
    index = start - 1
    while index >= 0 and text[index] in ' \t\r\n':
        index -= 1
    return index


def opens_block(text, start):
    """
    Whether a `{` opens a block rather than an object literal.

    Args:
        text (str): Source text.
        start (int): Index of the brace.

    Returns:
        bool: True for a block.
    """
    index = previous_index(text, start)
    if index < 0 or text[index] in BLOCK_BEFORE:
        return True
    if text[index] == '>' and index > 0 and text[index - 1] == '=':
        return True
    word = WORD_BEFORE.search(text[max(0, index - LOOKBACK):index + 1])
    return word is not None and word.group(1) in BLOCK_KEYWORDS


def starts_regex(text, start, block_ends=()):
    """
    Whether a slash that opens no comment starts a regular expression.

    Args:
        text (str): Source text.
        start (int): Index of the slash.
        block_ends (set): Indexes of `}` characters known to close blocks.

    Returns:
        bool: True when the code before it cannot end an operand.
    """
    index = previous_index(text, start)
    if index < 0:
        return True
    if text[index] == '}':
        return index in block_ends
    if text[index] in '+-' and index > 0 and text[index - 1] == text[index]:
        return False
    if not OPERAND_END.match(text[index]):
        return True
    word = WORD_BEFORE.search(text[max(0, index - LOOKBACK):index + 1])
    return word is not None and word.group(1) in REGEX_KEYWORDS


def skip_regex(text, start):
    """
    Index just past a regular expression literal and its flags.

    Args:
        text (str): Source text.
        start (int): Index of the opening slash.

    Returns:
        int: Index after the flags.
    """
    index = start + 1
    end = len(text)
    in_class = False
    while index < end:
        character = text[index]
        if character == '\\':
            index += 2
            continue
        if character == '\n':
            raise ArchiveError('unterminated regular expression at {}'.format(start))
        if character == '[':
            in_class = True
        elif character == ']':
            in_class = False
        elif character == '/' and not in_class:
            index += 1
            while index < end and (text[index].isalnum() or text[index] in '_$'):
                index += 1
            return index
        index += 1
    raise ArchiveError('unterminated regular expression at {}'.format(start))


def match_bracket(text, start):
    """
    Index just past the bracket that closes the one at `start`.

    Args:
        text (str): Source text.
        start (int): Index of `{`, `(` or `[`.

    Returns:
        int: Index after the matching closer.

    Raises:
        ArchiveError: When the brackets do not balance.
    """
    stack = [(OPENERS[text[start]], False)]
    block_ends = set()
    index = start + 1
    while stack:
        found = INTERESTING.search(text, index)
        if found is None:
            raise ArchiveError('unbalanced bracket at {}'.format(start))
        index = found.start()
        character = text[index]
        if character in OPENERS:
            stack.append((OPENERS[character], character == '{' and opens_block(text, index)))
            index += 1
        elif character in CLOSERS:
            closer, block = stack.pop()
            if closer != character:
                raise ArchiveError('mismatched bracket at {}'.format(index))
            if block:
                block_ends.add(index)
            index += 1
        elif character == '"' or character == "'":
            index = skip_string(text, index)
        elif character == '`':
            index = skip_template(text, index)
        else:
            after = skip_comment(text, index)
            if after is not None:
                index = after
            elif starts_regex(text, index, block_ends):
                index = skip_regex(text, index)
            else:
                index += 1
    return index


def string_literals(text):
    """
    Every string and template literal of a script, in order.

    Comments and regular expressions are skipped, and a template counts as one
    literal with its `${}` parts included.

    Args:
        text (str): Source text.

    Yields:
        tuple: (start, end) of each literal, quotes included.
    """
    block_ends = set()
    stack = []
    index = 0
    length = len(text)
    while index < length:
        found = INTERESTING.search(text, index)
        if found is None:
            return
        index = found.start()
        character = text[index]
        try:
            if character in OPENERS:
                stack.append(character == '{' and opens_block(text, index))
                index += 1
            elif character in CLOSERS:
                if stack and stack.pop():
                    block_ends.add(index)
                index += 1
            elif character == '"' or character == "'" or character == '`':
                end = skip_string(text, index) if character != '`' else skip_template(text, index)
                yield index, end
                index = end
            else:
                after = skip_comment(text, index)
                if after is not None:
                    index = after
                elif starts_regex(text, index, block_ends):
                    index = skip_regex(text, index)
                else:
                    index += 1
        except ArchiveError:
            index += 1
