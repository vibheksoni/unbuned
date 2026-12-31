"""
Lift one compiled AArch64 unit to a JavaScript function.

The unit lifter mirrors the x86-64 one: blocks are interpreted one
instruction at a time over a `MachineState`, values flow through registers and
stack slots as expressions, calls and stores become statements and call
results are bound to temporaries. A block with one predecessor inherits that
predecessor's state; at joins, registers that stay live are written to
variables named after them. The slow paths behind the engine's guards are left
out, and the architecture-neutral structurer and cleanup finish the function.

On entry `this` is in x8, the arguments in x0 to x7, the argument count in x9
and the callee in x10, as `aot/stubs/AOTConvention.h` assigns them on ARM64.
"""

from ..cleanup import clean
from ..function_lifter import Lifted
from ..ir import Assign, Block, Call, Declare, Do, Function, If, Name, Raw, Return
from ..local_names import rename_locals
from ..structure import Structurer
from ..values import as_value
from .cfg import Arm64ControlFlow
from .conventions import (
    ARGUMENT_REGISTERS,
    CALLEE_REGISTER,
    CALLER_SAVED,
    COUNT_REGISTER,
    RESULT_REGISTER,
    STUB_CLOBBERED,
    THIS_REGISTER,
    TRACKED,
)
from .effects import instruction_effects
from .guards import slow_edges
from .semantics import CALL_KINDS, Arm64Semantics
from .state import MachineState
from .steps import Interpreter

FENCE_MEMBER = 'mutatorShouldBeFenced'


class Arm64FunctionLifter(object):
    """
    Lifts the units of an AArch64 program, one at a time.
    """

    def __init__(self, context, semantics=None):
        """
        Prepare to lift.

        Args:
            context (ProgramContext): The program's tables, set up for AArch64.
            semantics (Arm64Semantics): Turns stub calls and memory operands into JavaScript; made when omitted.
        """
        self.context = context
        self.semantics = semantics if semantics is not None else Arm64Semantics(context)
        self.fence_offset = context.stubs.tables.instance_members.get(FENCE_MEMBER)

    def lift_unit(self, unit):
        """
        Lift one unit.

        Args:
            unit (Unit): The unit from the function table.

        Returns:
            Lifted: The lifted function.
        """
        return Arm64UnitLifter(self, unit).run()


