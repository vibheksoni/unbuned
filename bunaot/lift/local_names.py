"""
Readable names for the generated locals of a lifted function.

Parameters, temporaries, join variables and closure captures are named from
the code around them: the property they are read from, the constructor or
call that made them, the key they are stored under, the role they play in a
return or in a loop guard. A variable is renamed only when the strongest
evidence it has agrees on one name, and a name that would clash with anything
the function already uses gets a numeric suffix.
"""

import re

from .ir import (
    RESERVED_WORDS, ArrayLiteral, Assign, Binary, Call, Declare, Function, If, Jump, Literal, Loop, Member, Name, Node,
    ObjectLiteral, Raw, Return, Statement, TryCatch, Unary,
)

RENAMABLE = re.compile(r'^(?:t[0-9]+|a[0-9]+|c[0-9]+|v[0-9]+|r_[A-Za-z0-9]+)$')
GENERATED = re.compile(r'^(?:[atcvf][0-9]+|r_.*|_[0-9a-fA-F]+)$')
CAMEL = re.compile(r'^[a-z][A-Za-z0-9]*$')
GETTER = re.compile(r'^get([A-Z][A-Za-z0-9]*)$')
ERROR_TYPE = re.compile(r'^(?:[A-Z][A-Za-z]*)?Error$')
TOKEN = re.compile(r'(?<![\w$.])[A-Za-z_$][\w$]*')
DIGITS = re.compile(r'[0-9]+$')
GENERIC = frozenset(('type', 'name', 'value', 'data', 'key', 'length'))
FREE_NAMES = frozenset(('NaN', 'Infinity', 'arguments', 'callee', 'eval', 'globalThis', 'undefined'))
RESERVED = RESERVED_WORDS | FREE_NAMES
CONSTRUCTED = {'Map': 'map', 'Set': 'set', 'Promise': 'promise'}
COMPARISONS = frozenset(('<', '<=', '>', '>=', '==', '!=', '===', '!=='))
LOOP_STEMS = ('i', 'j', 'k', 'l', 'm', 'n')
RANK_PROPERTY = 1
RANK_CONSTRUCTION = 2
RANK_LOOP = 3
RANK_STORE = 4
RANK_RETURN = 5


class Survey(object):
    """
    Facts about the locals of one body, gathered in one walk.
    """

    def __init__(self, parameters):
        """
        Start an empty survey.

        Args:
            parameters (list): Parameter names of the function.
        """
        self.identifiers = set(parameters)
        self.names = {}
        self.reads = {}
        self.declares = {}
        self.catches = {}
        self.writes = {}
        self.stores = {}
        self.returns = {}
        self.guards = {}
        self.raws = []

    def note_name(self, node, read):
        """
        Record a variable node.

        Args:
            node (Name): The node.
            read (bool): Whether the node reads the variable.
        """
        name = node.name
        self.identifiers.add(name)
        self.names.setdefault(name, []).append(node)
        if read:
            self.reads[name] = self.reads.get(name, 0) + 1

    def note_raw(self, node):
        """
        Record the identifiers in an opaque expression.

        Args:
            node (Raw): The node, whose text may name variables.
        """
        tokens = TOKEN.findall(node.value)
        self.identifiers.update(tokens)
        generated = [token for token in tokens if RENAMABLE.match(token)]
        if generated:
            self.raws.append(node)
            for token in generated:
                self.reads[token] = self.reads.get(token, 0) + 1

    def note_declare(self, node, depth, stack):
        """
        Record a declaration and the value it starts with.

        Args:
            node (Declare): The declaration.
            depth (int): Number of loops around it.
            stack (list): Pending (item, depth) pairs, extended with the value.
        """
        self.identifiers.add(node.name)
        self.declares.setdefault(node.name, []).append(node)
        if node.value is not None:
            self.add_write(node.name, '=', node.value)
            stack.append((node.value, depth))

    def note_return(self, value):
        """
        Record a returned variable.

        Args:
            value (Node): The returned expression.
        """
        if type(value) is Name:
            name = value.name
        elif type(value) is Raw and RENAMABLE.match(value.value):
            name = value.value
        else:
            return
        self.returns[name] = self.returns.get(name, 0) + 1

    def note_loop(self, node, depth):
        """
        Record the variables compared in a loop test or in a leading break guard.

        Args:
            node (Loop): The loop.
            depth (int): Number of loops around the loop.
        """
        tests = [node.test] if node.test is not None else []
        tests.extend(statement.test for statement in node.body.statements if is_break_guard(statement))
        for test in tests:
            for name in comparison_names(test):
                self.guards.setdefault(name, set()).add(depth)

    def note_catch(self, node):
        """
        Record a catch clause and its parameter.

        Args:
            node (TryCatch): The clause.
        """
        self.identifiers.add(node.name)
        self.catches.setdefault(node.name, []).append(node)

    def add_write(self, name, operator, value):
        """
        Record an assignment to a variable.

        Args:
            name (str): The variable.
            operator (str): The assignment operator.
            value (Node): The assigned expression.
        """
        self.writes.setdefault(name, []).append((operator, value))

    def add_store(self, name, key):
        """
        Record a variable stored under a property key.

        Args:
            name (str): The stored variable.
            key (str): The usable key, or None when the key gives no name.
        """
        self.stores.setdefault(name, []).append(key)


