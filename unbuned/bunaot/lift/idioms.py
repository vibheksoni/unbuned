"""
Rewrite engine idioms in lifted code into the JavaScript they implement.

Compiled code tests values with masks the instance holds. A value ANDed
with the instance's not-undefined-or-null mask is nonzero exactly when the
value is neither undefined nor null, so the test reads as `value != null`.
A negation of a comparison is folded into the inverse comparison.
"""

from .cleanup import children
from .conditions import INVERSE
from .ir import Binary, Literal, Raw, Unary
from .type_tests import replace_type_tests

NOT_UNDEFINED_OR_NULL = '$instance.notUndefinedOrNullMask'


def is_mask(node, text):
    """
    Whether a node is the instance mask with the given text.

    Args:
        node (Node): The node.
        text (str): Text of the mask.

    Returns:
        bool: True for that mask.
    """
    return isinstance(node, Raw) and node.value == text


def rewrite_node(node):
    """
    The JavaScript form of one node whose children are already rewritten.

    Args:
        node (Node): The node.

    Returns:
        Node: The rewritten node, or the node itself.
    """
    if isinstance(node, Binary) and node.operator == '&':
        if is_mask(node.left, NOT_UNDEFINED_OR_NULL):
            return Binary('!=', node.right, Literal(None))
        if is_mask(node.right, NOT_UNDEFINED_OR_NULL):
            return Binary('!=', node.left, Literal(None))
    if isinstance(node, Unary) and node.operator == '!':
        operand = node.operand
        if isinstance(operand, Binary) and operand.operator in INVERSE:
            return Binary(INVERSE[operand.operator], operand.left, operand.right)
    return node


def rewrite(item):
    """
    Rewrite every idiom under an IR item: header tests first, then children before parents.

    Args:
        item (object): A node or statement, changed in place.
    """
    replace_type_tests(item)
    rewrite_children(item)


def rewrite_children(item):
    """
    Rewrite the idioms under an IR item, children before parents.

    Args:
        item (object): A node or statement, changed in place.
    """
    for holder, attribute, index, child in children(item):
        if holder is None:
            continue
        rewrite_children(child)
        replaced = rewrite_node(child)
        if replaced is child:
            continue
        if index is None:
            setattr(holder, attribute, replaced)
        else:
            getattr(holder, attribute)[index] = replaced
