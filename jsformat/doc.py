"""
Layout documents and the printer that fits them to a line width.

This is the algorithm Prettier uses, after Wadler's "prettier printer". A
document is a string, a list of documents, or one of the commands below. A
group is printed flat on one line when it fits in the remaining width and
broken otherwise; a broken group turns its lines into newlines, and nested
groups make the same choice again. A hard line always breaks, so a group that
holds one can never be flat.
"""


class Group(object):
    """
    Contents printed flat when they fit, broken otherwise.
    """

    __slots__ = ('contents', 'broken')

    def __init__(self, contents, broken=False):
        """
        Make a group.

        Args:
            contents (object): The document.
            broken (bool): Whether to break it even when it fits.
        """
        self.contents = contents
        self.broken = broken


class Indent(object):
    """
    Contents whose line breaks are indented one level more.
    """

    __slots__ = ('contents',)

    def __init__(self, contents):
        """
        Make an indented document.

        Args:
            contents (object): The document.
        """
        self.contents = contents


class Line(object):
    """
    A possible line break.
    """

    __slots__ = ('flat', 'hard')

    def __init__(self, flat, hard=False):
        """
        Make a line.

        Args:
            flat (str): Text printed in place of the break when the group is flat.
            hard (bool): Whether it always breaks.
        """
        self.flat = flat
        self.hard = hard


class IfBreak(object):
    """
    Different text for the broken and the flat layout of the enclosing group.
    """

    __slots__ = ('broken', 'flat')

    def __init__(self, broken, flat=''):
        """
        Make a choice.

        Args:
            broken (object): Document for the broken layout.
            flat (object): Document for the flat layout.
        """
        self.broken = broken
        self.flat = flat


class Fill(object):
    """
    Items separated by lines, broken only where the next item would not fit.
    """

    __slots__ = ('parts',)

    def __init__(self, parts):
        """
        Make a fill.

        Args:
            parts (list): Alternating items and Line separators, starting and ending with an item.
        """
        self.parts = parts


LINE = Line(' ')
SOFTLINE = Line('')
HARDLINE = Line('', True)
BREAK = 1
FLAT = 0


def group(contents, broken=False):
    """
    Make a group.

    Args:
        contents (object): The document.
        broken (bool): Whether to break it even when it fits.

    Returns:
        Group: The group.
    """
    return Group(contents, broken)


def indent(contents):
    """
    Indent a document's line breaks.

    Args:
        contents (object): The document.

    Returns:
        Indent: The indented document.
    """
    return Indent(contents)


def join(separator, items):
    """
    Put a separator between documents.

    Args:
        separator (object): The separator document.
        items (list): The documents.

    Returns:
        list: The joined document.
    """
    joined = []
    for index, item in enumerate(items):
        if index:
            joined.append(separator)
        joined.append(item)
    return joined


def fits(command, rest, width, must_be_flat):
    """
    Whether a document fits in the remaining width.

    The text after it, up to the next line break in the rest of the output,
    counts too, so `foo(` is only flat when `)` and what follows still fit.

    Args:
        command (tuple): (indent, mode, document) to measure.
        rest (list): The printer's stack of later commands.
        width (int): Columns left on the line.
        must_be_flat (bool): Whether broken groups inside count as flat.

    Returns:
        bool: True when it fits.
    """
    rest_index = len(rest)
    stack = [(command[1], command[2])]
    while width >= 0:
        if not stack:
            if rest_index == 0:
                return True
            rest_index -= 1
            entry = rest[rest_index]
            stack.append((entry[1], entry[2]))
            continue
        mode, doc = stack.pop()
        if doc.__class__ is str:
            width -= len(doc)
        elif doc.__class__ is list:
            for item in reversed(doc):
                stack.append((mode, item))
        elif doc.__class__ is Line:
            if mode == BREAK or doc.hard:
                return True
            width -= len(doc.flat)
        elif doc.__class__ is Group:
            if must_be_flat and doc.broken:
                return False
            stack.append((BREAK if doc.broken else mode, doc.contents))
        elif doc.__class__ is Indent:
            stack.append((mode, doc.contents))
        elif doc.__class__ is IfBreak:
            stack.append((mode, doc.broken if mode == BREAK else doc.flat))
        elif doc.__class__ is Fill:
            for item in reversed(doc.parts):
                stack.append((mode, item))
    return False