def usable_name(text):
    """
    A property key or call name that can name a variable.

    Args:
        text (str): Candidate name, or None.

    Returns:
        str: The text when it is camelCase, longer than one letter and not generic, reserved or generated, else None.
    """
    if text is None or len(text) < 2 or not CAMEL.match(text) or text in GENERIC or text in RESERVED or GENERATED.match(text):
        return None
    return text


def member_key(node):
    """
    The static key of a property read or store.

    Args:
        node (Member): The property access.

    Returns:
        str: The key, or None when it is computed.
    """
    key = node.key
    if isinstance(key, Literal) and isinstance(key.value, str):
        return key.value
    return key if isinstance(key, str) else None


def callee_text(node):
    """
    The source text of a callee that is a plain name.

    Args:
        node (Node): The callee.

    Returns:
        str: The name, or None for anything else.
    """
    if type(node) is Name:
        return node.name
    if type(node) is Raw:
        return node.value
    return None


def comparison_names(test):
    """
    Variables that appear directly as operands of a comparison.

    Args:
        test (Node): The condition, or None.

    Returns:
        list: Variable names, empty when the condition is not a comparison.
    """
    if type(test) is not Binary or test.operator not in COMPARISONS:
        return []
    return [side.name for side in (test.left, test.right) if type(side) is Name]


def is_break_guard(statement):
    """
    Whether a statement is an `if` whose first action is a break.

    Args:
        statement (Statement): The statement.

    Returns:
        bool: True for `if (test) { break; ... }`.
    """
    if type(statement) is not If or not statement.then.statements:
        return False
    first = statement.then.statements[0]
    return type(first) is Jump and first.kind == 'break'


def candidate(value):
    """
    The name an initial value suggests, with the rank of the rule that gives it.

    Args:
        value (Node): The value a variable is written with.

    Returns:
        tuple: (rank, name), or None when the value suggests nothing.
    """
    kind = type(value)
    if kind is Member:
        key = member_key(value)
        if key == 'length':
            return RANK_CONSTRUCTION, 'length'
        name = usable_name(key)
        return (RANK_PROPERTY, name) if name else None
    if kind is Call:
        return call_candidate(value)
    if kind is ArrayLiteral:
        return (RANK_CONSTRUCTION, 'list') if not value.elements else None
    if kind is ObjectLiteral:
        return (RANK_CONSTRUCTION, 'object') if not value.entries else None
    if kind is Unary and value.operator == 'await':
        return candidate(value.operand)
    return None


def call_candidate(node):
    """
    The name a construction or a getter call suggests.

    Args:
        node (Call): The call or construction.

    Returns:
        tuple: (rank, name), or None when the call suggests nothing.
    """
    if node.construct:
        text = callee_text(node.callee)
        if text in CONSTRUCTED:
            return RANK_CONSTRUCTION, CONSTRUCTED[text]
        if text and ERROR_TYPE.match(text):
            return RANK_CONSTRUCTION, 'error'
        return None
    if type(node.callee) is Member:
        match = GETTER.match(member_key(node.callee) or '')
        if match:
            rest = match.group(1)
            name = usable_name(rest[0].lower() + rest[1:])
            if name:
                return RANK_CONSTRUCTION, name
    return None


