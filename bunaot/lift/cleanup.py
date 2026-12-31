"""
Tidy a lifted function body.

Temporaries used once are folded into the statement that uses them when that
statement comes right after; unused temporaries keep only their effect.
Variables written at joins that nothing reads are dropped with their writes
and declarations.
"""

from .ir import Assign, Block, Declare, Do, If, Jump, Loop, Name, Node, Return, Statement, Throw, TryCatch
from .shape import reshape
from .structure import negate

FOLD_PASSES = 3


def children(item):
    """
    Nodes and statements directly inside an IR item.

    Args:
        item (object): A node or statement.

    Returns:
        list: (holder, attribute, index or None, child) entries.
    """
    found = []
    for attribute, value in vars(item).items():
        if isinstance(value, (Node, Statement)):
            found.append((item, attribute, None, value))
        elif isinstance(value, list):
            for index, element in enumerate(value):
                if isinstance(element, (Node, Statement)):
                    found.append((item, attribute, index, element))
                elif isinstance(element, tuple):
                    for part in element:
                        if isinstance(part, (Node, Statement)):
                            found.append((None, None, None, part))
    return found


def subclasses(base):
    """
    Every class derived from a class, the class included.

    Args:
        base (type): The class.

    Returns:
        set: The classes.
    """
    found = {base}
    pending = [base]
    while pending:
        for derived in pending.pop().__subclasses__():
            if derived not in found:
                found.add(derived)
                pending.append(derived)
    return found


IR_TYPES = frozenset(subclasses(Node) | subclasses(Statement))


def survey(body):
    """
    Gather the blocks and the name reads under a body in one traversal.

    Args:
        body (Block): Function body.

    Returns:
        tuple: (blocks with descendants before ancestors, name to read count).
    """
    blocks = []
    counts = {}
    stack = [body]
    kinds = IR_TYPES
    while stack:
        item = stack.pop()
        kind = type(item)
        if kind is Name:
            counts[item.name] = counts.get(item.name, 0) + 1
            continue
        if kind is Block:
            blocks.append(item)
        elif kind is Assign and type(item.target) is Name:
            stack.append(item.value)
            continue
        for value in item.__dict__.values():
            value_kind = type(value)
            if value_kind in kinds:
                stack.append(value)
            elif value_kind is list:
                for element in value:
                    element_kind = type(element)
                    if element_kind in kinds:
                        stack.append(element)
                    elif element_kind is tuple:
                        stack.extend(part for part in element if type(part) in kinds)
    blocks.reverse()
    return blocks, counts


def count_reads(body):
    """
    How often each name is read.

    Args:
        body (Block): Function body.

    Returns:
        dict: Name to read count; names only assigned are left out.
    """
    return survey(body)[1]


def replace_name(item, name, value):
    """
    Replace the first read of a name under an item.

    Args:
        item (object): Statement or node to search.
        name (str): Name to replace.
        value (Node): Replacement.

    Returns:
        bool: True when a read was replaced.
    """
    for holder, attribute, index, child in children(item):
        if holder is None:
            continue
        if isinstance(child, Name) and child.name == name and not (isinstance(holder, Assign) and attribute == 'target'):
            if index is None:
                setattr(holder, attribute, value)
            else:
                getattr(holder, attribute)[index] = value
            return True
        if isinstance(child, (Block, Loop, If, TryCatch)):
            continue
        if replace_name(child, name, value):
            return True
    return False


def declaration_counts(blocks):
    """
    How often each name is declared with a value.

    Args:
        blocks (list): Blocks under the body.

    Returns:
        dict: Name to the number of declarations.
    """
    counts = {}
    for block in blocks:
        for statement in block.statements:
            if isinstance(statement, Declare) and statement.value is not None:
                counts[statement.name] = counts.get(statement.name, 0) + 1
    return counts


def uses_after(statements, index, name):
    """
    Reads of a name in the statements after a declaration in its block.

    A name declared more than once, as copies of the same code do, is
    counted in the scope of each declaration only.

    Args:
        statements (list): Statements of the block.
        index (int): Position of the declaration.
        name (str): Declared name.

    Returns:
        int: The number of reads.
    """
    return count_reads(Block(statements[index + 1:])).get(name, 0)


def fold_temporaries(body, blocks, reads):
    """
    Fold single-use temporaries forward and strip unused ones.

    Args:
        body (Block): Function body, changed in place.
        blocks (list): Blocks under the body.
        reads (dict): Name read counts of the body.
    """
    for passes in range(FOLD_PASSES):
        changed = False
        if passes:
            reads = count_reads(body)
        declared = declaration_counts(blocks)
        for block in blocks:
            statements = block.statements
            index = 0
            while index < len(statements):
                statement = statements[index]
                if isinstance(statement, Declare) and statement.value is not None and statement.keyword == 'const':
                    uses = reads.get(statement.name, 0)
                    if uses > 1 and declared.get(statement.name, 0) > 1:
                        uses = uses_after(statements, index, statement.name)
                    if uses == 0:
                        if statement.value.pure:
                            del statements[index]
                        else:
                            statements[index] = Do(statement.value)
                        changed = True
                        continue
                    if uses == 1 and index + 1 < len(statements):
                        following = statements[index + 1]
                        if isinstance(following, (Declare, Do, Return, Throw, If)) and replace_name(following, statement.name, statement.value):
                            del statements[index]
                            changed = True
                            continue
                index += 1
        if not changed:
            return


