"""
Lift one compiled unit to a JavaScript function.

Blocks are interpreted one instruction at a time over a `MachineState`.
Values flow through registers and stack slots as expressions; calls and
stores become statements, and call results are bound to temporaries. A block
with one predecessor inherits that predecessor's state; at joins, registers
that stay live are written to variables named after them, so values reach the
join explicitly. The structurer then nests the blocks.
"""

import collections

from ..x86 import Immediate, Memory, Register
from .cfg import ControlFlow
from .cleanup import clean
from .idioms import rewrite
from .conditions import condition_of
from .ir import (
    Assign, Binary, Block, Call, Conditional, Declare, Do, Function, If, Literal, Member, Name, Node, Raw, ReferenceStyle, Return,
    Throw,
    placeholder_of,
)
from .local_names import rename_locals
from .state import CALLER_SAVED, MachineState, canonical
from .structure import Structurer
from .values import as_number, as_value

ARGUMENT_REGISTERS = ('rdi', 'rsi', 'rdx', 'rcx')
DIRECT_ARGUMENT_REGISTERS = ('rdi', 'rsi', 'rdx', 'rcx', 'r8', 'r9', 'rax', 'r10')
THIS_REGISTER = 'rax'
CALLEE_REGISTER = 'r8'
COUNT_REGISTER = 'r10'
INSTANCE_REGISTER = 'r13'
CAGE_REGISTER = 'r14'
CLOSURE_CAPTURES_OFFSET = 0x28
TRACKED = ('rax', 'rbx', 'rcx', 'rdx', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11', 'r12', 'r15', 'rbp')
ARITHMETIC = {
    'add': '+', 'sub': '-', 'imul': '*', 'and': '&', 'or': '|', 'xor': '^',
    'shl': '<<', 'sal': '<<', 'shr': '>>>', 'sar': '>>',
}
MOVES = ('mov', 'movzx', 'movsx', 'movsxd', 'movabs')
SETTERS = ('cmp', 'test')

COMPRESSED_REFERENCE_SIZE = 4
COMPRESSED_REFERENCE_SHIFT = 3
Lifted = collections.namedtuple('Lifted', ['function_id', 'name', 'parameters', 'body', 'kind', 'unit'])


def fold(operator, left, right):
    """
    Combine two values with a machine operator, folding known integers.

    Args:
        operator (str): JavaScript operator for the instruction.
        left (object): Left value, an int or a node.
        right (object): Right value, an int or a node.

    Returns:
        object: An int when both are known, else a node.
    """
    if isinstance(left, int) and isinstance(right, int):
        mask = (1 << 64) - 1
        if operator == '+':
            return (left + right) & mask
        if operator == '-':
            return (left - right) & mask
        if operator == '*':
            return (left * right) & mask
        if operator == '&':
            return left & right
        if operator == '|':
            return left | right
        if operator == '^':
            return left ^ right
        if operator == '<<':
            return (left << (right & 63)) & mask
        if operator in ('>>>', '>>'):
            return left >> (right & 63)
    return Binary(operator, as_number(left), as_number(right))


class FunctionLifter(object):
    """
    Lifts the units of a program, one at a time.
    """

    def __init__(self, context, semantics):
        """
        Prepare to lift.

        Args:
            context (ProgramContext): The program's tables.
            semantics (Semantics): Turns stub calls and memory operands into JavaScript.
        """
        self.context = context
        self.semantics = semantics

    def lift_unit(self, unit):
        """
        Lift one unit.

        Args:
            unit (Unit): The unit from the function table.

        Returns:
            Lifted: The lifted function.
        """
        return UnitLifter(self, unit).run()


def compressed_value(value, memory):
    """
    The value behind a compressed reference stored in four bytes.

    Cell references are stored in four bytes as their offset in the cell cage
    shifted right by three; storing such a word stores the cell.

    Args:
        value (object): The stored value.
        memory (Memory): The destination.

    Returns:
        object: The cell for a compressed reference, else the value.
    """
    if memory.size == COMPRESSED_REFERENCE_SIZE and isinstance(value, Binary) and value.operator == '>>>':
        if isinstance(value.right, Literal) and value.right.value == COMPRESSED_REFERENCE_SHIFT:
            return value.left
    return value


class UnitLifter(object):
    """
    The work of lifting one unit.
    """

    def __init__(self, owner, unit):
        """
        Decode the unit and set up its analyses.

        Args:
            owner (FunctionLifter): The lifter with the shared tables.
            unit (Unit): The unit to lift.
        """
        self.owner = owner
        self.context = owner.context
        self.semantics = owner.semantics
        self.unit = unit
        self.flow = ControlFlow(self.context.code, unit.start, unit.end)
        self.info = self.context.functions.function(unit.function_id) if unit.function_id is not None else None
        self.temporaries = 0
        self.exit_states = {}
        self.current_address = unit.start
        self.made_here = 0
        self.field_names = self.semantics.field_names(self) if hasattr(self.semantics, 'field_names') else {}
        self.skipped = self.semantics.slow_edges(self) if hasattr(self.semantics, 'slow_edges') else set()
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
        self.planned = {}
        self.planning = False
        self.stale = False
        self.body = None

    def plan_joins(self):
        """
        Decide, for every join, which registers need a variable.

        Blocks are lifted once in reverse postorder. A register live into a
        join keeps its value when every forward predecessor agrees on it and
        becomes a variable otherwise; loop headers use variables for every
        live register. A block lifted after the decisions of all the joins it
        flows into is kept for the structurer, which would lift it the same
        way. For the others only the writes into the joins are still open, so
        their statements and state before those writes are kept, and the
        structurer writes the joins once every join is decided.
        """
        order = self.order()
        place = {start: index for index, start in enumerate(order)}
        self.planning = True
        for start in order:
            if start in self.joins:
                self.decide_join(start, place)
            result = self.lift_block(start)
            self.planned[start] = self.body if self.stale else result
        self.planning = False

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
        for register in sorted(self.live_in.get(start, ())):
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
        rewrite(body)
        clean(body)
        parameters = rename_locals(body, self.parameters())
        name = self.context.function_name(self.unit.function_id) if self.unit.function_id is not None else 'u{}'.format(self.unit.index)
        return Lifted(self.unit.function_id, name, parameters, body, self.kind(), self.unit)

    def kind(self):
        """
        What sort of function the unit belongs to.

        Returns:
            str: `function`, `async`, `generator`, `async generator`, `arrow`, `async arrow`, `method`, `getter` or `setter`.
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
        info = self.info
        if info is not None and info.length is not None:
            count = info.length
        for index, register in enumerate(ARGUMENT_REGISTERS):
            if 'a{}'.format(index) in self.used_parameters:
                count = max(count, index + 1)
        return ['a{}'.format(index) for index in range(count)]

    def liveness(self):
        """
        Registers live on entry to every block.

        Returns:
            dict: Block start to a frozenset of 64-bit register names.
        """
        uses = {}
        defines = {}
        for start, block in self.flow.blocks.items():
            used = set()
            defined = set()
            for instruction in block.instructions:
                read, written = self.effects(instruction)
                used.update(register for register in read if register not in defined)
                defined.update(written)
            uses[start] = used
            defines[start] = defined
        live = {start: frozenset() for start in self.flow.blocks}
        changed = True
        while changed:
            changed = False
            for start in reversed(list(self.flow.blocks)):
                block = self.flow.blocks[start]
                out = set()
                for successor in self.successors[start]:
                    out |= live.get(successor, frozenset())
                new = frozenset(uses[start] | (out - defines[start]))
                if new != live[start]:
                    live[start] = new
                    changed = True
        return live

    def effects(self, instruction):
        """
        Registers an instruction reads and writes, for liveness.

        Args:
            instruction (Instruction): The instruction.

        Returns:
            tuple: (set of registers read, set of registers written), 64-bit names.
        """
        read = set()
        written = set()
        operands = instruction.operands
        mnemonic = instruction.mnemonic
        for position, operand in enumerate(operands):
            if isinstance(operand, Memory):
                if operand.base:
                    read.add(canonical(operand.base))
                if operand.index:
                    read.add(canonical(operand.index))
            elif isinstance(operand, Register):
                name = canonical(operand.name)
                if position == 0 and (mnemonic in MOVES or mnemonic == 'lea' or mnemonic.startswith('set') or mnemonic == 'pop'):
                    written.add(name)
                elif position == 0 and mnemonic not in SETTERS and mnemonic != 'push':
                    read.add(name)
                    written.add(name)
                else:
                    read.add(name)
        if mnemonic == 'xor' and len(operands) == 2 and isinstance(operands[0], Register) and isinstance(operands[1], Register) and operands[0].name == operands[1].name:
            read.discard(canonical(operands[0].name))
        if instruction.is_call or (instruction.is_jump and not instruction.is_conditional_jump and not self.flow.inside(instruction.target or -1)):
            known = None
            if instruction.target is not None and self.context.stubs.is_shared(instruction.target) and hasattr(self.semantics, 'reads'):
                known = self.semantics.reads(instruction.target)
            read.update(known if known is not None else ('rax', 'rdi', 'rsi', 'rdx', 'rcx', 'r8', 'r9', 'r10', 'r12'))
            if instruction.is_call:
                written.update(CALLER_SAVED)
        if instruction.is_return:
            read.add('rax')
        return read, written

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
        for register in sorted(variables):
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
            register (str): 64-bit register name.

        Returns:
            str: The variable name.
        """
        return 'r_{}'.format(register)

    def temporary(self):
        """
        Name a new temporary.

        Returns:
            str: The name.
        """
        key = (self.current_address, self.made_here)
        self.made_here += 1
        name = self.temporary_names.get(key)
        if name is None:
            self.temporaries += 1
            name = 't{}'.format(self.temporaries)
            self.temporary_names[key] = name
        return name

    def lift_block(self, start):
        """
        Lift one block for the structurer.

        Args:
            start (int): Block start.

        Returns:
            tuple: (Block of statements, condition the taken branch needs or None, ending statement or None).
        """
        if not self.planning and start in self.planned:
            planned = self.planned.pop(start)
            if not isinstance(planned[0], str):
                return planned
            _, statements, condition, state = planned
            state = state.copy()
            self.exit_states[start] = state
            return self.finish_block(start, state, Block(list(statements)), condition)
        block = self.flow.blocks[start]
        state = self.state_for(start)
        out = Block()
        ending = None
        condition = None
        self.stale = False
        for instruction in block.instructions:
            self.current_address = instruction.address
            self.made_here = 0
            result = self.step(instruction, state, out)
            if result is not None:
                kind, value = result
                if kind == 'condition':
                    condition = value
                elif kind == 'end':
                    ending = value
        self.exit_states[start] = state
        if ending is not None:
            return out, condition, ending
        if self.planning and any(successor in self.joins and successor not in self.join_variables for successor in self.successors[start]):
            self.stale = True
            self.body = ('body', list(out.statements), condition, state.copy())
        return self.finish_block(start, state, out, condition)

    def finish_block(self, start, state, out, condition):
        """
        End a block that falls or branches on: write the joins it flows into and leave through its exit.

        Args:
            start (int): Block start.
            state (MachineState): State after the block's instructions, updated in place.
            out (Block): Statements of the block, extended in place.
            condition (Node|None): The condition the taken branch needs.

        Returns:
            tuple: (Block of statements, condition the taken branch needs or None, None).
        """
        block = self.flow.blocks[start]
        for successor in self.successors[start]:
            if successor in self.joins:
                self.write_join(successor, state, out)
        if block.kind == 'branch' and condition is not None and len(block.successors) == 1 and block.exit_target is not None:
            exit_statement = self.leave(block.exit_target, state, out)
            if exit_statement is not None:
                out.statements.append(self.guarded(condition, exit_statement))
            condition = None
        return out, condition, None

    def guarded(self, condition, statement):
        """
        Wrap a statement in an `if`.

        Args:
            condition (Node): The condition.
            statement (Statement): The statement.

        Returns:
            Statement: The guarded statement.
        """
        return If(condition, Block([statement]))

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

    def read(self, operand, state):
        """
        Value of an operand.

        Args:
            operand (object): Register, Immediate or Memory.
            state (MachineState): Current state.

        Returns:
            object: An int or a node.
        """
        if isinstance(operand, Register):
            value = state.get(operand.name)
            if isinstance(value, Raw) and value.value.startswith('a') and value.value[1:].isdigit():
                self.used_parameters.add(value.value)
            return value
        if isinstance(operand, Immediate):
            return operand.value & ((1 << 64) - 1)
        if isinstance(operand, Memory):
            return self.load(operand, state)
        return Raw('?')

    def load(self, memory, state):
        """
        Value read from memory.

        Args:
            memory (Memory): The operand.
            state (MachineState): Current state.

        Returns:
            object: An int or a node.
        """
        slot = state.slot_of(memory)
        if slot is not None:
            value = state.slots.get(slot)
            return value if value is not None else Raw('stack[{}]'.format(slot), pure=True)
        meaning = self.semantics.memory(self, memory, state)
        if meaning is not None:
            return meaning
        if memory.base and memory.index is None:
            base = state.get(memory.base)
            if isinstance(base, Raw) and base.value == 'callee' and memory.displacement >= CLOSURE_CAPTURES_OFFSET:
                return Name('c{}'.format((memory.displacement - CLOSURE_CAPTURES_OFFSET) // 8))
            field = Member(as_value(base), self.semantics.field_name(self, memory, state) or '_{:x}'.format(memory.displacement))
            field.pure = True
            field.size = memory.size or None
            return field
        return Raw('memory[{}]'.format(memory.text()))

    def store(self, memory, value, state, out):
        """
        Write a value to memory.

        Args:
            memory (Memory): The operand.
            value (object): The value.
            state (MachineState): Current state.
            out (Block): Statements being emitted.
        """
        slot = state.slot_of(memory)
        if slot is not None:
            state.slots[slot] = value
            return
        place = self.load(memory, state)
        if isinstance(place, (Member, Name)):
            if isinstance(place, Member):
                place.pure = False
                value = self.settle_reads(place, value, state, out)
            out.statements.append(Do(Assign(place, as_value(compressed_value(value, memory)))))

    def settle_reads(self, place, value, state, out):
        """
        Bind the values that read a field to temporaries before the field is written.

        A register or stack slot can still hold an expression that reads the
        field, such as the old value in a read-modify-write. Printing that
        expression after the write would read the new value, so each one is
        declared first and the register or slot takes the temporary instead.

        Args:
            place (Member): The field about to be written.
            value (object): The value being written.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.

        Returns:
            object: The value to write, a temporary when it read the field.
        """
        key = place.text()
        settled = {}
        for table in (state.registers, state.slots):
            for name, held in list(table.items()):
                if not isinstance(held, Node) or isinstance(held, (Name, Literal)):
                    continue
                if id(held) not in settled:
                    if key not in held.text():
                        continue
                    temporary = self.temporary()
                    out.statements.append(Declare(temporary, held))
                    settled[id(held)] = Name(temporary)
                table[name] = settled[id(held)]
        return settled.get(id(value), value)

    def bind(self, expression, state, out, register='rax'):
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

    def step(self, instruction, state, out):
        """
        Interpret one instruction.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.

        Returns:
            tuple: ('condition', node) for a conditional jump, ('end', statement) for a return or exit, or None.
        """
        mnemonic = instruction.mnemonic
        operands = instruction.operands
        if mnemonic == 'mov' and len(operands) == 2 and isinstance(operands[1], Register) and operands[1].name == 'rsp' and isinstance(operands[0], Register):
            if operands[0].name == 'rbp':
                state.frame = state.stack
                state.forget('rbp')
            else:
                state.set(operands[0].name, Raw('stack[{}]'.format(state.stack), pure=True))
            return None
        if mnemonic == 'mov' and len(operands) == 2 and isinstance(operands[0], Register) and operands[0].name == 'rsp' and isinstance(operands[1], Register) and operands[1].name == 'rbp':
            if state.frame is not None:
                state.stack = state.frame
            return None
        if mnemonic in MOVES and len(operands) == 2:
            value = self.read(operands[1], state)
            if isinstance(operands[0], Register):
                state.set(operands[0].name, value)
            elif isinstance(operands[0], Memory):
                self.store(operands[0], value, state, out)
            return None
        if mnemonic == 'lea' and len(operands) == 2:
            self.lea(operands[0], operands[1], state)
            return None
        if mnemonic == 'xor' and len(operands) == 2 and isinstance(operands[0], Register) and isinstance(operands[1], Register) and operands[0].name == operands[1].name:
            state.set(operands[0].name, 0)
            return None
        if mnemonic in ARITHMETIC and len(operands) == 2 and isinstance(operands[0], Register) and operands[0].name != 'rsp':
            left = state.get(operands[0].name)
            right = self.read(operands[1], state)
            result = fold(ARITHMETIC[mnemonic], left, right)
            state.set(operands[0].name, result)
            state.flags = ('value', as_number(result), None)
            return None
        if mnemonic in SETTERS and len(operands) == 2:
            state.flags = (mnemonic, as_number(self.read(operands[0], state)), as_number(self.read(operands[1], state)))
            return None
        if mnemonic == 'push' and operands:
            state.push(self.read(operands[0], state))
            return None
        if mnemonic == 'pop' and operands:
            value = state.pop()
            if isinstance(operands[0], Register):
                if value is None:
                    state.forget(operands[0].name)
                else:
                    state.set(operands[0].name, value)
            return None
        if mnemonic == 'leave':
            if state.frame is not None:
                state.stack = state.frame
            state.frame = None
            value = state.pop()
            if value is None:
                state.forget('rbp')
            return None
        if instruction.is_call:
            self.call(instruction, state, out)
            return None
        if instruction.is_conditional_jump:
            return ('condition', condition_of(state.flags, mnemonic))
        if instruction.is_return:
            return ('end', Return(as_value(state.get('rax'))))
        if instruction.is_jump:
            if instruction.target is not None and self.flow.inside(instruction.target):
                return None
            return ('end', self.leave(instruction.target, state, out))
        if mnemonic in ('int3', 'hlt', 'ud2'):
            return ('end', Throw(Raw('unreachable', pure=True)))
        if mnemonic.startswith('set') and operands and isinstance(operands[0], Register):
            test = condition_of(state.flags, 'j' + mnemonic[3:])
            if test is not None:
                state.set(operands[0].name, test)
            else:
                state.forget(operands[0].name)
            return None
        if mnemonic.startswith('cmov') and len(operands) == 2 and isinstance(operands[0], Register):
            test = condition_of(state.flags, 'j' + mnemonic[4:])
            if test is not None:
                state.set(operands[0].name, Conditional(test, as_value(self.read(operands[1], state)), as_value(state.get(operands[0].name))))
            else:
                state.forget(operands[0].name)
            return None
        if mnemonic in ('neg', 'not', 'inc', 'dec') and operands and isinstance(operands[0], Register):
            value = state.get(operands[0].name)
            if mnemonic == 'neg':
                result = fold('-', 0, value)
            elif mnemonic == 'not':
                result = fold('^', value, (1 << 64) - 1)
            else:
                result = fold('+' if mnemonic == 'inc' else '-', value, 1)
            state.set(operands[0].name, result)
            state.flags = ('value', as_number(result), None)
            return None
        if mnemonic in ('nop', 'endbr64', 'pause') or mnemonic.startswith('prefetch'):
            return None
        if mnemonic in ('sub', 'add') and len(operands) == 2 and isinstance(operands[0], Register) and operands[0].name == 'rsp':
            if isinstance(operands[1], Immediate):
                delta = operands[1].value
                state.stack += -delta if mnemonic == 'sub' else delta
            return None
        for operand in operands[:1]:
            if isinstance(operand, Register):
                if operand.name == 'rsp':
                    continue
                state.forget(operand.name)
            elif isinstance(operand, Memory) and state.slot_of(operand) is not None:
                state.slots.pop(state.slot_of(operand), None)
        state.flags = None
        return None

    def lea(self, destination, memory, state):
        """
        Interpret `lea`.

        Args:
            destination (Register): Written register.
            memory (Memory): Address expression.
            state (MachineState): Current state.
        """
        if not isinstance(destination, Register) or not isinstance(memory, Memory):
            return
        if destination.name == 'rsp':
            if memory.base == 'rsp' and memory.index is None:
                state.stack += memory.displacement
            elif memory.base == 'rbp' and memory.index is None and state.frame is not None:
                state.stack = state.frame + memory.displacement
            return
        if memory.base == CAGE_REGISTER:
            if memory.index is None:
                state.set(destination.name, memory.displacement & ((1 << 64) - 1))
            else:
                state.set(destination.name, state.get(memory.index))
            return
        if memory.base == 'rsp' and memory.index is None:
            state.set(destination.name, Raw('stack[{}]'.format(state.stack + memory.displacement), pure=True))
            return
        if memory.base in (None, 'rip'):
            state.set(destination.name, Raw('code[0x{:x}]'.format(memory.absolute or memory.displacement), pure=True))
            return
        value = state.get(memory.base)
        if memory.index is not None:
            value = fold('+', value, fold('*', state.get(memory.index), memory.scale))
        if memory.displacement:
            value = fold('+', value, memory.displacement & ((1 << 64) - 1))
        state.set(destination.name, value)

    def call(self, instruction, state, out):
        """
        Interpret a call.

        Args:
            instruction (Instruction): The call.
            state (MachineState): Current state.
            out (Block): Statements being emitted.
        """
        target = instruction.target
        if target is None:
            callee = self.read(instruction.operands[0], state) if instruction.operands else Raw('?')
            state.clobber()
            self.bind(Call(as_value(callee), []), state, out)
            return
        unit = self.context.unit_at_start(target)
        if unit is not None:
            self.direct_call(unit, state, out, tail=False)
            return
        if self.context.stubs.is_shared(target):
            self.semantics.call_stub(self, target, state, out, tail=False)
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
        arguments = []
        for register in DIRECT_ARGUMENT_REGISTERS[:max(count, 0)]:
            arguments.append(as_value(state.get(register)))
        if function_id is not None:
            callee = Function(function_id, self.context.function_name(function_id))
        else:
            callee = Name('u{}'.format(unit.index))
        expression = Call(callee, arguments)
        if tail:
            return expression
        state.clobber(('rax', 'r11'))
        self.bind(expression, state, out)
        return expression

    def leave(self, target, state, out):
        """
        A jump out of the unit: a tail call into another unit or a stub.

        Args:
            target (int): Code offset jumped to.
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
        if self.context.stubs.is_shared(target):
            return self.semantics.call_stub(self, target, state, out, tail=True)
        return Return(Call(Raw('code_0x{:x}'.format(target), pure=True), []))


def render_function(lifted):
    """
    Print a lifted function.

    Args:
        lifted (Lifted): The function.

    Returns:
        str: JavaScript source.
    """
    kind = lifted.kind
    prefix = 'async ' if kind.startswith('async') else ''
    star = '*' if 'generator' in kind else ''
    name = lifted.name
    if ReferenceStyle.placeholders and lifted.function_id is not None:
        name = placeholder_of(lifted.function_id)
    head = '{}function{} {}({}) {{'.format(prefix, star, name, ', '.join(lifted.parameters))
    if 'getter' in kind:
        head = '/* getter */ ' + head
    elif 'setter' in kind:
        head = '/* setter */ ' + head
    elif 'arrow' in kind:
        head = '/* arrow */ ' + head
    lines = [head]
    lines.extend(lifted.body.lines('  '))
    lines.append('}')
    return '\n'.join(lines)