class Arm64UnitLifter(Interpreter):
    """
    The work of lifting one AArch64 unit.
    """

    def __init__(self, owner, unit):
        """
        Decode the unit and set up its analyses.

        Args:
            owner (Arm64FunctionLifter): The lifter with the shared tables.
            unit (Unit): The unit to lift.
        """
        self.owner = owner
        self.context = owner.context
        self.semantics = owner.semantics
        self.unit = unit
        self.flow = Arm64ControlFlow(self.context.code, unit.start, unit.end)
        self.info = self.context.functions.function(unit.function_id) if unit.function_id is not None else None
        self.temporaries = 0
        self.exit_states = {}
        self.current_address = unit.start
        self.skipped = slow_edges(self.flow, owner.fence_offset)
        self.successors = {start: tuple(target for target in block.successors if (start, target) not in self.skipped) for start, block in self.flow.blocks.items()}
        reachable = set(self.order())
        self.predecessors = {}
        for start, targets in self.successors.items():
            if start not in reachable:
                continue
            for target in targets:
                self.predecessors.setdefault(target, []).append(start)
        self.live_in = self.liveness()
        self.joins = {start for start, sources in self.predecessors.items() if len(sources) > 1}
        self.used_parameters = set()
        self.declared = set()
        self.temporary_names = {}
        self.join_values = {}
        self.join_variables = {}

    def plan_joins(self):
        """
        Decide, for every join, which registers need a variable.

        Blocks are lifted once in reverse postorder with their output thrown
        away. A register live into a join keeps its value when every forward
        predecessor agrees on it and becomes a variable otherwise; loop headers
        use variables for every live register.
        """
        order = self.order()
        place = {start: index for index, start in enumerate(order)}
        for start in order:
            if start in self.joins:
                self.decide_join(start, place)
            self.lift_block(start)
        self.exit_states = {}
        self.declared = set()

    def order(self):
        """
        Reverse postorder of the blocks reachable without slow edges.

        Returns:
            list: Block starts.
        """
        order = []
        seen = {self.flow.start}
        stack = [(self.flow.start, iter(self.successors.get(self.flow.start, ())))]
        while stack:
            start, successors = stack[-1]
            advanced = False
            for successor in successors:
                if successor not in seen and successor in self.successors:
                    seen.add(successor)
                    stack.append((successor, iter(self.successors[successor])))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                order.append(start)
        order.reverse()
        return order

    def decide_join(self, start, place):
        """
        Decide the variables of one join from its predecessors' exit states.

        Args:
            start (int): Join block start.
            place (dict): Reverse postorder position of every block.
        """
        sources = self.predecessors.get(start, [])
        forward = [source for source in sources if place.get(source, -1) < place[start]]
        complete = len(forward) == len(sources) and all(source in self.exit_states for source in forward)
        values = {}
        variables = set()
        for register in self.live_in.get(start, ()):
            if register not in TRACKED:
                continue
            seen = [self.exit_states[source].get(register) for source in forward if source in self.exit_states]
            if complete and seen and all(repr(value) == repr(seen[0]) for value in seen):
                values[register] = seen[0]
            else:
                variables.add(register)
        self.join_values[start] = values
        self.join_variables[start] = variables

    def run(self):
        """
        Lift the unit.

        Returns:
            Lifted: The lifted function.
        """
        self.plan_joins()
        structurer = Structurer(self.flow, self.lift_block, self.skipped)
        body = structurer.run()
        declarations = [Declare(name, None, 'let') for name in sorted(self.declared)]
        if declarations:
            body.statements[0:0] = declarations
        clean(body)
        parameters = rename_locals(body, self.parameters())
        name = self.context.function_name(self.unit.function_id) if self.unit.function_id is not None else 'u{}'.format(self.unit.index)
        return Lifted(self.unit.function_id, name, parameters, body, self.kind(), self.unit)

    def kind(self):
        """
        What sort of function the unit belongs to.

        Returns:
            str: `function`, `async`, `generator`, `async generator`, `arrow`, `async arrow`, `method`, `getter`, `setter` or `class`.
        """
        info = self.info
        if info is None or info.kind is None:
            return 'function'
        kind = info.kind
        words = []
        if kind.is_async:
            words.append('async')
        callable_name = kind.callable_name
        accessor = kind.accessor_name
        if callable_name == 'arrow':
            words.append('arrow')
        elif kind.is_generator:
            words.append('generator')
        elif accessor in ('getter', 'setter'):
            words.append(accessor)
        elif kind.is_constructor:
            words.append('class')
        elif callable_name == 'method':
            words.append('method')
        return ' '.join(words) or 'function'

    def parameters(self):
        """
        Parameter names, as many as the function declares or the code reads.

        Returns:
            list: Names.
        """
        count = 0
        if self.info is not None and self.info.length is not None:
            count = self.info.length
        for index in range(len(ARGUMENT_REGISTERS)):
            if 'a{}'.format(index) in self.used_parameters:
                count = max(count, index + 1)
        return ['a{}'.format(index) for index in range(count)]

    def call_reads(self, target):
        """
        Registers a call or exit to a code offset reads.

        Args:
            target (int): Code offset.

        Returns:
            tuple: Register names, or None when unknown.
        """
        stubs = self.context.stubs
        if not stubs.is_shared(target):
            return None
        return self.semantics.reads(stubs.canonical(target))

    def call_writes(self, target):
        """
        Registers a call to a code offset may change, as the semantics model it.

        Args:
            target (int): Code offset, or None for an indirect call.

        Returns:
            tuple: Register names.
        """
        stubs = self.context.stubs
        if target is None or not stubs.is_shared(target):
            return CALLER_SAVED
        offset = stubs.canonical(target)
        if offset in stubs.listed:
            return STUB_CLOBBERED + (RESULT_REGISTER,)
        leaf = self.context.leaves.classify(offset)
        while leaf is not None and leaf.kind == 'move_then':
            leaf = leaf.details.get('body')
        if leaf is not None and leaf.kind in CALL_KINDS:
            return CALLER_SAVED
        return STUB_CLOBBERED + (RESULT_REGISTER,)

    def liveness(self):
        """
        Registers live on entry to every block.

        Returns:
            dict: Block start to a frozenset of tracked register names.
        """
        uses = {}
        defines = {}
        for start, block in self.flow.blocks.items():
            used = set()
            defined = set()
            for instruction in block.instructions:
                read, written = instruction_effects(instruction, self.flow.inside, self.call_reads, self.call_writes)
                used.update(register for register in read if register not in defined)
                defined.update(written)
            uses[start] = used
            defines[start] = defined
        live = {start: frozenset() for start in self.flow.blocks}
        changed = True
        while changed:
            changed = False
            for start in reversed(list(self.flow.blocks)):
                out = set()
                for successor in self.successors[start]:
                    out |= live.get(successor, frozenset())
                new = frozenset(uses[start] | (out - defines[start]))
                if new != live[start]:
                    live[start] = new
                    changed = True
        return live

    def entry_state(self):
        """
        The state at the unit's start.

        Returns:
            MachineState: Registers bound to the calling convention.
        """
        state = MachineState()
        state.set(THIS_REGISTER, Name('this'))
        for index, register in enumerate(ARGUMENT_REGISTERS):
            state.set(register, Raw('a{}'.format(index), pure=True))
        state.set(CALLEE_REGISTER, Raw('callee', pure=True))
        state.set(COUNT_REGISTER, Raw('arguments.length', pure=True))
        return state

    def state_for(self, start):
        """
        The state a block starts in.

        Args:
            start (int): Block start.

        Returns:
            MachineState: Inherited from a single predecessor, or fresh with join variables.
        """
        if start == self.flow.start:
            return self.entry_state()
        sources = self.predecessors.get(start, [])
        if len(sources) == 1 and sources[0] in self.exit_states:
            return self.exit_states[sources[0]].copy()
        state = MachineState()
        for register, value in self.join_values.get(start, {}).items():
            state.set(register, value)
        variables = self.join_variables.get(start)
        if variables is None:
            variables = {register for register in self.live_in.get(start, ()) if register in TRACKED}
        for register in variables:
            state.set(register, Name(self.variable_of(register)))
        frames = [self.exit_states[source] for source in sources if source in self.exit_states]
        if frames:
            state.stack = frames[0].stack
            state.frame = frames[0].frame
            state.slots = dict(frames[0].slots)
        return state

    def variable_of(self, register):
        """
        Variable name used for a register at joins.

        Args:
            register (str): Tracked register name.

        Returns:
            str: The variable name.
        """
        return 'r_{}'.format(register)

    def temporary(self):
        """
        Name a new temporary, the same one each time the same instruction is lifted.

        Returns:
            str: The name.
        """
        name = self.temporary_names.get(self.current_address)
        if name is None:
            self.temporaries += 1
            name = 't{}'.format(self.temporaries)
            self.temporary_names[self.current_address] = name
        return name

    def lift_block(self, start):
        """
        Lift one block for the structurer.

        Args:
            start (int): Block start.

        Returns:
            tuple: (Block of statements, condition the taken branch needs or None, ending statement or None).
        """
        block = self.flow.blocks[start]
        state = self.state_for(start)
        out = Block()
        ending = None
        condition = None
        for instruction in block.instructions:
            self.current_address = instruction.address
            result = self.step(instruction, state, out)
            if result is not None:
                kind, value = result
                if kind == 'condition':
                    condition = value
                elif kind == 'end':
                    ending = value
                    break
        self.exit_states[start] = state
        if ending is None:
            for successor in self.successors[start]:
                if successor in self.joins:
                    self.write_join(successor, state, out)
            if block.kind == 'branch' and condition is not None and len(block.successors) == 1 and block.exit_target is not None:
                exit_statement = self.leave(block.exit_target, state, out)
                if exit_statement is not None:
                    out.statements.append(If(condition, Block([exit_statement])))
                condition = None
        return out, condition, ending

    def write_join(self, successor, state, out):
        """
        Write registers live into a join to their variables.

        Args:
            successor (int): The join block start.
            state (MachineState): State at the end of the current block.
            out (Block): Statements being emitted.
        """
        variables = self.join_variables.get(successor)
        if variables is None:
            variables = self.live_in.get(successor, ())
        for register in sorted(variables):
            if register not in TRACKED or not state.known(register):
                continue
            value = state.get(register)
            variable = self.variable_of(register)
            if isinstance(value, Name) and value.name == variable:
                continue
            self.declared.add(variable)
            out.statements.append(Do(Assign(Name(variable), as_value(value))))

    def emit_store(self, place, value, out):
        """
        Emit a store to a property or a variable.

        Args:
            place (Node): The Member or Name stored to.
            value (object): The value.
            out (Block): Statements being emitted.
        """
        out.statements.append(Do(Assign(place, as_value(value))))

    def bind(self, expression, state, out, register=RESULT_REGISTER):
        """
        Bind an effectful expression to a temporary and put it in a register.

        Args:
            expression (Node): The expression.
            state (MachineState): Current state.
            out (Block): Statements being emitted.
            register (str): Register that receives the value, or None.
        """
        if register is None:
            out.statements.append(Do(expression))
            return
        name = self.temporary()
        out.statements.append(Declare(name, expression))
        state.set(register, Name(name))

    def call(self, instruction, state, out):
        """
        Interpret `bl` and `blr`.

        Args:
            instruction (Instruction): The call.
            state (MachineState): Current state.
            out (Block): Statements being emitted.
        """
        target = instruction.target
        if target is None:
            callee = self.read_register(instruction.operands[0].name, state) if instruction.operands else Raw('?')
            state.clobber()
            self.bind(Call(as_value(callee), []), state, out)
            return
        unit = self.context.unit_at_start(target)
        if unit is not None:
            self.direct_call(unit, state, out, tail=False)
            return
        stubs = self.context.stubs
        if stubs.is_shared(target):
            self.semantics.call_stub(self, stubs.canonical(target), state, out, tail=False)
            return
        state.clobber()
        self.bind(Call(Raw('code_0x{:x}'.format(target), pure=True), []), state, out)

    def direct_call(self, unit, state, out, tail):
        """
        A call straight to another compiled unit.

        Args:
            unit (Unit): The called unit.
            state (MachineState): Current state.
            out (Block): Statements being emitted.
            tail (bool): Whether this is a tail call.

        Returns:
            Node: The call expression.
        """
        function_id = unit.function_id
        info = self.context.functions.function(function_id) if function_id is not None else None
        count = info.length if info is not None and info.length is not None else 0
        arguments = [as_value(self.read_register(register, state)) for register in ARGUMENT_REGISTERS[:max(count, 0)]]
        if function_id is not None:
            callee = Function(function_id, self.context.function_name(function_id))
        else:
            callee = Name('u{}'.format(unit.index))
        expression = Call(callee, arguments)
        if tail:
            return expression
        state.clobber()
        self.bind(expression, state, out)
        return expression

    def leave(self, target, state, out):
        """
        A branch out of the unit: a tail call into another unit or a stub.

        Args:
            target (int): Code offset branched to, or None for `br`.
            state (MachineState): Current state.
            out (Block): Statements being emitted.

        Returns:
            Statement: The statement that ends the path.
        """
        if target is None:
            return Return(Call(Raw('indirect', pure=True), []))
        unit = self.context.unit_at_start(target)
        if unit is not None:
            return Return(self.direct_call(unit, state, out, tail=True))
        stubs = self.context.stubs
        if stubs.is_shared(target):
            return self.semantics.call_stub(self, stubs.canonical(target), state, out, tail=True)
        return Return(Call(Raw('code_0x{:x}'.format(target), pure=True), []))