def is_step(name, operator, value):
    """
    Whether a write keeps a join variable a loop counter.

    Args:
        name (str): The variable.
        operator (str): The assignment operator.
        value (Node): The assigned expression.

    Returns:
        str: `zero` for a reset to 0, `step` for an increment by 1, else None.
    """
    if type(value) is Literal and type(value.value) is int and not isinstance(value.value, bool):
        if operator == '=' and value.value == 0:
            return 'zero'
        if operator == '+=' and value.value == 1:
            return 'step'
    if operator == '=' and type(value) is Binary and value.operator == '+':
        left, right = value.left, value.right
        if type(left) is Name and left.name == name and type(right) is Literal and type(right.value) is int and right.value == 1:
            return 'step'
    return None


def loop_counter(found, name):
    """
    The counter name of a join variable that only counts, compared by one loop.

    Args:
        found (Survey): Facts about the body.
        name (str): The join variable.

    Returns:
        str: i, j, k, l, m or n by the nesting depth of the loop, or None.
    """
    depths = found.guards.get(name)
    if not name.startswith('r_') or not depths or len(depths) != 1:
        return None
    kinds = [is_step(name, operator, value) for operator, value in found.writes.get(name, ())]
    if 'step' not in kinds or None in kinds:
        return None
    depth = next(iter(depths))
    return LOOP_STEMS[depth] if depth < len(LOOP_STEMS) else None


def best_choice(found, name):
    """
    The name the strongest agreeing evidence gives a variable.

    Args:
        found (Survey): Facts about the body.
        name (str): The variable.

    Returns:
        str: The chosen name, or None when the evidence is absent or conflicts.
    """
    options = []
    for operator, value in found.writes.get(name, ()):
        option = candidate(value)
        if option is not None:
            options.append(option)
    keys = found.stores.get(name)
    if keys and None not in keys and len(set(keys)) == 1:
        options.append((RANK_STORE, keys[0]))
    reads = found.reads.get(name, 0)
    if reads and found.returns.get(name, 0) == reads:
        options.append((RANK_RETURN, 'result'))
    if name in found.catches:
        options.append((RANK_LOOP, 'error'))
    stem = loop_counter(found, name)
    if stem:
        options.append((RANK_LOOP, stem))
    if not options:
        return None
    best = min(rank for rank, _ in options)
    names = {text for rank, text in options if rank == best}
    return names.pop() if len(names) == 1 else None


def gather(body, parameters):
    """
    Walk a body once and record what each local is used for.

    Args:
        body (Block): Function body.
        parameters (list): Parameter names of the function.

    Returns:
        Survey: The facts found.
    """
    found = Survey(parameters)
    stack = [(body, 0)]
    while stack:
        item, depth = stack.pop()
        kind = type(item)
        if kind is Name:
            found.note_name(item, True)
        elif kind is Raw:
            found.note_raw(item)
        elif kind is Assign:
            note_assign(found, item, depth, stack)
        elif kind is Declare:
            found.note_declare(item, depth, stack)
        elif kind is Return:
            if item.value is not None:
                found.note_return(item.value)
                stack.append((item.value, depth))
        elif kind is Loop:
            found.note_loop(item, depth)
            stack.append((item.body, depth + 1))
            if item.test is not None:
                stack.append((item.test, depth))
        elif kind is ObjectLiteral:
            note_object(found, item, depth, stack)
        elif kind is TryCatch:
            found.note_catch(item)
            stack.append((item.body, depth))
            stack.append((item.handler, depth))
        elif kind is Function:
            if item.name:
                found.identifiers.add(item.name)
        else:
            push_children(item, depth, stack)
    return found


