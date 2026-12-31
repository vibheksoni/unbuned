"""
What AArch64 stub calls and instance memory mean in JavaScript.

`Arm64Semantics` gives AArch64 calls the meanings the x86-64 semantics give
the same stubs. A listed stub is described by its key: the x86-64 signature
of its family is moved onto the AArch64 registers by role, since both come
from one `signatureOf` function and differ only in the register each role
names. An unlisted stub is described by the kind `Arm64Leaves` recognizes in
its body. Instance words are named through the AArch64 instance layout.
"""

from ..ir import ArrayLiteral, Assign, Call, Declare, Do, Function, Literal, Member, Name, ObjectLiteral, Raw, Return, Throw
from ..signatures import signature_of
from ..templates import build, method_name, static_name
from ..values import as_number, as_value
from .context import instance_names
from .conventions import (
    ARGUMENT_REGISTERS,
    CALLEE_REGISTER,
    CALLER_SAVED,
    IMMEDIATE_REGISTER,
    RECEIVER_AT_SITE_REGISTER,
    RESULT_REGISTER,
    STUB_CLOBBERED,
    THIS_REGISTER,
)

CLOSURE_NUMBER_MASK = (1 << 22) - 1
SITE_MASK = 0xFFFFFFFF
QUIET_KINDS = frozenset(('write_barrier', 'remember_element', 'poll_at_prologue', 'poll', 'poll_at_loop', 'poll_before_entering', 'stack_check'))
EXACT_KINDS = frozenset(('get_by_id', 'string_constant', 'value_is_truthy', 'to_boolean', 'new_closure', 'allocate_object', 'stack_check', 'get_length', 'get_by_val', 'put_by_val', 'put_by_id', 'box_number', 'throw_value'))
CALL_KINDS = frozenset(('call_function', 'call_method'))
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
ROLE_REGISTERS = {
    'this': THIS_REGISTER,
    'callee': CALLEE_REGISTER,
    'owner': CALLEE_REGISTER,
    'immediate': IMMEDIATE_REGISTER,
    'count': IMMEDIATE_REGISTER,
    'array': ARGUMENT_REGISTERS[0],
}
ARGUMENT_MAP = {'rdi': 'x0', 'rsi': 'x1', 'rdx': 'x2', 'rcx': 'x3'}
REQUIRED_INPUTS = {
    'get_length': ('object',),
    'get_by_val': ('object', 'key'),
    'put_by_val': ('object', 'key', 'value'),
    'put_by_id': ('object', 'value', 'identifier'),
    'box_number': ('value',),
    'throw_value': ('value',),
    'call_method': ('object', 'site'),
    'call_function': ('callee', 'this'),
}
DEFAULT_INPUTS = {
    'get_by_id': {'object': RECEIVER_AT_SITE_REGISTER, 'site': IMMEDIATE_REGISTER},
    'new_closure': {'table_index': IMMEDIATE_REGISTER},
}


def tidy(node):
    """
    Tidy a call built from a template or a receiver.

    `f.call(undefined, ...)` becomes `f(...)`, and `o.m.call(o, ...)` becomes
    `o.m(...)` when the receiver is the object the method was read from.

    Args:
        node (Node): The expression.

    Returns:
        Node: The tidied expression.
    """
    if not isinstance(node, Call) or node.construct or not isinstance(node.callee, Member):
        return node
    callee = node.callee
    if callee.key != 'call' or not node.arguments:
        return node
    receiver = node.arguments[0]
    function = callee.target
    if isinstance(receiver, Literal) and receiver.value is Literal.UNDEFINED:
        return Call(function, node.arguments[1:])
    if isinstance(function, Member) and repr(function.target) == repr(receiver):
        return Call(function, node.arguments[1:])
    return node


