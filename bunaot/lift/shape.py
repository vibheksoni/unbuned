"""
Rewrite branches into the shorter forms a person would write.

Nested tests that guard the same code become `&&` and `||` chains, and a
branch whose arms only pick a value becomes a conditional expression:
`if (c) { x = a; } else { x = b; }` is `x = c ? a : b;` and
`if (c) { return a; } return b;` is `return c ? a : b;`. Short-circuit
operators evaluate their right side only when the nested test would have
run, so the rewrites keep the order of every effect.
"""

from .conditions import INVERSE
from .ir import Assign, Binary, Conditional, Do, If, Literal, Name, Return
from .structure import negate

CONDITIONAL_LIMIT = 100
MERGE_LIMIT = 8


def lines_of(block):
    """
    Printed form of a block's statements, for comparing arms.

    Args:
        block (Block): The block, or None.

    Returns:
        tuple: Its lines; empty for a missing block.
    """
    if block is None:
        return ()
    lines = []
    for statement in block.statements:
        lines.extend(statement.lines(''))
    return tuple(lines)


def only_if(block):
    """
    The `if` a block consists of.

    Args:
        block (Block): The block, or None.

    Returns:
        If: The single statement when it is an `if`, else None.
    """
    if block is not None and len(block.statements) == 1 and isinstance(block.statements[0], If):
        return block.statements[0]
    return None


def merge_tests(statement):
    """
    Fold one nested test of an `if` into its condition.

    `if (a) { if (b) X else Y } else Y` becomes `if (a && b) X else Y`, and
    `if (a) X else { if (b) X else Y }` becomes `if (a || b) X else Y`.

    Args:
        statement (If): The outer `if`, changed in place.

    Returns:
        bool: Whether it changed.
    """
    inner = only_if(statement.then)
    if inner is not None and lines_of(inner.otherwise) == lines_of(statement.otherwise):
        statement.test = Binary('&&', statement.test, inner.test)
        statement.then = inner.then
        return True
    inner = only_if(statement.otherwise)
    if inner is not None and lines_of(inner.then) == lines_of(statement.then):
        statement.test = Binary('||', statement.test, inner.test)
        statement.otherwise = inner.otherwise
        return True
    return False


def assigned(block):
    """
    The plain assignment a block consists of.

    Args:
        block (Block): The block, or None.

    Returns:
        Assign: The assignment of a name, else None.
    """
    if block is None or len(block.statements) != 1:
        return None
    statement = block.statements[0]
    if not isinstance(statement, Do):
        return None
    expression = statement.expression
    if isinstance(expression, Assign) and expression.operator == '=' and isinstance(expression.target, Name):
        return expression
    return None


def returned(block):
    """
    The value a block that only returns gives back.

    Args:
        block (Block): The block, or None.

    Returns:
        Node: The returned value, else None.
    """
    if block is not None and len(block.statements) == 1 and isinstance(block.statements[0], Return):
        return block.statements[0].value
    return None


def choose(test, yes, no):
    """
    The value `test ? yes : no`, as a plain condition when it picks true or false.

    Args:
        test (Node): Condition.
        yes (Node): Value when true.
        no (Node): Value when false.

    Returns:
        Node: The expression, or None when it would print too long.
    """
    if isinstance(test, Binary) and test.operator in INVERSE and isinstance(yes, Literal) and isinstance(no, Literal):
        if yes.value is True and no.value is False:
            return test
        if yes.value is False and no.value is True:
            return negate(test)
    value = Conditional(test, yes, no)
    if len(value.render(0)) > CONDITIONAL_LIMIT:
        return None
    return value


def pick_value(statements, index):
    """
    Turn the `if` at an index into a conditional expression when its arms only pick a value.

    Args:
        statements (list): Statements of a block, changed in place.
        index (int): Position of the `if`.

    Returns:
        bool: Whether it changed.
    """
    statement = statements[index]
    then_assign = assigned(statement.then)
    other_assign = assigned(statement.otherwise)
    if then_assign is not None and other_assign is not None and then_assign.target.name == other_assign.target.name:
        value = choose(statement.test, then_assign.value, other_assign.value)
        if value is not None:
            statements[index] = Do(Assign(then_assign.target, value))
            return True
        return False
    yes = returned(statement.then)
    if yes is None:
        return False
    if statement.otherwise is not None:
        no = returned(statement.otherwise)
        end = index + 1
    elif index + 1 < len(statements) and isinstance(statements[index + 1], Return):
        no = statements[index + 1].value
        end = index + 2
    else:
        return False
    if no is None:
        return False
    value = choose(statement.test, yes, no)
    if value is None:
        return False
    statements[index:end] = [Return(value)]
    return True


def reshape(blocks):
    """
    Rewrite nested tests and value-picking branches in every block.

    Args:
        blocks (list): Blocks under the body, descendants first, changed in place.
    """
    for block in blocks:
        statements = block.statements
        index = 0
        while index < len(statements):
            statement = statements[index]
            if isinstance(statement, If):
                merges = 0
                while merges < MERGE_LIMIT and merge_tests(statement):
                    merges += 1
                if pick_value(statements, index):
                    continue
            index += 1

