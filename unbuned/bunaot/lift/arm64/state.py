"""
What each AArch64 register and stack slot holds while a block is lifted.

General purpose registers are tracked under their x names; a write of a w
register zeroes the upper half, so an int written through it is masked and a
node is kept as it is. The zero register reads as 0 and ignores writes. The
pinned registers read as their fixed meaning in every state: the instance as
an `InstanceAddress` at offset 0, the number tag and the not-cell mask as their
constants. Floating point and SIMD registers are tracked under their v names.
Stack slots are keyed by their offset from sp at unit entry, followed through
adjustments of sp and through x29 once it is set up as the frame pointer.
"""

from ..ir import Raw
from .addresses import InstanceAddress
from .conventions import (
    CALLER_SAVED,
    FRAME_REGISTER,
    INSTANCE_REGISTER,
    NOT_CELL_MASK,
    NOT_CELL_MASK_REGISTER,
    NUMBER_TAG,
    NUMBER_TAG_REGISTER,
    STACK_REGISTER,
    ZERO_REGISTER,
)

MASK64 = (1 << 64) - 1
MASK32 = (1 << 32) - 1
VECTOR_PREFIXES = ('b', 'h', 's', 'd', 'q', 'v')
VECTOR_SIZES = {'b': 1, 'h': 2, 's': 4, 'd': 8, 'q': 16, 'v': 16}
FIXED_VALUES = {
    NUMBER_TAG_REGISTER: NUMBER_TAG,
    NOT_CELL_MASK_REGISTER: NOT_CELL_MASK,
}


def split_name(name):
    """
    Split a register name into its view letter and number.

    Args:
        name (str): A register name such as `x3`, `w19`, `d0` or `v31`.

    Returns:
        tuple: (letter, number), or (None, None) for names without a number.
    """
    if len(name) >= 2 and name[0] in 'xwbhsdqv' and name[1:].isdigit():
        return name[0], int(name[1:])
    return None, None


def canonical(name):
    """
    The register a register name is tracked under.

    Args:
        name (str): Any AArch64 register name.

    Returns:
        str: `x<n>` for general purpose views, `v<n>` for vector views, `xzr` for the zero register, `sp` for the stack pointer, else the name.
    """
    if name in ('wzr', 'xzr'):
        return ZERO_REGISTER
    if name in ('sp', 'wsp'):
        return STACK_REGISTER
    letter, number = split_name(name)
    if letter in ('x', 'w'):
        return 'x{}'.format(number)
    if letter in VECTOR_PREFIXES:
        return 'v{}'.format(number)
    return name


def size_of(name):
    """
    Size in bytes a register name stands for.

    Args:
        name (str): Register name.

    Returns:
        int: 8 for x views, 4 for w views, the element size for vector views.
    """
    if name in ('wzr', 'wsp'):
        return 4
    letter, _ = split_name(name)
    if letter == 'w':
        return 4
    if letter in VECTOR_SIZES:
        return VECTOR_SIZES[letter]
    return 8


def is_general(name):
    """
    Whether a register name is a general purpose view.

    Args:
        name (str): Register name.

    Returns:
        bool: True for x and w registers and the zero register.
    """
    return canonical(name) == ZERO_REGISTER or split_name(name)[0] in ('x', 'w')


class MachineState(object):
    """
    Registers, stack slots and flags of one point in a block.
    """

    def __init__(self, registers=None, slots=None, stack=0, frame=None):
        """
        Start a state.

        Args:
            registers (dict): Register name to value.
            slots (dict): Stack offset to value.
            stack (int): Offset of sp from its value at entry.
            frame (int): Offset x29 points at, when it is a frame pointer.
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
        if full == ZERO_REGISTER:
            return 0
        if full == INSTANCE_REGISTER:
            return InstanceAddress(0)
        if full in FIXED_VALUES:
            value = FIXED_VALUES[full]
        else:
            value = self.registers.get(full)
        if value is None:
            return Raw(full, pure=True)
        if isinstance(value, int) and size_of(name) == 4:
            return value & MASK32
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

        Args:
            name (str): Register name.
            value (object): An int or a node.
        """
        full = canonical(name)
        if full in (ZERO_REGISTER, STACK_REGISTER, INSTANCE_REGISTER) or full in FIXED_VALUES:
            return
        if isinstance(value, int):
            value &= MASK32 if size_of(name) == 4 else MASK64
        self.registers[full] = value

    def forget(self, name):
        """
        Stop tracking a register.

        Args:
            name (str): Register name.
        """
        self.registers.pop(canonical(name), None)

    def clobber(self, names=CALLER_SAVED):
        """
        Forget the registers a call may change, and the flags.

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
            memory (Memory): The operand, with any pre-index already applied.

        Returns:
            int: Offset from entry sp, or None for other memory.
        """
        if memory.index is not None:
            return None
        if memory.base == STACK_REGISTER:
            return self.stack + memory.displacement
        if memory.base == FRAME_REGISTER and self.frame is not None and FRAME_REGISTER not in self.registers:
            return self.frame + memory.displacement
        return None