def fold_final_writes(blocks):
    """
    Return or throw a value directly instead of through a join variable.

    `r_rax = v; return r_rax;` becomes `return v;`: the path ends, so no
    other read of the variable can see this write.

    Args:
        blocks (list): Blocks under the body, changed in place.
    """
    for block in blocks:
        statements = block.statements
        if len(statements) < 2:
            continue
        last = statements[-1]
        write = statements[-2]
        if not isinstance(last, (Return, Throw)) or not isinstance(write, Do) or not isinstance(write.expression, Assign):
            continue
        target = write.expression.target
        value = getattr(last, 'value', None)
        if isinstance(target, Name) and target.name.startswith('r_') and isinstance(value, Name) and value.name == target.name:
            last.value = write.expression.value
            del statements[-2]


def drop_dead_variables(blocks, reads):
    """
    Remove join variables that are written but never read.

    Args:
        blocks (list): Blocks under the body, changed in place.
        reads (dict): Name read counts of the body.
    """
    for block in blocks:
        kept = []
        for statement in block.statements:
            if isinstance(statement, Do) and isinstance(statement.expression, Assign) and isinstance(statement.expression.target, Name):
                name = statement.expression.target.name
                if name.startswith('r_') and not reads.get(name):
                    if not statement.expression.value.pure:
                        kept.append(Do(statement.expression.value))
                    continue
            if isinstance(statement, Declare) and statement.value is None and statement.name.startswith('r_') and not reads.get(statement.name):
                continue
            kept.append(statement)
        block.statements = kept


def drop_empty_branches(blocks):
    """
    Remove `if` statements whose branches are both empty.

    Blocks come with descendants first, so a branch emptied by this pass is
    seen empty when its own `if` is reached.

    Args:
        blocks (list): Blocks under the body, changed in place.
    """
    for block in blocks:
        kept = []
        for statement in block.statements:
            if isinstance(statement, If) and not statement.then.statements and (statement.otherwise is None or not statement.otherwise.statements):
                continue
            if isinstance(statement, If) and statement.otherwise is not None and not statement.otherwise.statements:
                statement.otherwise = None
            if isinstance(statement, If) and not statement.then.statements and statement.otherwise is not None:
                statement = If(negate(statement.test), statement.otherwise)
            kept.append(statement)
        block.statements = kept


def drop_unreachable(blocks):
    """
    Remove statements that follow a `return`, `throw` or jump in the same block.

    Args:
        blocks (list): Blocks under the body, changed in place.
    """
    for block in blocks:
        for index, statement in enumerate(block.statements):
            if isinstance(statement, (Return, Throw, Jump)):
                del block.statements[index + 1:]
                break


def text_of(statements):
    """
    Printed form of statements, for comparing them.

    Args:
        statements (list): Statements.

    Returns:
        tuple: Their lines.
    """
    lines = []
    for statement in statements:
        lines.extend(statement.lines(''))
    return tuple(lines)


def ends_path(statements):
    """
    Whether statements end with a return or throw.

    Args:
        statements (list): Statements.

    Returns:
        bool: True when control never falls out of them.
    """
    return bool(statements) and isinstance(statements[-1], (Return, Throw))


def test_effect(test):
    """
    Statements that keep the effect of a test whose branches are merged.

    Args:
        test (Node): The test.

    Returns:
        list: Nothing for a pure test, else the test as an expression statement.
    """
    return [] if test.pure else [Do(test)]


def hoist_after_exits(blocks):
    """
    Move the other arm of an `if` whose one arm ends the path after the `if`.

    `if (a) { return; } else { X }` becomes `if (a) { return; } X`, and
    `if (a) { X } else { throw e; }` becomes `if (!a) { throw e; } X`.

    Args:
        blocks (list): Blocks under the body, changed in place.
    """
    for block in blocks:
        statements = block.statements
        index = 0
        while index < len(statements):
            statement = statements[index]
            if isinstance(statement, If) and statement.otherwise is not None:
                then = statement.then.statements
                otherwise = statement.otherwise.statements
                if ends_path(then):
                    statements[index:index + 1] = [If(statement.test, statement.then)] + list(otherwise)
                elif ends_path(otherwise):
                    statements[index:index + 1] = [If(negate(statement.test), statement.otherwise)] + list(then)
            index += 1


def merge_identical_branches(blocks):
    """
    Collapse branches that do the same as the code they choose between.

    An `if` whose arms print the same becomes one copy of them, and an `if`
    without `else` whose arm ends the path and prints the same as the rest of
    its block is dropped.

    Args:
        blocks (list): Blocks under the body, descendants first, changed in place.
    """
    for block in blocks:
        statements = block.statements
        index = len(statements) - 1
        while index >= 0:
            statement = statements[index]
            if isinstance(statement, If):
                then = statement.then.statements
                if statement.otherwise is not None:
                    otherwise = statement.otherwise.statements
                    if len(then) == len(otherwise) and text_of(then) == text_of(otherwise):
                        statements[index:index + 1] = test_effect(statement.test) + list(then)
                else:
                    rest = statements[index + 1:]
                    if ends_path(then) and len(then) == len(rest) and text_of(then) == text_of(rest):
                        statements[index:index + 1] = test_effect(statement.test)
            index -= 1


def clean(body):
    """
    Tidy a function body.

    Args:
        body (Block): Function body, changed in place.

    Returns:
        Block: The same body.
    """
    blocks = survey(body)[0]
    drop_unreachable(blocks)
    fold_final_writes(blocks)
    drop_dead_variables(blocks, count_reads(body))
    fold_temporaries(body, blocks, count_reads(body))
    drop_dead_variables(blocks, count_reads(body))
    drop_empty_branches(blocks)
    hoist_after_exits(blocks)
    merge_identical_branches(blocks)
    reshape(blocks)
    drop_dead_variables(blocks, count_reads(body))
    return body
