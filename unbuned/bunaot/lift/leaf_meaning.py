"""
JavaScript meaning of calls to shared stubs the image does not list.

The leaf classifier names what such a stub's body does; this module turns
that into IR for the call site. Some bodies are named only by a helper they
use on the way, such as a write barrier or number boxing, while the stub map
names the operation the stub performs; the operation wins for those, so a
`SetAdd` stub reads as `set.add(value)` rather than as a barrier.
"""

from .ir import ArrayLiteral, Assign, Call, Declare, Do, Literal, Member, Name, ObjectLiteral, Raw, Return, Throw
from .string_compares import STRING_COMPARE_KINDS, StringCompares
from .values import as_number, as_value

TABLE_OWNER = 'r8'
TABLE_ARGUMENTS = ('rdi', 'rsi')
TABLE_METHODS = {
    'MapDelete': ('delete', 1),
    'MapGet': ('get', 1),
    'MapHas': ('has', 1),
    'MapSet': ('set', 2),
    'SetAdd': ('add', 1),
    'SetDelete': ('delete', 1),
    'SetHas': ('has', 1),
}
ELEMENT_BASE = 'rax'
ELEMENT_KEY = 'rsi'
ELEMENT_VALUE = 'rdx'
PUSH_ARRAY = 'rsi'
PUSH_VALUE = 'rdx'
GET_ELEMENT = frozenset(('GetByVal', 'ValidateAnswerOfProxyTrap'))
PUT_ELEMENT = frozenset(('PutByVal', 'FinishSetThroughProxy'))
CONSTRUCTIONS = {
    'NewMap': 'Map',
    'NewSet': 'Set',
    'NewWeakMap': 'WeakMap',
    'NewWeakSet': 'WeakSet',
    'NewPromise': 'Promise',
    'CreatePromise': 'Promise',
    'NewError': 'Error',
    'NewDate': 'Date',
}
QUIET_KINDS = frozenset(('write_barrier', 'remember_element', 'poll_at_prologue', 'poll', 'stack_check', 'poll_at_loop'))
HELPER_KINDS = QUIET_KINDS | frozenset(('box_number', 'runtime_call'))
BARRIER_OPERATIONS = frozenset(('BarrierSlow', 'DidCreateFieldAt', 'RememberElement', 'HandleException', 'WriteBarrier'))
EXACT_KINDS = frozenset((
    'get_by_id', 'string_constant', 'value_is_truthy', 'to_boolean', 'new_closure', 'allocate_object',
    'write_barrier', 'poll_at_prologue', 'poll', 'poll_at_loop', 'stack_check',
))
SCRATCH = 'r11'


def stub_operation(name):
    """
    The operation a stub map name gives, without its address or helpers.

    Args:
        name (str): Name such as `SetAdd@7a31b` or `PutByIdAndCache_BarrierSlow@...`.

    Returns:
        str: The leading operation, or None for anonymous stubs and barrier helpers.
    """
    if not name or name.startswith('stub@'):
        return None
    operation = name.split('@')[0].split('_')[0]
    return None if operation in BARRIER_OPERATIONS else operation


