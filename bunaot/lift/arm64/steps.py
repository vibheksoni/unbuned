"""
Interpretation of single AArch64 instructions over a `MachineState`.

`Interpreter` is the part of the unit lifter that steps through a block. Data
processing folds known integers and builds expressions otherwise; an address
built from the instance, the code part or the stack stays an address, so a
later load names what the two steps reach together. Loads and stores follow
the stack slots and the instance, pre- and post-index forms write their base
back, and pairs move two registers. Compares record the flags for the
branches, the conditional selects and `cset` that read them.
"""

from ...arm64 import Immediate, Memory, Register, Shift
from ...arm64.operands import Condition
from ..ir import Binary, Call, Conditional, Member, Name, Raw, Return, Throw, Unary
from ..values import as_number, as_value
from .addresses import CodeAddress, InstanceAddress
from .conditions import compare_branch_condition, condition_of
from .conventions import CAGE_REGISTER, CLOSURE_CAPTURES_OFFSET, FRAME_REGISTER, NUMBER_TAG, STACK_REGISTER
from .state import MASK32, MASK64, canonical, is_general, size_of
from .steps_float import FloatInterpreter

NOPS = frozenset((
    'nop', 'hint', 'dmb', 'dsb', 'isb', 'prfm', 'prfum', 'bti', 'paciasp', 'autiasp', 'pacibsp', 'autibsp',
    'xpaclri', 'yield', 'csdb', 'clrex', 'sev', 'sevl', 'wfe', 'wfi', 'esb', 'psb', 'pacia', 'autia', 'pacib', 'autib',
))
ARITHMETIC = {
    'add': '+', 'sub': '-', 'mul': '*', 'and': '&', 'orr': '|', 'eor': '^',
    'lsl': '<<', 'lsr': '>>>', 'asr': '>>', 'sdiv': '/', 'udiv': '/',
}
FLAG_ARITHMETIC = {'adds': '+', 'subs': '-', 'ands': '&'}
LOADS = frozenset((
    'ldr', 'ldur', 'ldrb', 'ldurb', 'ldrh', 'ldurh', 'ldrsb', 'ldursb', 'ldrsh', 'ldursh', 'ldrsw', 'ldursw',
    'ldar', 'ldarb', 'ldarh', 'ldapr', 'ldaprb', 'ldaprh', 'ldapur', 'ldxr', 'ldaxr', 'ldxrb', 'ldaxrb', 'ldxrh', 'ldaxrh',
))
LOAD_PAIRS = frozenset(('ldp', 'ldpsw', 'ldnp', 'ldxp', 'ldaxp'))
STORES = frozenset(('str', 'stur', 'strb', 'sturb', 'strh', 'sturh', 'stlr', 'stlrb', 'stlrh', 'stlur'))
STORE_PAIRS = frozenset(('stp', 'stnp'))
EXTENDS = {'sxtw': 32, 'sxth': 16, 'sxtb': 8, 'uxtw': 32, 'uxth': 16, 'uxtb': 8}
TRAPS = frozenset(('udf', 'brk', 'hlt'))
LENGTH_OFFSET = -8
BOOLEAN_OPERATORS = frozenset(('===', '!==', '==', '!=', '<', '<=', '>', '>=', '&&', '||'))
FLAG_SETTERS = frozenset(('adcs', 'sbcs', 'negs', 'ngcs', 'bics', 'ccmp', 'ccmn', 'fccmp', 'fccmpe', 'setf8', 'setf16'))


def fold(operator, left, right):
    """
    Combine two values with a machine operator, folding known integers and addresses.

    Adding the number tag to an unboxed int32, or or-ing it in, boxes the
    int32, which JavaScript does not see; so does taking it away.

    Args:
        operator (str): JavaScript operator for the instruction.
        left (object): Left value, an int or a node.
        right (object): Right value, an int or a node.

    Returns:
        object: An int when both are known, an address moved by a constant, else a node.
    """
    if isinstance(left, int) and isinstance(right, int):
        if operator == '+':
            return (left + right) & MASK64
        if operator == '-':
            return (left - right) & MASK64
        if operator == '*':
            return (left * right) & MASK64
        if operator == '&':
            return left & right
        if operator == '|':
            return left | right
        if operator == '^':
            return left ^ right
        if operator == '<<':
            return (left << (right & 63)) & MASK64
        if operator in ('>>>', '>>'):
            return left >> (right & 63)
        if operator == '/' and right:
            return left // right
    if isinstance(left, (InstanceAddress, CodeAddress)) and isinstance(right, int) and operator in ('+', '-'):
        delta = right if right < (1 << 63) else right - (1 << 64)
        return left.moved(delta if operator == '+' else -delta)
    if operator in ('+', '|', '-') and right == NUMBER_TAG and not isinstance(left, int):
        return left
    if operator in ('+', '|') and left == NUMBER_TAG and not isinstance(right, int):
        return right
    if operator == '&' and isinstance(right, int) and right == MASK64:
        return left
    if operator == '^' and right == 1 and is_boolean(left):
        return Unary('!', left)
    return Binary(operator, as_number(left), as_number(right))