class Arm64Semantics(object):
    """
    Turns AArch64 stub calls and instance memory into JavaScript.
    """

    def __init__(self, context):
        """
        Hold the program's tables.

        Args:
            context (ProgramContext): The program's tables, set up for AArch64.
        """
        self.context = context
        self.current = None

    def instance_value(self, displacement, indexed=False):
        """
        JavaScript for an instance word.

        Args:
            displacement (int): Offset from the instance.
            indexed (bool): Whether a register indexes the access.

        Returns:
            Node: The name of the word.
        """
        return instance_names(self.context).name(displacement, indexed)

    def site(self, state, register=IMMEDIATE_REGISTER):
        """
        Property name named by a site distance in a register.

        Args:
            state (MachineState): Current state.
            register (str): Register holding the distance.

        Returns:
            str: The name, or None when the register holds no known site.
        """
        value = state.get(register)
        if not isinstance(value, int):
            return None
        return self.context.site_name(value & SITE_MASK)

    def closure(self, request):
        """
        The function a closure request names.

        Args:
            request (object): Value of the request register: closure number in the low 22 bits.

        Returns:
            Function: The function, or None when the request is not a known number.
        """
        if not isinstance(request, int):
            return None
        fixed = self.context.program_tables.fixed
        function_id = fixed.closure_functions_first + (request & CLOSURE_NUMBER_MASK)
        if function_id >= fixed.closure_functions_end:
            return None
        info = self.context.functions.function(function_id)
        arrow = bool(info is not None and info.kind is not None and info.kind.callable_name == 'arrow')
        return Function(function_id, self.context.function_name(function_id), arrow)

    def signature(self, info):
        """
        Signature of a listed stub, on the AArch64 registers.

        Args:
            info (StubInfo): The stub.

        Returns:
            StubSignature: The signature, or None for unlisted stubs and families without one.
        """
        if info.key is None:
            return None
        try:
            signature = signature_of(info.key)
        except (KeyError, ValueError, IndexError):
            return None
        if signature is None or signature.details.get('spec') != 'specified':
            return None
        if any(register not in ARGUMENT_MAP for register in signature.arguments):
            return None
        inputs = {}
        for role in signature.inputs:
            if role not in ROLE_REGISTERS:
                return None
            inputs[role] = ROLE_REGISTERS[role]
        result = signature.result
        if result not in ('flags', None):
            result = RESULT_REGISTER
        arguments = tuple(ARGUMENT_MAP[register] for register in signature.arguments)
        return signature._replace(inputs=inputs, arguments=arguments, result=result)

    def reads(self, offset):
        """
        Registers a call into shared code reads.

        Args:
            offset (int): Code offset called, in the first copy.

        Returns:
            tuple: Register names, or None when unknown.
        """
        if offset in self.context.stubs.listed:
            signature = self.signature(self.context.stubs.describe(offset))
            if signature is None:
                return None
            return tuple(signature.inputs.values()) + tuple(signature.arguments)
        leaf = self.context.leaves.classify(offset)
        moved = ()
        if leaf is not None and leaf.kind == 'move_then':
            moved = tuple(source for _, source in leaf.details.get('moves', ()) if isinstance(source, str))
            leaf = leaf.details.get('body')
        if leaf is None:
            return None
        if leaf.kind in CALL_KINDS:
            count = leaf.details.get('count') or 0
            return moved + tuple(leaf.inputs.values()) + (THIS_REGISTER, CALLEE_REGISTER) + ARGUMENT_REGISTERS[:count]
        if leaf.kind in EXACT_KINDS or leaf.kind in QUIET_KINDS:
            return moved + tuple(leaf.inputs.values())
        return None

    def call_stub(self, lifter, offset, state, out, tail):
        """
        Interpret a call or branch into shared code.

        Args:
            lifter (Arm64UnitLifter): The unit being lifted.
            offset (int): Code offset called, in the first copy.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether this is a branch that ends the path.

        Returns:
            Statement: For a tail branch, the statement ending the path; else None.
        """
        self.current = lifter
        if offset not in self.context.stubs.listed:
            leaf = self.context.leaves.classify(offset)
            if leaf is not None:
                handled = self.from_leaf(leaf, state, out, tail)
                if handled is not None:
                    return handled[0] if tail else None
        info = self.context.stubs.describe(offset)
        signature = self.signature(info)
        if signature is not None:
            expression = self.from_signature(signature, state)
        else:
            expression = Call(Raw('__{}'.format(info.name.split('@')[0]), pure=True), [])
        if tail:
            return Return(expression)
        result = RESULT_REGISTER
        if signature is not None and signature.result in ('flags', None):
            result = None
        state.clobber(STUB_CLOBBERED + ((result,) if result else ()))
        lifter.bind(expression, state, out, result)
        if result is not None and signature is None:
            state.flags = ('value', state.get(result), None)
        return None

    def from_signature(self, signature, state):
        """
        Build the expression of a call from its signature.

        Args:
            signature (StubSignature): The signature on AArch64 registers.
            state (MachineState): State before the call.

        Returns:
            Node: The expression.
        """
        details = signature.details
        values = {}
        for role, register in signature.inputs.items():
            values[role] = as_value(state.get(register))
        values['arguments'] = [as_value(state.get(register)) for register in signature.arguments]
        source = details.get('name_source')
        name = None
        if source == 'site' and 'immediate' in signature.inputs:
            name = self.site(state, signature.inputs['immediate'])
        elif source == 'identifier' and 'immediate' in signature.inputs:
            number = state.get(signature.inputs['immediate'])
            if isinstance(number, int):
                name = self.context.text.string(number & SITE_MASK)
        values['name'] = name or 'property'
        method = details.get('method')
        values['method'] = method if source == 'table' else method_name(method) if method else 'method'
        values['builtin'] = static_name(details.get('builtin')) if details.get('builtin') else 'builtin'
        values['family'] = signature.family
        return tidy(build(signature.template, values))

    def arguments(self, state, count):
        """
        JavaScript arguments of a call, from the argument registers.

        Args:
            state (MachineState): State before the call.
            count (int): Number of arguments.

        Returns:
            list: Argument expressions.
        """
        return [as_value(state.get(register)) for register in ARGUMENT_REGISTERS[:max(0, min(count, len(ARGUMENT_REGISTERS)))]]

    def from_leaf(self, leaf, state, out, tail):
        """
        Interpret a call to a stub whose body was recognized.

        Args:
            leaf (LeafSemantics): What the stub does.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (statement ending the path or None,) when handled, or None to fall back to the generic form.
        """
        kind = leaf.kind
        inputs = dict(DEFAULT_INPUTS.get(kind, {}))
        inputs.update(leaf.inputs)
        result = leaf.result or RESULT_REGISTER
        if kind == 'move_then':
            for destination, source in leaf.details.get('moves', ()):
                state.set(destination, source if isinstance(source, int) else state.get(source))
            body = leaf.details.get('body')
            return self.from_leaf(body, state, out, tail) if body is not None else None
        if kind in QUIET_KINDS:
            return (Return(as_value(state.get(RESULT_REGISTER))) if tail else None,)
        if any(role not in inputs for role in REQUIRED_INPUTS.get(kind, ())):
            return self.operation(leaf, state, out, tail)
        if kind == 'string_constant':
            number = state.get(inputs.get('number', RESULT_REGISTER))
            if not isinstance(number, int):
                return None
            text = self.context.leaves.string_constant_text(number & SITE_MASK, self.context.text)
            if text is None:
                return None
            return self.produce(Literal(text), result, state, out, tail, pure=True)
        if kind == 'get_by_id':
            target = as_value(state.get(inputs['object']))
            name = self.site(state, inputs['site']) or 'property'
            return self.produce(Member(target, name), result, state, out, tail)
        if kind == 'value_is_truthy':
            state.flags = ('test-condition', as_value(state.get(inputs.get('value', RESULT_REGISTER))), None)
            return (Return(as_value(state.get(RESULT_REGISTER))) if tail else None,)
        if kind == 'to_boolean':
            return self.produce(Call(Name('Boolean'), [as_value(state.get(inputs.get('value', RESULT_REGISTER)))]), result, state, out, tail, pure=True)
        if kind == 'new_closure':
            closure = self.closure(state.get(inputs['table_index']))
            if closure is None:
                return None
            return self.produce(closure, result, state, out, tail, pure=True)
        if kind == 'box_number':
            return self.produce(as_number(state.get(inputs['value'])), result, state, out, tail, pure=True)
        if kind == 'throw_value':
            statement = Throw(as_value(state.get(inputs['value'])))
            if tail:
                return (statement,)
            out.statements.append(statement)
            return (None,)
        if kind == 'allocate_object':
            return self.produce(ObjectLiteral([]), result, state, out, tail)
        if kind == 'new_array':
            return self.produce(ArrayLiteral([]), result, state, out, tail)
        if kind == 'throw_at_site':
            return self.throw_at_site(leaf, out, tail)
        if kind in CALL_KINDS:
            return self.call(leaf, inputs, state, out, tail)
        if kind == 'get_length':
            return self.produce(Member(as_value(state.get(inputs['object'])), 'length'), result, state, out, tail)
        if kind == 'get_by_val':
            return self.produce(Member(as_value(state.get(inputs['object'])), as_value(state.get(inputs['key']))), result, state, out, tail)
        if kind == 'put_by_id':
            number = state.get(inputs['identifier'])
            name = self.context.text.string(number & SITE_MASK) if isinstance(number, int) else None
            place = Member(as_value(state.get(inputs['object'])), name or 'property')
            out.statements.append(Do(Assign(place, as_value(state.get(inputs['value'])))))
            state.clobber(STUB_CLOBBERED)
            return (Return(as_value(state.get(RESULT_REGISTER))) if tail else None,)
        if kind == 'put_by_val':
            place = Member(as_value(state.get(inputs['object'])), as_value(state.get(inputs['key'])))
            out.statements.append(Do(Assign(place, as_value(state.get(inputs['value'])))))
            state.clobber(STUB_CLOBBERED)
            return (Return(as_value(state.get(RESULT_REGISTER))) if tail else None,)
        return self.operation(leaf, state, out, tail)

    def operation(self, leaf, state, out, tail):
        """
        A stub named only by the runtime operation its body calls.

        Args:
            leaf (LeafSemantics): The meaning, with the operation in its details.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (statement ending the path or None,), or None when no operation names the stub.
        """
        operation = leaf.details.get('operation')
        if operation in CONSTRUCTIONS:
            return self.produce(Call(Name(CONSTRUCTIONS[operation]), [], construct=True), RESULT_REGISTER, state, out, tail)
        if operation:
            return self.produce(Call(Name('__{}'.format(operation)), []), RESULT_REGISTER, state, out, tail)
        return None

    def throw_at_site(self, leaf, out, tail):
        """
        A throw at a site, as a `TypeError` naming the site's property.

        Args:
            leaf (LeafSemantics): The throw, with the site number in its details.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (statement ending the path or None,).
        """
        site = leaf.details.get('site')
        sites = self.context.sites
        name = sites.name_of(site) if isinstance(site, int) and 0 <= site < sites.count else None
        statement = Throw(Call(Name('TypeError'), [Literal(name)] if name else [], construct=True))
        if tail:
            return (statement,)
        out.statements.append(statement)
        return (None,)

    def call(self, leaf, inputs, state, out, tail):
        """
        A JavaScript call through a call stub: a function in x10 or a method read at a site.

        Args:
            leaf (LeafSemantics): The call, with its argument count in the details.
            inputs (dict): Registers of the callee, the receiver, the object and the site.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (statement ending the path or None,).
        """
        count = leaf.details.get('count') or 0
        arguments = self.arguments(state, count)
        if leaf.kind == 'call_method':
            target = as_value(state.get(inputs['object']))
            expression = Call(Member(target, self.site(state, inputs['site']) or 'method'), arguments)
        else:
            callee = as_value(state.get(inputs['callee']))
            receiver = as_value(state.get(inputs['this']))
            expression = tidy(Call(Member(callee, 'call'), [receiver] + arguments))
        if tail:
            return (Return(expression),)
        state.clobber(CALLER_SAVED)
        name = self.current.temporary()
        out.statements.append(Declare(name, expression))
        state.set(RESULT_REGISTER, Name(name))
        return (None,)

    def produce(self, expression, register, state, out, tail, pure=False):
        """
        Deliver the value of a recognized stub.

        Args:
            expression (Node): The value.
            register (str): Register that receives it.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.
            pure (bool): Whether the value can be used without binding it to a temporary.

        Returns:
            tuple: (statement ending the path or None,).
        """
        if tail:
            return (Return(expression),)
        state.clobber(STUB_CLOBBERED + (register,))
        if pure:
            state.set(register, expression)
            return (None,)
        name = self.current.temporary()
        out.statements.append(Declare(name, expression))
        state.set(register, Name(name))
        return (None,)