class LeafMeaning(object):
    """
    Builds IR for calls to classified shared stubs.
    """

    def __init__(self, semantics):
        """
        Keep the semantics that owns this helper.

        Args:
            semantics (Semantics): The owner, which gives the context, sites and closures.
        """
        self.semantics = semantics
        self.context = semantics.context
        self.lifter = None
        self.compares = StringCompares(self.context)

    def call(self, lifter, offset, state, out, tail):
        """
        Interpret a call to an unlisted shared stub.

        Args:
            lifter (UnitLifter): The unit being lifted.
            offset (int): Code offset called.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (statement ending the path or None,) when handled, or None to fall back to the generic form.
        """
        self.lifter = lifter
        leaf = self.context.leaves.classify(offset)
        if leaf is not None and leaf.kind in STRING_COMPARE_KINDS:
            handled = self.compares.call(self, offset, leaf, state, out, tail)
            if handled is not None:
                return handled
        body = leaf
        while body is not None and body.kind == 'move_then':
            body = body.details.get('body')
        if body is None or body.kind in HELPER_KINDS:
            operation = stub_operation(self.context.stubs.name_of(offset))
            if operation is not None:
                if leaf is not None and leaf.kind == 'move_then':
                    self.apply_moves(leaf, state)
                handled = self.operation(operation, state, out, tail)
                if handled is not None:
                    return handled
        if leaf is None:
            return None
        return self.meaning(leaf, state, out, tail)

    def apply_moves(self, leaf, state):
        """
        Perform the register moves of move prologues.

        Args:
            leaf (LeafSemantics): A `move_then` meaning, possibly nested.
            state (MachineState): State, updated in place.
        """
        while leaf is not None and leaf.kind == 'move_then':
            for destination, source in leaf.details.get('moves', ()):
                state.set(destination, state.get(source))
            leaf = leaf.details.get('body')

    def operation(self, operation, state, out, tail):
        """
        Interpret a stub named by its operation.

        Args:
            operation (str): Operation name from the stub map.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: As for `call`, or None when the operation has no known form.
        """
        if operation in TABLE_METHODS:
            method, count = TABLE_METHODS[operation]
            owner = as_value(state.get(TABLE_OWNER))
            arguments = [as_value(state.get(register)) for register in TABLE_ARGUMENTS[:count]]
            return self.produce(Call(Member(owner, method), arguments), 'rax', state, out, tail)
        if operation in CONSTRUCTIONS:
            return self.produce(Call(Name(CONSTRUCTIONS[operation]), [], construct=True), 'rax', state, out, tail)
        if operation in GET_ELEMENT:
            element = Member(as_value(state.get(ELEMENT_BASE)), self.key(state.get(ELEMENT_KEY)))
            return self.produce(element, 'rax', state, out, tail)
        if operation in PUT_ELEMENT:
            element = Member(as_value(state.get(ELEMENT_BASE)), self.key(state.get(ELEMENT_KEY)))
            out.statements.append(Do(Assign(element, as_value(state.get(ELEMENT_VALUE)))))
            state.clobber((SCRATCH,))
            return (Return(Literal(Literal.UNDEFINED)) if tail else None,)
        if operation == 'ArrayPush':
            push = Call(Member(as_value(state.get(PUSH_ARRAY)), 'push'), [as_value(state.get(PUSH_VALUE))])
            return self.produce(push, 'rax', state, out, tail)
        return self.produce(Call(Name('__{}'.format(operation)), []), 'rax', state, out, tail, clobbers=('rax',))

    def key(self, value):
        """
        Expression for the key of an element access.

        Args:
            value (object): Tracked key register value.

        Returns:
            Node: The key; raw integers are indexes, not boxed values.
        """
        return as_number(value) if isinstance(value, int) else as_value(value)

    def meaning(self, leaf, state, out, tail):
        """
        Interpret a classified body.

        Args:
            leaf (LeafSemantics): What the stub does.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: As for `call`.
        """
        kind = leaf.kind
        inputs = leaf.inputs
        if kind == 'move_then':
            for destination, source in leaf.details.get('moves', ()):
                state.set(destination, state.get(source))
            body = leaf.details.get('body')
            return self.meaning(body, state, out, tail) if body is not None else None
        if kind in QUIET_KINDS:
            return (Return(as_value(state.get('rax'))) if tail else None,)
        if kind == 'string_constant':
            number = state.get(inputs.get('number', 'rax'))
            if not isinstance(number, int):
                return None
            text = self.context.leaves.string_constant_text(number & 0xFFFFFFFF, self.context.text)
            if text is None:
                return None
            return self.produce(Literal(text), leaf.result or 'rax', state, out, tail, pure=True)
        if kind == 'get_by_id':
            target = as_value(state.get(inputs.get('object', 'rdx')))
            name = self.semantics.site(state, inputs.get('site', 'rdi')) or 'property'
            return self.produce(Member(target, name), leaf.result or 'rax', state, out, tail)
        if kind == 'value_is_truthy':
            state.flags = ('test-condition', as_value(state.get(inputs.get('value', 'rax'))), None)
            return (Return(as_value(state.get('rax'))) if tail else None,)
        if kind == 'to_boolean':
            value = as_value(state.get(inputs.get('value', 'rax')))
            return self.produce(Call(Name('Boolean'), [value]), leaf.result or 'rax', state, out, tail)
        if kind == 'new_closure':
            closure = self.semantics.closure(state.get(inputs.get('table_index', 'rdi')))
            if closure is None:
                return None
            return self.produce(closure, 'rax', state, out, tail, pure=True)
        if kind == 'allocate_object':
            return self.produce(ObjectLiteral([]), 'rax', state, out, tail)
        if kind == 'new_array':
            return self.produce(ArrayLiteral([]), 'rax', state, out, tail)
        if kind == 'builtin_cell' and isinstance(leaf.details.get('number'), int):
            return self.produce(Raw('$builtin{}'.format(leaf.details['number']), pure=True), leaf.result or 'rax', state, out, tail, pure=True)
        if kind == 'throw_at_site':
            return self.throw(leaf, out, tail)
        operation = leaf.details.get('operation') or leaf.details.get('helper')
        if operation:
            return self.operation(operation, state, out, tail)
        return None

    def throw(self, leaf, out, tail):
        """
        Interpret a stub that throws an error named by its site.

        Args:
            leaf (LeafSemantics): The meaning, with the site in its details.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (the throw when it ends the path, else None,).
        """
        site = leaf.details.get('site')
        sites = self.context.sites
        name = sites.name_of(site) if isinstance(site, int) and 0 <= site < sites.count else None
        statement = Throw(Call(Name('TypeError'), [Literal(name)] if name else [], construct=True))
        if tail:
            return (statement,)
        out.statements.append(statement)
        return (None,)

    def produce(self, expression, register, state, out, tail, pure=False, clobbers=()):
        """
        Deliver the value of a recognized stub.

        Args:
            expression (Node): The value.
            register (str): Register that receives it.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.
            pure (bool): Whether the value can be used without binding it to a temporary.
            clobbers (tuple): Further registers the stub may change.

        Returns:
            tuple: (statement ending the path or None,).
        """
        if tail:
            return (Return(expression),)
        state.clobber((register, SCRATCH) + tuple(clobbers))
        if pure:
            state.set(register, expression)
            return (None,)
        name = self.lifter.temporary()
        out.statements.append(Declare(name, expression))
        state.set(register, Name(name))
        return (None,)


def leaf_reads(context, offset):
    """
    Registers a call to an unlisted stub reads, when its body says exactly.

    Args:
        context (ProgramContext): The program's tables.
        offset (int): Code offset called.

    Returns:
        tuple: Register names, or None when unknown.
    """
    leaf = context.leaves.classify(offset)
    moved = ()
    while leaf is not None and leaf.kind == 'move_then':
        moved += tuple(source for _, source in leaf.details.get('moves', ()))
        leaf = leaf.details.get('body')
    if leaf is None or leaf.kind not in EXACT_KINDS:
        return None
    return moved + tuple(leaf.inputs.values())