def is_boolean(value):
    """
    Whether an expression is known to be a boolean.

    Args:
        value (object): An int or a node.

    Returns:
        bool: True for `Boolean(...)`, negations and comparisons.
    """
    if isinstance(value, Call):
        return isinstance(value.callee, Name) and value.callee.name == 'Boolean'
    if isinstance(value, Unary):
        return value.operator == '!'
    if isinstance(value, Binary):
        return value.operator in BOOLEAN_OPERATORS
    return False


def shifted(value, shift):
    """
    Apply the shift or extension of a second source operand.

    Args:
        value (object): The operand's value.
        shift (Shift): Its shift or extension, or None.

    Returns:
        object: The value after it.
    """
    if shift is None:
        return value
    kind = shift.kind
    amount = shift.amount or 0
    if kind in ('uxtw', 'uxth', 'uxtb', 'sxtw', 'sxth', 'sxtb', 'uxtx', 'sxtx'):
        if isinstance(value, int) and kind.startswith('u') and kind != 'uxtx':
            value &= (1 << EXTENDS[kind]) - 1
        return fold('<<', value, amount) if amount else value
    if kind == 'lsl':
        return fold('<<', value, amount) if amount else value
    if kind == 'lsr':
        return fold('>>>', value, amount) if amount else value
    if kind == 'asr':
        return fold('>>', value, amount) if amount else value
    return Raw('?', pure=True) if not isinstance(value, int) else value