def note_assign(found, item, depth, stack):
    """
    Record an assignment and queue its parts for the walk.

    Args:
        found (Survey): Facts being gathered.
        item (Assign): The assignment.
        depth (int): Number of loops around it.
        stack (list): Pending (item, depth) pairs.
    """
    target = item.target
    if type(target) is Name:
        found.note_name(target, item.operator != '=')
        found.add_write(target.name, item.operator, item.value)
    else:
        stack.append((target, depth))
        if type(target) is Member and item.operator == '=' and type(item.value) is Name:
            found.add_store(item.value.name, usable_name(member_key(target)))
    stack.append((item.value, depth))


def note_object(found, item, depth, stack):
    """
    Record the variables stored under keys of an object literal.

    Args:
        found (Survey): Facts being gathered.
        item (ObjectLiteral): The literal.
        depth (int): Number of loops around it.
        stack (list): Pending (item, depth) pairs.
    """
    for key, value in item.entries:
        if isinstance(key, Node):
            stack.append((key, depth))
        if type(value) is Name:
            found.add_store(value.name, usable_name(key) if isinstance(key, str) else None)
        if isinstance(value, Node):
            stack.append((value, depth))


def push_children(item, depth, stack):
    """
    Queue every node and statement held by an item.

    Args:
        item (Node or Statement): The item.
        depth (int): Number of loops around it.
        stack (list): Pending (item, depth) pairs.
    """
    for value in vars(item).values():
        if isinstance(value, (Node, Statement)):
            stack.append((value, depth))
        elif isinstance(value, (list, tuple)):
            for element in value:
                if isinstance(element, (Node, Statement)):
                    stack.append((element, depth))
                elif isinstance(element, tuple):
                    stack.extend((part, depth) for part in element if isinstance(part, (Node, Statement)))


def choose(found, parameters):
    """
    The new name of every generated local with usable evidence.

    Args:
        found (Survey): Facts about the body.
        parameters (list): Parameter names of the function.

    Returns:
        dict: Generated name to chosen name, for the names that change.
    """
    pool = set(parameters)
    for table in (found.names, found.reads, found.writes, found.stores, found.guards, found.catches, found.declares):
        pool.update(table)
    evidence = {}
    for name in sorted(pool):
        if not RENAMABLE.match(name):
            continue
        chosen = best_choice(found, name)
        if chosen is not None and chosen != name:
            evidence[name] = chosen
    return evidence


def order(name):
    """
    Sort key that puts a name's numeric tail in numeric order.

    Args:
        name (str): A generated name.

    Returns:
        tuple: The name without its digits, then the digits as a number.
    """
    digits = DIGITS.search(name)
    return name.rstrip('0123456789'), int(digits.group()) if digits else -1


def assign(evidence, identifiers):
    """
    Give each chosen name a form that clashes with nothing.

    Args:
        evidence (dict): Generated name to chosen name.
        identifiers (set): Every identifier the body already uses.

    Returns:
        dict: Generated name to the final name.
    """
    taken = set(identifiers) | RESERVED
    mapping = {}
    for old in sorted(evidence, key=order):
        base = evidence[old]
        final = base
        suffix = 2
        while final in taken or GENERATED.match(final):
            final = '{}{}'.format(base, suffix)
            suffix += 1
        taken.add(final)
        mapping[old] = final
    return mapping


def apply(found, mapping):
    """
    Write the final names into the nodes that hold them.

    Args:
        found (Survey): Facts about the body, whose nodes are changed in place.
        mapping (dict): Generated name to the final name.
    """
    if not mapping:
        return
    for old, new in mapping.items():
        for node in found.names.get(old, ()):
            node.name = new
        for node in found.declares.get(old, ()):
            node.name = new
        for node in found.catches.get(old, ()):
            node.name = new
    for node in found.raws:
        node.value = TOKEN.sub(lambda match: mapping.get(match.group(), match.group()), node.value)


def rename_locals(body, parameters):
    """
    Give the generated locals of a lifted body readable names.

    Args:
        body (Block): Function body, renamed in place.
        parameters (list): Parameter names of the function.

    Returns:
        list: The parameter names after renaming.
    """
    found = gather(body, parameters)
    mapping = assign(choose(found, parameters), found.identifiers)
    apply(found, mapping)
    return [mapping.get(name, name) for name in parameters]
