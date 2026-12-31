"""
What stub calls and instance memory mean in JavaScript.

`Semantics` is the lifter's single source of meaning. A call into shared code
is described by its stub key when the image lists it and by its body
otherwise. The description gives the registers carrying the operands, the
register receiving the result and a JavaScript form of the operation.
"""

from ..x86 import Memory
from .ir import Call, Function, Literal, Member, Name, Raw, Return
from .leaf_meaning import LeafMeaning, leaf_reads
from .regexps import RegExpCalls
from .signatures import signature_of
from .templates import build, method_name, static_name
from .values import as_value

CALL_ARGUMENTS = ('rdi', 'rsi', 'rdx', 'rcx')
SITE_REGISTER = 'r10'
THIS_REGISTER = 'rax'
CALLEE_REGISTER = 'r8'
CLOSURE_NUMBER_MASK = (1 << 22) - 1
COUNT_REGISTER = 'r10'
CONSTRUCT_FAMILIES = frozenset(('ConstructValue',))
CALL_RESULT_REGISTERS = ('rax', 'r11')
SLOW_GUARDS = frozenset(('is_cell', 'is_int32', 'is_number', 'shape_is', 'stack_limit', 'barrier', 'poll'))


class Semantics(object):
    """
    Turns stub calls and instance memory into JavaScript.
    """

    def __init__(self, context):
        """
        Hold the program's tables.

        Args:
            context (ProgramContext): The program's tables.
        """
        self.context = context
        self.leaves = LeafMeaning(self)
        self.regexps = RegExpCalls(context)

    def memory(self, lifter, memory, state):
        """
        Meaning of a memory operand that addresses the instance.

        Args:
            lifter (UnitLifter): The unit being lifted.
            memory (Memory): The operand.
            state (MachineState): Current state.

        Returns:
            Node: The value, or None when the operand is ordinary memory.
        """
        if not isinstance(memory, Memory) or memory.base != 'r13':
            return None
        slot = self.context.patterns.classify_memory(memory)
        if slot is None:
            return Raw('instance[0x{:x}]'.format(memory.displacement), pure=True)
        if slot.kind == 'statics' and slot.name:
            return Name(slot.name)
        if slot.kind == 'global_binding':
            return Name(slot.name or 'global{}'.format(slot.index))
        if slot.name:
            return Raw('$instance.{}'.format(slot.name), pure=True)
        if slot.index is not None:
            return Raw('$instance.{}[{}]'.format(slot.kind, slot.index), pure=True)
        return Raw('$instance.{}'.format(slot.kind), pure=True)

    def field_name(self, lifter, memory, state):
        """
        Property name for a field access, when the object's shape is known.

        Args:
            lifter (UnitLifter): The unit being lifted.
            memory (Memory): The operand.
            state (MachineState): Current state.

        Returns:
            str: The name, or None.
        """
        return lifter.field_names.get(lifter.current_address)

    def field_names(self, lifter):
        """
        Names of every shape-guarded field access in a unit.

        Args:
            lifter (UnitLifter): The unit being lifted.

        Returns:
            dict: Instruction address to property name.
        """
        names = {}
        instructions = lifter.flow.instructions
        patterns = self.context.patterns
        for index, instruction in enumerate(instructions):
            if not any(isinstance(operand, Memory) for operand in instruction.operands):
                continue
            access = patterns.field_access(instructions, index)
            if access is not None and access.name:
                names[instruction.address] = access.name
        return names

    def slow_edges(self, lifter):
        """
        Edges into slow paths, and edges control never takes.

        The failing side of an engine guard is a slow path. A block that calls
        a stub which always throws never falls through, so none of its edges
        are taken.

        Args:
            lifter (UnitLifter): The unit being lifted.

        Returns:
            set: (block start, target start) edges to leave out.
        """
        edges = set()
        instructions = lifter.flow.instructions
        place = {instruction.address: index for index, instruction in enumerate(instructions)}
        patterns = self.context.patterns
        for start, block in lifter.flow.blocks.items():
            if any(instruction.is_call and self.never_returns(instruction.target) for instruction in block.instructions):
                edges.update((start, target) for target in block.successors)
                continue
            if block.kind != 'branch' or len(block.successors) != 2:
                continue
            last = block.instructions[-1]
            guard = patterns.classify_guard(instructions, place[last.address])
            if guard is None or guard.kind not in SLOW_GUARDS:
                continue
            if guard.fail_target in block.successors:
                edges.add((start, guard.fail_target))
        return edges

    def never_returns(self, offset):
        """
        Whether a call to an offset always throws instead of returning.

        Args:
            offset (int): Code offset called, or None.

        Returns:
            bool: True for an unlisted stub that throws an error named by its site.
        """
        if offset is None or offset in self.context.stubs.listed or not self.context.stubs.is_shared(offset):
            return False
        leaf = self.context.leaves.classify(offset)
        while leaf is not None and leaf.kind == 'move_then':
            leaf = leaf.details.get('body')
        return leaf is not None and leaf.kind == 'throw_at_site'

    def arguments(self, state, count, registers=CALL_ARGUMENTS):
        """
        Read call arguments from registers.

        Args:
            state (MachineState): Current state.
            count (int): Number of arguments.
            registers (tuple): Registers in argument order.

        Returns:
            list: Argument expressions.
        """
        return [as_value(state.get(register)) for register in registers[:count]]

    def site(self, state, register=SITE_REGISTER):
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
        return self.context.site_name(value & 0xFFFFFFFF)

    def signature(self, info):
        """
        Signature of a listed stub.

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
        return signature

    def reads(self, offset):
        """
        Registers a call into shared code reads.

        Args:
            offset (int): Code offset called.

        Returns:
            tuple: Register names, or None when unknown.
        """
        if offset not in self.context.stubs.listed:
            return leaf_reads(self.context, offset)
        signature = self.signature(self.context.stubs.describe(offset))
        if signature is None:
            return None
        registers = [register for register in signature.inputs.values()]
        registers.extend(register for register in signature.arguments if register != 'stack')
        return tuple(registers)

    def argument_registers(self, signature, state):
        """
        Registers holding the JavaScript arguments of a call.

        A construct passes new.target in the first argument register and
        counts it in the count register, so its arguments start one register
        later and number one less than the count.

        Args:
            signature (StubSignature): Signature of the called stub.
            state (MachineState): State before the call.

        Returns:
            list: Register names in argument order.
        """
        registers = [register for register in signature.arguments if register != 'stack']
        if signature.family in CONSTRUCT_FAMILIES:
            count = state.get(COUNT_REGISTER)
            following = list(CALL_ARGUMENTS[1:])
            if isinstance(count, int) and 1 <= count <= len(CALL_ARGUMENTS):
                return following[:count - 1]
            return following
        return registers

    def from_signature(self, info, signature, state):
        """
        Build the expression of a call from its signature.

        Args:
            info (StubInfo): The stub.
            signature (StubSignature): Its signature.
            state (MachineState): State before the call.

        Returns:
            Node: The expression.
        """
        details = signature.details
        values = {}
        for role, register in signature.inputs.items():
            values[role] = as_value(state.get(register))
        values['arguments'] = [as_value(state.get(register)) for register in self.argument_registers(signature, state)]
        source = details.get('name_source')
        name = None
        if source == 'site' and 'immediate' in signature.inputs:
            name = self.site(state, signature.inputs['immediate'])
        elif source == 'identifier' and 'immediate' in signature.inputs:
            number = state.get(signature.inputs['immediate'])
            if isinstance(number, int):
                name = self.context.text.string(number & 0xFFFFFFFF)
        values['name'] = name or 'property'
        method = details.get('method')
        values['method'] = method if source == 'table' else method_name(method) if method else 'method'
        values['builtin'] = static_name(details.get('builtin')) if details.get('builtin') else 'builtin'
        values['family'] = signature.family
        return simplify(build(signature.template, values))

    def expression_for(self, info, state):
        """
        JavaScript expression for a call to a described stub.

        Args:
            info (StubInfo): The stub.
            state (MachineState): State before the call.

        Returns:
            Node: The expression.
        """
        signature = self.signature(info)
        if signature is not None:
            return self.from_signature(info, signature, state)
        if 'NewClosureSlow' in info.operations:
            closure = self.closure(state.get('rdi'))
            if closure is not None:
                return closure
        return Call(Raw('__{}'.format(info.name.split('@')[0]), pure=True), [])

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
        number = request & CLOSURE_NUMBER_MASK
        functions = self.context.functions
        first = self.context.program_tables.fixed.closure_functions_first
        end = self.context.program_tables.fixed.closure_functions_end
        function_id = first + number
        if function_id >= end:
            return None
        info = functions.function(function_id)
        arrow = bool(info is not None and info.kind is not None and info.kind.callable_name == 'arrow')
        return Function(function_id, self.context.function_name(function_id), arrow)

    def call_stub(self, lifter, offset, state, out, tail):
        """
        Interpret a call or jump into shared code.

        Args:
            lifter (UnitLifter): The unit being lifted.
            offset (int): Code offset called.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether this is a jump that ends the path.

        Returns:
            Statement: For a tail jump, the statement ending the path; else None.
        """
        regexp = self.regexps.expression(offset, state, as_value)
        if regexp is not None:
            if tail:
                return Return(regexp)
            state.clobber(CALL_RESULT_REGISTERS)
            lifter.bind(regexp, state, out, 'rax')
            return None
        if offset not in self.context.stubs.listed:
            handled = self.leaves.call(lifter, offset, state, out, tail)
            if handled is not None:
                return handled[0] if tail else None
        info = self.context.stubs.describe(offset)
        expression = self.expression_for(info, state)
        if tail:
            return Return(expression)
        signature = self.signature(info)
        result = 'rax'
        if signature is not None:
            if signature.result in ('flags', None):
                result = None
            elif signature.result != 'rax':
                result = signature.result
        state.clobber(CALL_RESULT_REGISTERS)
        lifter.bind(expression, state, out, result)
        return None


def simplify(node):
    """
    Tidy calls built from templates.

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
    rest = node.arguments[1:]
    if isinstance(receiver, Literal) and receiver.value is Literal.UNDEFINED:
        return Call(function, rest)
    if isinstance(function, Member) and repr(function.target) == repr(receiver):
        return Call(function, rest)
    return node