class Interpreter(FloatInterpreter):
    """
    Steps AArch64 instructions for the unit lifter.
    """

    def read_register(self, name, state):
        """
        Value of a register, noting parameters that are read.

        Args:
            name (str): Register name.
            state (MachineState): Current state.

        Returns:
            object: An int or a node.
        """
        value = state.get(name)
        if isinstance(value, Raw) and value.value.startswith('a') and value.value[1:].isdigit():
            self.used_parameters.add(value.value)
        return value

    def source(self, operands, state):
        """
        Value of the second source of a data processing instruction, with its shift.

        Args:
            operands (tuple): The operands after the first source.
            state (MachineState): Current state.

        Returns:
            object: The value.
        """
        if not operands:
            return Raw('?', pure=True)
        first = operands[0]
        shift = operands[1] if len(operands) > 1 and isinstance(operands[1], Shift) else None
        if isinstance(first, Immediate):
            value = first.value & MASK64
        elif isinstance(first, Register):
            value = self.read_register(first.name, state)
        else:
            return Raw('?', pure=True)
        return shifted(value, shift)

    def step(self, instruction, state, out):
        """
        Interpret one instruction.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.

        Returns:
            tuple: ('condition', node) for a conditional branch, ('end', statement) for a return or exit, or None.
        """
        mnemonic = instruction.mnemonic
        operands = instruction.operands
        if mnemonic in NOPS:
            return None
        if instruction.is_call:
            self.call(instruction, state, out)
            return None
        if instruction.is_conditional_jump:
            return ('condition', self.branch_condition(instruction, state))
        if instruction.is_return:
            return ('end', Return(as_value(state.get('x0'))))
        if instruction.is_jump:
            if instruction.target is not None and self.flow.inside(instruction.target):
                return None
            return ('end', self.leave(instruction.target, state, out))
        if mnemonic in TRAPS or mnemonic == '(bad)':
            return ('end', Throw(Raw('unreachable', pure=True)))
        if mnemonic in LOADS or mnemonic in LOAD_PAIRS:
            self.interpret_load(instruction, state)
            return None
        if mnemonic in STORES or mnemonic in STORE_PAIRS:
            self.interpret_store(instruction, state, out)
            return None
        if self.interpret_data(instruction, state):
            return None
        if self.interpret_float(instruction, state):
            return None
        if operands and isinstance(operands[0], Register) and canonical(operands[0].name) != STACK_REGISTER:
            state.forget(operands[0].name)
        if mnemonic in FLAG_SETTERS:
            state.flags = None
        return None

    def branch_condition(self, instruction, state):
        """
        The condition under which a conditional branch is taken.

        Args:
            instruction (Instruction): `b.cond`, `cbz`, `cbnz`, `tbz` or `tbnz`.
            state (MachineState): Current state.

        Returns:
            Node: The condition, or None when unknown.
        """
        mnemonic = instruction.mnemonic
        if mnemonic.startswith('b.'):
            return condition_of(state.flags, mnemonic[2:])
        value = as_number(self.read_register(instruction.operands[0].name, state))
        bit = instruction.operands[1].value if mnemonic in ('tbz', 'tbnz') else None
        return compare_branch_condition(mnemonic, value, bit)

    def interpret_data(self, instruction, state):
        """
        Interpret moves, arithmetic, compares and conditional selects.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.

        Returns:
            bool: True when the instruction was one of them.
        """
        mnemonic = instruction.mnemonic
        operands = instruction.operands
        if not operands or not isinstance(operands[0], Register) or not is_general(operands[0].name) and canonical(operands[0].name) != STACK_REGISTER:
            return False
        destination = operands[0].name
        if mnemonic in ('adr', 'adrp') and len(operands) == 2 and isinstance(operands[1], Immediate):
            state.set(destination, CodeAddress(operands[1].value))
            return True
        if mnemonic == 'mov' and len(operands) == 2:
            self.move(destination, operands[1], state)
            return True
        if mnemonic == 'movk' and len(operands) >= 2:
            shift = operands[2].amount if len(operands) > 2 and isinstance(operands[2], Shift) else 0
            previous = state.get(destination)
            if isinstance(previous, int):
                state.set(destination, (previous & ~(0xFFFF << shift)) | ((operands[1].value & 0xFFFF) << shift))
            else:
                state.forget(destination)
            return True
        if mnemonic in ('cmp', 'cmn', 'tst') and len(operands) >= 2:
            left = as_number(self.read_register(destination, state))
            right = self.source(operands[1:], state)
            if mnemonic == 'cmn':
                right = (-right) & MASK64 if isinstance(right, int) else Unary('-', as_number(right))
            state.flags = ('tst' if mnemonic == 'tst' else 'cmp', left, as_number(right))
            return True
        if mnemonic in ARITHMETIC and len(operands) >= 3:
            self.arithmetic(mnemonic, ARITHMETIC[mnemonic], operands, state)
            return True
        if mnemonic in FLAG_ARITHMETIC and len(operands) >= 3:
            left = self.read_register(operands[1].name, state)
            right = self.source(operands[2:], state)
            state.set(destination, fold(FLAG_ARITHMETIC[mnemonic], left, right))
            if mnemonic == 'ands':
                state.flags = ('tst', as_number(left), as_number(right))
            elif mnemonic == 'adds':
                negated = (-right) & MASK64 if isinstance(right, int) else Unary('-', as_number(right))
                state.flags = ('cmp', as_number(left), as_number(negated))
            else:
                state.flags = ('cmp', as_number(left), as_number(right))
            return True
        if mnemonic in ('mvn', 'neg') and len(operands) >= 2:
            value = self.source(operands[1:], state)
            state.set(destination, fold('^', value, MASK64) if mnemonic == 'mvn' else fold('-', 0, value))
            return True
        if mnemonic in EXTENDS and len(operands) == 2:
            value = self.read_register(operands[1].name, state)
            if isinstance(value, int):
                bits = EXTENDS[mnemonic]
                value &= (1 << bits) - 1
                if mnemonic.startswith('s') and value >> (bits - 1):
                    value -= 1 << bits
            state.set(destination, value)
            return True
        if mnemonic in ('madd', 'msub') and len(operands) == 4:
            product = fold('*', self.read_register(operands[1].name, state), self.read_register(operands[2].name, state))
            state.set(destination, fold('+' if mnemonic == 'madd' else '-', self.read_register(operands[3].name, state), product))
            return True
        if mnemonic in ('ubfx', 'sbfx') and len(operands) == 4:
            value = fold('>>>', self.read_register(operands[1].name, state), operands[2].value)
            state.set(destination, fold('&', value, (1 << operands[3].value) - 1))
            return True
        return self.conditional_select(instruction, state)

    def move(self, destination, operand, state):
        """
        Interpret `mov`, which also sets up and tears down the frame.

        Args:
            destination (str): Written register.
            operand (object): Source register or immediate.
            state (MachineState): State, updated in place.
        """
        full = canonical(destination)
        if isinstance(operand, Register) and canonical(operand.name) == STACK_REGISTER:
            if full == FRAME_REGISTER:
                state.frame = state.stack
                state.forget(FRAME_REGISTER)
            elif full != STACK_REGISTER:
                state.set(destination, Raw('stack[{}]'.format(state.stack), pure=True))
            return
        if full == STACK_REGISTER:
            if isinstance(operand, Register) and canonical(operand.name) == FRAME_REGISTER and state.frame is not None:
                state.stack = state.frame
            return
        if isinstance(operand, Immediate):
            state.set(destination, operand.value & MASK64)
        elif isinstance(operand, Register):
            value = self.read_register(operand.name, state)
            if isinstance(value, int) and size_of(operand.name) == 4:
                value &= MASK32
            state.set(destination, value)
        else:
            state.forget(destination)

    def arithmetic(self, mnemonic, operator, operands, state):
        """
        Interpret a three-operand data processing instruction.

        Args:
            mnemonic (str): The mnemonic.
            operator (str): Its JavaScript operator.
            operands (tuple): Destination, first source, second source and its shift.
            state (MachineState): State, updated in place.
        """
        destination = operands[0].name
        first = operands[1]
        first_name = canonical(first.name) if isinstance(first, Register) else None
        if canonical(destination) == STACK_REGISTER:
            right = self.source(operands[2:], state)
            if first_name == STACK_REGISTER and isinstance(right, int) and mnemonic in ('add', 'sub'):
                state.stack += right if mnemonic == 'add' else -right
            elif first_name == FRAME_REGISTER and isinstance(right, int) and state.frame is not None and mnemonic in ('add', 'sub'):
                state.stack = state.frame + (right if mnemonic == 'add' else -right)
            return
        if first_name == STACK_REGISTER and mnemonic in ('add', 'sub'):
            right = self.source(operands[2:], state)
            if isinstance(right, int):
                state.set(destination, Raw('stack[{}]'.format(state.stack + (right if mnemonic == 'add' else -right)), pure=True))
            else:
                state.forget(destination)
            return
        if first_name == CAGE_REGISTER and mnemonic == 'add':
            second = operands[2]
            if isinstance(second, Immediate):
                state.set(destination, second.value & MASK64)
            else:
                state.set(destination, self.read_register(second.name, state))
            return
        if not isinstance(first, Register):
            state.forget(destination)
            return
        left = self.read_register(first.name, state)
        right = self.source(operands[2:], state)
        state.set(destination, fold(operator, left, right))

    def conditional_select(self, instruction, state):
        """
        Interpret the conditional selects and `cset`.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.

        Returns:
            bool: True when the instruction was one of them.
        """
        mnemonic = instruction.mnemonic
        operands = instruction.operands
        if not operands or not isinstance(operands[-1], Condition):
            return False
        destination = operands[0].name
        test = condition_of(state.flags, operands[-1].name)
        if test is None:
            state.forget(destination)
            return True
        if mnemonic == 'cset':
            state.set(destination, test)
        elif mnemonic == 'csel' and len(operands) == 4:
            yes = as_value(self.read_register(operands[1].name, state))
            no = as_value(self.read_register(operands[2].name, state))
            state.set(destination, Conditional(test, yes, no))
        elif mnemonic == 'csinc' and len(operands) == 4:
            yes = as_value(self.read_register(operands[1].name, state))
            no = as_number(fold('+', self.read_register(operands[2].name, state), 1))
            state.set(destination, Conditional(test, yes, no))
        elif mnemonic == 'cinc' and len(operands) == 3:
            value = self.read_register(operands[1].name, state)
            state.set(destination, Conditional(test, as_number(fold('+', value, 1)), as_number(value)))
        elif mnemonic == 'cneg' and len(operands) == 3:
            value = self.read_register(operands[1].name, state)
            state.set(destination, Conditional(test, as_number(fold('-', 0, value)), as_number(value)))
        else:
            state.forget(destination)
        return True

    def address_parts(self, memory):
        """
        Split a memory operand into the address it reads and the write-back it makes.

        Args:
            memory (Memory): The operand.

        Returns:
            tuple: (Memory without write-back, displacement written back to the base or None).
        """
        if memory.mode == 'post':
            plain = Memory(memory.base, memory.index, memory.extend, memory.shift, 0, memory.size)
            return plain, memory.displacement
        if memory.mode == 'pre':
            plain = Memory(memory.base, memory.index, memory.extend, memory.shift, memory.displacement, memory.size)
            return plain, memory.displacement
        return memory, None

    def write_back(self, memory, delta, state):
        """
        Move the base of a pre- or post-index access.

        Args:
            memory (Memory): The operand.
            delta (int): Displacement written back, or None.
            state (MachineState): State, updated in place.
        """
        if delta is None:
            return
        if canonical(memory.base) == STACK_REGISTER:
            state.stack += delta
            return
        state.set(memory.base, fold('+', state.get(memory.base), delta & MASK64))

    def interpret_load(self, instruction, state):
        """
        Interpret a load or a load pair.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.
        """
        operands = instruction.operands
        memory = operands[-1]
        registers = [operand for operand in operands[:-1] if isinstance(operand, Register)]
        if isinstance(memory, Immediate):
            for register in registers:
                state.set(register.name, Raw('code[0x{:x}]'.format(memory.value), pure=True))
            return
        if not isinstance(memory, Memory):
            for register in registers:
                state.forget(register.name)
            return
        plain, delta = self.address_parts(memory)
        values = []
        for place, register in enumerate(registers[:2]):
            size = size_of(register.name)
            moved = Memory(plain.base, plain.index, plain.extend, plain.shift, plain.displacement + place * size, size)
            values.append(self.load(moved, state))
        self.write_back(memory, delta, state)
        for register, value in zip(registers, values):
            state.set(register.name, value)

    def interpret_store(self, instruction, state, out):
        """
        Interpret a store or a store pair.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
        """
        operands = instruction.operands
        memory = operands[-1]
        registers = [operand for operand in operands[:-1] if isinstance(operand, Register)]
        if not isinstance(memory, Memory):
            return
        plain, delta = self.address_parts(memory)
        for place, register in enumerate(registers[:2]):
            size = size_of(register.name)
            moved = Memory(plain.base, plain.index, plain.extend, plain.shift, plain.displacement + place * size, size)
            self.store(moved, self.read_register(register.name, state), state, out)
        self.write_back(memory, delta, state)

    def load(self, memory, state):
        """
        Value read from memory.

        Args:
            memory (Memory): The operand, without write-back.
            state (MachineState): Current state.

        Returns:
            object: An int or a node.
        """
        slot = state.slot_of(memory)
        if slot is not None:
            value = state.slots.get(slot)
            return value if value is not None else Raw('stack[{}]'.format(slot), pure=True)
        base = state.get(memory.base)
        displacement = memory.displacement
        if isinstance(base, InstanceAddress):
            return self.semantics.instance_value(base.offset + displacement, memory.index is not None)
        if isinstance(base, CodeAddress):
            return Raw('code[0x{:x}]'.format(base.address + displacement), pure=True)
        if memory.index is not None:
            index = self.read_register(memory.index, state)
            return Member(as_value(base), as_value(index))
        if isinstance(base, Raw) and base.value == 'callee' and displacement >= CLOSURE_CAPTURES_OFFSET:
            return Name('c{}'.format((displacement - CLOSURE_CAPTURES_OFFSET) // 8))
        if displacement == LENGTH_OFFSET:
            return Member(as_value(base), 'length')
        if displacement < 0:
            return Member(as_value(base), '_m{:x}'.format(-displacement))
        return Member(as_value(base), '_{:x}'.format(displacement))

    def store(self, memory, value, state, out):
        """
        Write a value to memory.

        Args:
            memory (Memory): The operand, without write-back.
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
            self.emit_store(place, value, out)
