"""
Symbolic walk over the machine code of shared stub bodies.

A walk starts at a code offset with every register holding its own entry
value. It follows fall-through, direct jumps inside shared code and both sides
of every branch whose outcome depends on an unknown value, and ends each path
at a return, a trap, a jump out of shared code or an indirect jump. Calls do
not end a path: the walk records them, clobbers the caller-saved registers and
carries on, so a slow path that calls the runtime and returns is seen whole.

Values are small tuples that compare equal across paths:

* ('imm', value) is a constant masked to 64 bits;
* ('in', name) is the value a register held when the body was entered;
* ('inst', offset) is the instance pointer plus a constant, the instance
  pointer itself being ('inst', 0);
* ('instx', offset, index, scale) is the instance pointer plus a scaled index
  and a constant;
* ('cage', offset) is the cell cage base, which the code keeps in r14;
* ('stack', offset) is the stack pointer plus a constant;
* ('runtime',) is the runtime table, loaded from the first word of the instance;
* ('mem', address, size) is a value read from memory that the path did not store;
* ('addr', base, index, scale, displacement) is any other address;
* ('low', size, value) is the low bytes of a wider value;
* ('zx', size, value) and ('sx', size, value) are extensions of a narrower value;
* ('op', name, left, right, size) is arithmetic on symbolic values;
* ('select', condition, old, new) is a conditional move with an unknown outcome;
* ('clobbered', target, register) is a caller-saved register after a call;
* ('unknown', mnemonic, address) is anything the walk does not model.

Each path records its events in order: ('read', address, size) for a load from
the instance, ('call', target) for a direct call into shared code,
('call_fn', target) for a direct call out of it, ('rt', index, arguments) for a
call through the runtime table, where arguments are the values of
ARGUMENT_REGISTERS at the call, ('dispatch', value) for any other indirect call
or jump, ('tail', target) for a direct jump out of shared code and
('jump', target) for a direct jump inside it. A branch decided by an unknown
value adds ('guard', condition, kind, left, right, size, taken) to the guards
of the path instead.
"""

import collections

from ..x86 import DecodeError, Immediate, Memory, Register, decode
from ..x86.registers import GPR8_NAMES, GPR16_NAMES, GPR32_NAMES, GPR64_NAMES
from .leaf_stubs_handlers import ARITHMETIC_HANDLERS, DATA_HANDLERS, handle_conditional_move
from .leaf_stubs_values import (
    CAGE_REGISTER,
    INSTANCE_REGISTER,
    MASK32,
    STACK_REGISTER,
    evaluate,
    flags_operands,
    immediate_value,
    is_imm,
    make_address,
    mask_of,
)

MAX_PATHS = 40

MAX_STEPS = 240

MAX_VISITS = 2

