"""
What each register and stack slot holds while a block is lifted.

General purpose registers are tracked under their 64-bit names. A value is a
plain int for a known bit pattern, or an expression node otherwise. Stack
slots are keyed by their offset from the stack pointer at unit entry, which is
followed through pushes, pops and adjustments of rsp, and through rbp once it
is set up as a frame pointer.
"""

from ..x86.registers import GPR16_NAMES, GPR32_NAMES, GPR64_NAMES, GPR8_LEGACY_NAMES, GPR8_NAMES
from .ir import Raw

MASK64 = (1 << 64) - 1
CALLER_SAVED = ('rax', 'rcx', 'rdx', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11')
PINNED = ('r13', 'r14')


def build_canonical():
    """
    Map every general purpose register name to its 64-bit register and size.

    Returns:
        dict: Name to (64-bit name, size in bytes).
    """
    canonical = {}
    for names, size in ((GPR64_NAMES, 8), (GPR32_NAMES, 4), (GPR16_NAMES, 2), (GPR8_NAMES, 1)):
        for index, name in enumerate(names):
            canonical[name] = (GPR64_NAMES[index], size)
    for index, name in enumerate(GPR8_LEGACY_NAMES):
        canonical.setdefault(name, (GPR64_NAMES[index % 4], 1))
    return canonical


CANONICAL = build_canonical()


def canonical(name):
    """
    The 64-bit register a register name belongs to.

    Args:
        name (str): Any general purpose register name.

    Returns:
        str: The 64-bit name, or the name itself for other registers.
    """
    entry = CANONICAL.get(name)
    return entry[0] if entry else name


def size_of(name):
    """
    Size in bytes a register name stands for.

    Args:
        name (str): Register name.

    Returns:
        int: Size; 16 for vector registers.
    """
    entry = CANONICAL.get(name)
    return entry[1] if entry else 16


class MachineState(object):
    """
    Registers and stack slots of one point in a block.
    """

    def __init__(self, registers=None, slots=None, stack=0, frame=None):
        """
        Start a state.

        Args:
            registers (dict): Register name to value.
            slots (dict): Stack offset to value.
            stack (int): Offset of rsp from its value at entry.
            frame (int): Offset rbp points at, when it is a frame pointer.
        """
        self.registers = dict(registers or {})
        self.slots = dict(slots or {})
        self.stack = stack
        self.frame = frame
        self.flags = None

    def copy(self):
        """
        Copy the state.

        Returns:
            MachineState: An independent copy.
        """
        state = MachineState(self.registers, self.slots, self.stack, self.frame)
        state.flags = self.flags
        return state

    def get(self, name):
        """
        Read a register.

        Args:
            name (str): Any register name.

        Returns:
            object: An int for a known bit pattern, a node, or a Raw naming the register when unknown.
        """
        full = canonical(name)
        value = self.registers.get(full)
        if value is None:
            return Raw(full, pure=True)
        size = size_of(name)
        if isinstance(value, int) and size < 8:
            return value & ((1 << (8 * size)) - 1)
        return value

    def known(self, name):
        """
        Whether a register holds a tracked value.

        Args:
            name (str): Register name.

        Returns:
            bool: True when tracked.
        """
        return canonical(name) in self.registers

    def set(self, name, value):
        """
        Write a register the way the hardware does.

        Writes of 32 bits zero the upper half; writes of 8 or 16 bits keep the
        rest, so their result is only known when both parts are ints.

        Args:
            name (str): Register name.
            value (object): An int or a node.
        """
        full = canonical(name)
        size = size_of(name)
        if size == 8 or size == 16:
            self.registers[full] = value & MASK64 if isinstance(value, int) else value
        elif size == 4:
            self.registers[full] = value & 0xFFFFFFFF if isinstance(value, int) else value
        else:
            previous = self.registers.get(full)
            if isinstance(previous, int) and isinstance(value, int):
                mask = (1 << (8 * size)) - 1
                self.registers[full] = (previous & ~mask) | (value & mask)
            else:
                self.registers.pop(full, None)

    def forget(self, name):
        """
        Stop tracking a register.

        Args:
            name (str): Register name.
        """
        self.registers.pop(canonical(name), None)

    def clobber(self, names=CALLER_SAVED):
        """
        Forget the registers a call may change.

        Args:
            names (tuple): Registers to forget.
        """
        for name in names:
            self.registers.pop(name, None)
        self.flags = None

    def slot_of(self, memory):
        """
        Stack offset a memory operand addresses, when it is a stack slot.

        Args:
            memory (Memory): The operand.

        Returns:
            int: Offset from entry rsp, or None for other memory.
        """
        if memory.index is not None:
            return None
        if memory.base == 'rsp':
            return self.stack + memory.displacement
        if memory.base == 'rbp' and self.frame is not None:
            return self.frame + memory.displacement
        return None

    def push(self, value):
        """
        Push a value.

        Args:
            value (object): The value.
        """
        self.stack -= 8
        self.slots[self.stack] = value

    def pop(self):
        """
        Pop a value.

        Returns:
            object: The popped value, or None when unknown.
        """
        value = self.slots.pop(self.stack, None)
        self.stack += 8
        return value