def propagate_breaks(doc):
    """
    Break every group that holds a hard line or a broken group.

    Args:
        doc (object): The document, whose groups are updated in place.
    """
    exit_marker = object()
    open_groups = [False]
    stack = [doc]
    while stack:
        item = stack.pop()
        if item is exit_marker:
            closed = stack.pop()
            broken = open_groups.pop() or closed.broken
            if broken:
                closed.broken = True
                open_groups[-1] = True
            continue
        kind = item.__class__
        if kind is str:
            continue
        if kind is list:
            stack.extend(item)
        elif kind is Line:
            if item.hard:
                open_groups[-1] = True
        elif kind is Group:
            open_groups.append(False)
            stack.append(item)
            stack.append(exit_marker)
            stack.append(item.contents)
        elif kind is Indent:
            stack.append(item.contents)
        elif kind is IfBreak:
            stack.append(item.broken)
            stack.append(item.flat)
        elif kind is Fill:
            stack.extend(item.parts)


def render(doc, width=100, indent_text='  '):
    """
    Print a document.

    Args:
        doc (object): The document.
        width (int): Line width to fit groups in.
        indent_text (str): Text of one indentation level.

    Returns:
        str: The text, with trailing spaces removed from every line.
    """
    propagate_breaks(doc)
    out = []
    column = 0
    indents = ['']
    stack = [(0, BREAK, doc)]
    while stack:
        level, mode, item = stack.pop()
        kind = item.__class__
        if kind is str:
            if item:
                out.append(item)
                newline = item.rfind('\n')
                column = len(item) - newline - 1 if newline >= 0 else column + len(item)
        elif kind is list:
            for part in reversed(item):
                stack.append((level, mode, part))
        elif kind is Line:
            if mode == FLAT and not item.hard:
                if item.flat:
                    out.append(item.flat)
                    column += len(item.flat)
                continue
            while out and out[-1].endswith(' '):
                stripped = out[-1].rstrip(' ')
                if stripped:
                    out[-1] = stripped
                    break
                out.pop()
            while len(indents) <= level:
                indents.append(indents[-1] + indent_text)
            out.append('\n')
            out.append(indents[level])
            column = len(indents[level])
        elif kind is Group:
            if mode == FLAT and not item.broken:
                stack.append((level, FLAT, item.contents))
            elif not item.broken and fits((level, FLAT, item.contents), stack, width - column, False):
                stack.append((level, FLAT, item.contents))
            else:
                stack.append((level, BREAK, item.contents))
        elif kind is Indent:
            stack.append((level + 1, mode, item.contents))
        elif kind is IfBreak:
            stack.append((level, mode, item.broken if mode == BREAK else item.flat))
        elif kind is Fill:
            while len(indents) <= level:
                indents.append(indents[-1] + indent_text)
            render_fill(item.parts, level, mode, stack, width - column, width - len(indents[level]))
    return ''.join(out)


def render_fill(parts, level, mode, stack, remaining, fresh):
    """
    Push the commands for a fill, choosing each separator by what follows it.

    Args:
        parts (list): Alternating items and separators.
        level (int): Indentation level.
        mode (int): Mode of the enclosing group.
        stack (list): The printer's command stack, extended in place.
        remaining (int): Columns left on the current line.
        fresh (int): Columns left on a new line at this indentation.
    """
    if mode == FLAT:
        stack.append((level, FLAT, list(parts)))
        return
    commands = []
    width = remaining
    for index in range(0, len(parts), 2):
        content = parts[index]
        content_flat = fits((level, FLAT, content), [], width, True)
        commands.append((level, FLAT if content_flat else BREAK, content))
        width -= measure(content) if content_flat else width
        if index + 1 >= len(parts):
            break
        separator = parts[index + 1]
        following = parts[index + 2]
        pair_fits = fits((level, FLAT, [separator, following]), [], width, True)
        if pair_fits:
            commands.append((level, FLAT, separator))
            width -= len(separator.flat) if separator.__class__ is Line else 0
        else:
            commands.append((level, BREAK, separator))
            width = fresh
    for command in reversed(commands):
        stack.append(command)


def measure(doc):
    """
    Flat width of a document.

    Args:
        doc (object): The document.

    Returns:
        int: Columns it takes on one line.
    """
    total = 0
    stack = [doc]
    while stack:
        item = stack.pop()
        kind = item.__class__
        if kind is str:
            total += len(item)
        elif kind is list:
            stack.extend(item)
        elif kind is Line:
            total += len(item.flat)
        elif kind is Group or kind is Indent:
            stack.append(item.contents)
        elif kind is IfBreak:
            stack.append(item.flat)
        elif kind is Fill:
            stack.extend(item.parts)
    return total