CALLER_SAVED = ('rax', 'rcx', 'rdx', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11')

ARGUMENT_REGISTERS = ('rax', 'rbx', 'rcx', 'rdx', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11', 'r12')




LEGACY_HIGH_BYTES = {'ah': 'rax', 'ch': 'rcx', 'dh': 'rdx', 'bh': 'rbx'}

UNCONDITIONAL_TERMINALS = frozenset(['int3', 'ud2', 'hlt'])

Path = collections.namedtuple('Path', ['events', 'guards', 'end', 'regs', 'flags', 'stores'])

def build_canonical_names():
    """
    Map every general-purpose register name to its 64-bit register.

    Returns:
        dict: Register name (any width) to the 64-bit name.
    """
    names = {}
    for index, name in enumerate(GPR64_NAMES):
        names[name] = name
        names[GPR32_NAMES[index]] = name
        names[GPR16_NAMES[index]] = name
        names[GPR8_NAMES[index]] = name
    names.update(LEGACY_HIGH_BYTES)
    return names

CANONICAL = build_canonical_names()

def shift_of(name):
    """
    Bit position of a high byte register.

    Args:
        name (str): Register name.

    Returns:
        int: 8 for ah, ch, dh and bh, otherwise 0.
    """
    return 8 if name in LEGACY_HIGH_BYTES else 0

class State(object):
    """
    The registers, flags, stores, guards and events of one path so far.
    """

    __slots__ = ('regs', 'flags', 'stores', 'guards', 'events', 'steps', 'visits')

    def __init__(self):
        """
        Start a path with every register holding its entry value.
        """
        self.regs = {}
        for name in GPR64_NAMES:
            self.regs[name] = ('in', name)
        self.regs[INSTANCE_REGISTER] = ('inst', 0)
        self.regs[CAGE_REGISTER] = ('cage', 0)
        self.regs[STACK_REGISTER] = ('stack', 0)
        self.flags = None
        self.stores = {}
        self.guards = ()
        self.events = ()
        self.steps = 0
        self.visits = {}

    def fork(self):
        """
        Copy the state so that a branch can continue on its own.

        Returns:
            State: A copy that shares no mutable parts with this state.
        """
        clone = State.__new__(State)
        clone.regs = dict(self.regs)
        clone.flags = self.flags
        clone.stores = dict(self.stores)
        clone.guards = self.guards
        clone.events = self.events
        clone.steps = self.steps
        clone.visits = dict(self.visits)
        return clone

    def record(self, event):
        """
        Append an event to the path.

        Args:
            event (tuple): The event to record.
        """
        self.events = self.events + (event,)

    def guard(self, condition, kind, left, right, size, taken):
        """
        Append a branch outcome that the walk could not decide.

        Args:
            condition (str): The condition code, such as `e` or `a`.
            kind (str): Flags kind the branch read: cmp, test or unknown.
            left (tuple): Left operand of the flags.
            right (tuple): Right operand of the flags.
            size (int): Operand size in bytes.
            taken (bool): Whether the branch was taken on this path.
        """
        self.guards = self.guards + (('guard', condition, kind, left, right, size, taken),)

class Walker(object):
    """
    Walks the bodies of shared stubs and returns every path through them.
    """

    def __init__(self, code, end_of_shared_code):
        """
        Prepare a walker over one image's code.

        Args:
            code (bytes): The image's code part.
            end_of_shared_code (int): Code offset of the first function; shared code ends there.
        """
        self.code = code
        self.end = end_of_shared_code
        self.decoded = {}

    def is_shared(self, offset):
        """
        Whether a code offset lies in shared code.

        Args:
            offset (int): Code offset.

        Returns:
            bool: True below the first function.
        """
        return 0 <= offset < self.end

    def instruction(self, offset):
        """
        Decode the instruction at a code offset, caching the result.

        Args:
            offset (int): Code offset.

        Returns:
            Instruction|None: The instruction, or None when the bytes do not decode.
        """
        if offset not in self.decoded:
            try:
                self.decoded[offset] = decode(self.code, offset, offset)
            except DecodeError:
                self.decoded[offset] = None
            except IndexError:
                self.decoded[offset] = None
        return self.decoded[offset]

    def paths(self, start):
        """
        Enumerate the paths through a body, from its first instruction to each end.

        Args:
            start (int): Code offset of the body.

        Returns:
            list: Path tuples, at most MAX_PATHS of them.
        """
        finished = []
        pending = [(start, State())]
        while pending and len(finished) < MAX_PATHS:
            offset, state = pending.pop()
            while True:
                outcome = self.advance(offset, state, pending)
                if outcome is None:
                    break
                if outcome[0] == 'end':
                    finished.append(self.finish(state, outcome[1]))
                    break
                offset = outcome[1]
        return finished

    def finish(self, state, end):
        """
        Freeze a finished path.

        Args:
            state (State): The path's state at its end.
            end (str): How the path ended: ret, trap, tail, dispatch, budget or loop.

        Returns:
            Path: The path.
        """
        return Path(state.events, state.guards, end, state.regs, state.flags, state.stores)

    def advance(self, offset, state, pending):
        """
        Execute one instruction of a path, or fork at a branch.

        Args:
            offset (int): Code offset of the instruction.
            state (State): The path's state, updated in place.
            pending (list): Paths still to walk, extended with the other side of a fork.

        Returns:
            tuple|None: ('next', offset) to continue at an offset, ('end', kind) when the path ends, or None to stop.
        """
        if state.steps >= MAX_STEPS:
            return ('end', 'budget')
        visits = state.visits.get(offset, 0)
        if visits >= MAX_VISITS:
            return ('end', 'loop')
        state.visits[offset] = visits + 1
        state.steps += 1
        ins = self.instruction(offset)
        if ins is None or not self.is_shared(offset):
            return ('end', 'trap' if ins is None else 'tail')
        mnemonic = ins.base_mnemonic
        fallthrough = offset + ins.size
        if mnemonic == 'ret' or ins.is_return:
            return ('end', 'ret')
        if mnemonic in UNCONDITIONAL_TERMINALS:
            return ('end', 'trap')
        if ins.is_conditional_jump:
            return self.branch(ins, state, pending, fallthrough)
        if mnemonic == 'jmp':
            return self.jump(ins, state)
        if ins.is_call:
            self.call(ins, state, fallthrough)
            return ('next', fallthrough)
        self.execute(ins, state)
        return ('next', fallthrough)

    def target_value(self, operand, state):
        """
        Give the value of an indirect call or jump target, which is the address of a memory operand.

        Args:
            operand (Register|Memory): The target operand.
            state (State): The path's state.

        Returns:
            tuple: The address for a memory operand, the register's value otherwise.
        """
        if isinstance(operand, Memory):
            return self.address(operand, state)
        return self.read_register(operand, state)

    def jump(self, ins, state):
        """
        Follow an unconditional jump.

        Args:
            ins (Instruction): The jump.
            state (State): The path's state.

        Returns:
            tuple: ('next', target) inside shared code, ('end', kind) otherwise.
        """
        if ins.target is not None:
            if self.is_shared(ins.target):
                state.record(('jump', ins.target))
                return ('next', ins.target)
            state.record(('tail', ins.target))
            return ('end', 'tail')
        state.record(('dispatch', self.target_value(ins.operands[0], state)))
        return ('end', 'dispatch')

    def branch(self, ins, state, pending, fallthrough):
        """
        Follow a conditional jump, forking when its outcome is unknown.

        Args:
            ins (Instruction): The conditional jump.
            state (State): The path's state, which keeps the fall-through side.
            pending (list): Paths still to walk, extended with the taken side when it is open.
            fallthrough (int): Offset after the jump.

        Returns:
            tuple: ('next', offset) on the side this path keeps.
        """
        target = ins.target
        condition = ins.base_mnemonic[1:]
        verdict = evaluate(condition, state.flags)
        if verdict is True:
            return ('next', target) if target is not None else ('end', 'trap')
        if verdict is False:
            return ('next', fallthrough)
        kind = state.flags[0] if state.flags else 'unknown'
        if target is not None:
            taken = state.fork()
            taken.guard(condition, kind, *flags_operands(state.flags), taken=True)
            pending.append((target, taken))
        state.guard(condition, kind, *flags_operands(state.flags), taken=False)
        return ('next', fallthrough)

    def call(self, ins, state, fallthrough):
        """
        Record a call and clobber the caller-saved registers, the callee's result living in rax.

        Args:
            ins (Instruction): The call.
            state (State): The path's state, updated in place.
            fallthrough (int): Offset after the call.
        """
        if ins.target is not None:
            kind = 'call' if self.is_shared(ins.target) else 'call_fn'
            state.record((kind, ins.target))
            for name in CALLER_SAVED:
                state.regs[name] = ('clobbered', ins.target, name)
            return
        value = self.target_value(ins.operands[0], state)
        if value[0] == 'addr' and value[1] == ('runtime',) and value[2] is None:
            state.record(('rt', value[4] // 8, self.argument_snapshot(state)))
        else:
            state.record(('dispatch', value))
        for name in CALLER_SAVED:
            state.regs[name] = ('clobbered', fallthrough, name)

    def argument_snapshot(self, state):
        """
        Read the argument and convention registers of a runtime call.

        Args:
            state (State): The path's state.

        Returns:
            tuple: The values of ARGUMENT_REGISTERS, in that order.
        """
        return tuple(state.regs.get(name) for name in ARGUMENT_REGISTERS)

    def execute(self, ins, state):
        """
        Apply a non-branch instruction to the path's state.

        Args:
            ins (Instruction): The instruction.
            state (State): The path's state, updated in place.
        """
        mnemonic = ins.base_mnemonic
        operands = ins.operands
        if mnemonic == 'nop' or mnemonic.startswith('nop') or mnemonic == 'endbr64':
            return
        if mnemonic.startswith('cmov'):
            handle_conditional_move(self, ins, state, operands)
            return
        handler = DATA_HANDLERS.get(mnemonic) or ARITHMETIC_HANDLERS.get(mnemonic)
        if handler is not None and handler(self, ins, state, operands):
            return
        self.clobber(ins, state)

    def clobber(self, ins, state):
        """
        Give up on an instruction the walk does not model.

        Args:
            ins (Instruction): The instruction.
            state (State): The path's state, updated in place.
        """
        state.flags = None
        if ins.operands and isinstance(ins.operands[0], Register):
            self.write(ins.operands[0], ('unknown', ins.mnemonic, ins.address), state)
        elif ins.operands and isinstance(ins.operands[0], Memory):
            address = self.address(ins.operands[0], state)
            state.stores[(address, ins.operands[0].size)] = ('unknown', ins.mnemonic, ins.address)

    def operand_value(self, operand, state, width):
        """
        Read the value of an operand.

        Args:
            operand (Register|Immediate|Memory): The operand.
            state (State): The path's state.
            width (int): Operation size in bytes, used for immediates.

        Returns:
            tuple: The value.
        """
        if isinstance(operand, Register):
            return self.read_register(operand, state)
        if isinstance(operand, Immediate):
            return immediate_value(operand.value & mask_of(width) if width < 8 else operand.value)
        return self.load(operand, state)

    def read_register(self, register, state):
        """
        Read a register, narrowing the value to the register's width.

        Args:
            register (Register): The register operand.
            state (State): The path's state.

        Returns:
            tuple: The register's value.
        """
        canonical = CANONICAL.get(register.name, register.name)
        value = state.regs.get(canonical, ('unknown', register.name, 0))
        if register.name in LEGACY_HIGH_BYTES:
            if is_imm(value):
                return immediate_value((value[1] >> 8) & mask_of(1))
            return ('high', value)
        if register.size >= 8:
            return value
        if is_imm(value):
            return immediate_value(value[1] & mask_of(register.size))
        return ('low', register.size, value)

    def write(self, register, value, state):
        """
        Write a register, with the x86 rules for partial and 32-bit writes.

        Args:
            register (Register): The destination register.
            value (tuple): The value written.
            state (State): The path's state, updated in place.
        """
        canonical = CANONICAL.get(register.name, register.name)
        if register.name in LEGACY_HIGH_BYTES or register.size in (1, 2):
            old = state.regs.get(canonical, ('unknown', register.name, 0))
            if is_imm(old) and is_imm(value):
                size = register.size
                state.regs[canonical] = immediate_value((old[1] & ~(mask_of(size) << shift_of(register.name))) | (value[1] & mask_of(size)) << shift_of(register.name))
            else:
                state.regs[canonical] = ('partial', old, value, register.size)
            return
        if register.size == 4:
            if is_imm(value):
                state.regs[canonical] = immediate_value(value[1] & MASK32)
            else:
                state.regs[canonical] = ('zx', 4, value)
            return
        state.regs[canonical] = value

    def address(self, operand, state):
        """
        Compute the address value of a memory operand.

        Args:
            operand (Memory): The memory operand.
            state (State): The path's state.

        Returns:
            tuple: The address value.
        """
        if operand.base == 'rip':
            return immediate_value(operand.absolute if operand.absolute is not None else operand.displacement)
        base = None if operand.base is None else state.regs.get(CANONICAL.get(operand.base, operand.base), ('unknown', operand.base, 0))
        index = None
        if operand.index is not None and operand.index != 'riz':
            index = state.regs.get(CANONICAL.get(operand.index, operand.index), ('unknown', operand.index, 0))
        return make_address(base, index, operand.scale, operand.displacement)

    def load(self, operand, state):
        """
        Read a memory operand, from the path's own stores when they hold it.

        Args:
            operand (Memory): The memory operand.
            state (State): The path's state.

        Returns:
            tuple: The stored value, or ('mem', address, size) for a value the path did not store.
        """
        address = self.address(operand, state)
        size = operand.size or 8
        if address[0] in ('inst', 'instx'):
            state.record(('read', address, size))
        if address == ('inst', 0) and size == 8:
            return ('runtime',)
        stored = state.stores.get((address, size))
        if stored is not None:
            return stored
        return ('mem', address, size)
