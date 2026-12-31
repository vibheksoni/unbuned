"""
A JavaScript parser producing ESTree-shaped dict nodes.
"""

from .parser_base import ParserBase
from .parser_expressions import ExpressionParser
from .parser_statements import StatementParser


class Parser(StatementParser, ExpressionParser, ParserBase):
    """
    Parser for scripts and modules up to ES2024, without JSX or TypeScript.
    """


def parse(source):
    """
    Parse a source text.

    Args:
        source (str): JavaScript text.

    Returns:
        tuple: (Program node, set of every name a declaration binds).
    """
    parser = Parser(source)
    return parser.parse_program(), parser.bindings
