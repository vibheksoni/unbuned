"""
A JavaScript formatter, deobfuscator and deminifier in pure Python.

`format_js` decodes packed and encoded input, parses it, inlines eval
payloads and hidden strings, undoes the rewrites minifiers make, and prints
it in the layout Prettier uses. Nothing runs the code, and nothing outside
the standard library is needed.
"""

import sys

from .deminify import deminify
from .doc import render
from .errors import ParseError
from .parser import parse
from .printer import Printer
from .scope import rename_parameter
from .unpack import unpack_program, unpack_text

RECURSION_LIMIT = 200000


def rename_wrapper(program, parameter_names):
    """
    Rename the parameters of a program that is one function declaration.

    Args:
        program (dict): The Program node.
        parameter_names (list): For each parameter position, candidate names in order of preference.

    Returns:
        list: The name each parameter ended up with.
    """
    body = program['body']
    if len(body) != 1 or body[0]['type'] != 'FunctionDeclaration':
        return []
    function = body[0]
    chosen = []
    for index, candidates in enumerate(parameter_names):
        if index >= len(function['params']):
            break
        for candidate in candidates:
            if rename_parameter(function, index, candidate):
                break
        param = function['params'][index]
        chosen.append(param['name'] if param['type'] == 'Identifier' else None)
    return chosen


def format_js(source, indent='  ', width=100, readable=True, parameter_names=None):
    """
    Format JavaScript source.

    Args:
        source (str): JavaScript text.
        indent (str): Text of one indentation level.
        width (int): Line width to fit code in, 0 for no limit.
        readable (bool): Whether to deobfuscate and undo minification before printing.
        parameter_names (list|None): When the source is one function declaration, candidate names for
            each of its parameters, such as `[('module',), ('exports',), ('require', '__webpack_require__')]`.

    Returns:
        str: The formatted text, without a trailing newline.

    Raises:
        ParseError: When the source is not JavaScript the parser understands.
    """
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, RECURSION_LIMIT))
    try:
        if readable:
            source = unpack_text(source)
        program, bindings = parse(source)
        if readable:
            unpack_program(program, bindings, source, parse)
            deminify(program, bindings)
        if parameter_names:
            rename_wrapper(program, parameter_names)
        document = Printer().program(program)
        return render(document, width if width > 0 else sys.maxsize, indent)
    finally:
        sys.setrecursionlimit(limit)


__all__ = ['ParseError', 'format_js']
