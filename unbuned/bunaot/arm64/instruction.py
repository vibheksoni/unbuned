"""
One decoded AArch64 instruction and the questions a control-flow pass asks of it.
"""

from .operands import Immediate

CALLS = frozenset(['bl', 'blr'])
RETURNS = frozenset(['ret'])
UNCONDITIONAL_JUMPS = frozenset(['b', 'br'])
COMPARE_JUMPS = frozenset(['cbz', 'cbnz', 'tbz', 'tbnz'])
PC_RELATIVE = frozenset(['b', 'bl', 'adr', 'adrp', 'cbz', 'cbnz', 'tbz', 'tbnz', 'ldr', 'ldrsw', 'prfm'])


class Instruction(object):
    """
    One instruction at a known address, with its operands in ARM order.
    """

    __slots__ = ('address', 'size', 'mnemonic', 'operands', 'raw')

    def __init__(self, address, size, mnemonic, operands, raw):
        """
        Hold one decoded instruction.

        Args:
            address (int): Absolute address of the first byte.
            size (int): Length of the instruction in bytes, always 4 on AArch64.
            mnemonic (str): Lowercase mnemonic as capstone spells it, aliases included.
            operands (tuple): Register, Immediate, Memory and other operands in ARM order.
            raw (bytes): The instruction's bytes.
        """
        self.address = address
        self.size = size
        self.mnemonic = mnemonic
        self.operands = operands
        self.raw = raw

    @property
    def base_mnemonic(self):
        """
        Name the instruction without its condition suffix.

        Returns:
            str: The mnemonic up to the dot, so `b` for `b.eq`, else the mnemonic itself.
        """
        return self.mnemonic.split('.', 1)[0]

    @property
    def is_call(self):
        """
        Whether the instruction calls a function.

        Returns:
            bool: True for `bl` and `blr`.
        """
        return self.mnemonic in CALLS

    @property
    def is_conditional_jump(self):
        """
        Whether the instruction jumps only when a condition holds.

        Returns:
            bool: True for `b.cond`, `cbz`, `cbnz`, `tbz` and `tbnz`.
        """
        return self.mnemonic.startswith('b.') or self.mnemonic in COMPARE_JUMPS

    @property
    def is_jump(self):
        """
        Whether the instruction transfers control to another address without a call.

        Returns:
            bool: True for `b`, `br` and every conditional jump.
        """
        return self.mnemonic in UNCONDITIONAL_JUMPS or self.is_conditional_jump

    @property
    def is_return(self):
        """
        Whether the instruction returns from a function.

        Returns:
            bool: True for `ret`.
        """
        return self.mnemonic in RETURNS

    @property
    def target(self):
        """
        Absolute address that a direct branch, adr, adrp or literal load refers to.

        Returns:
            int|None: The address held by the last operand when it is a PC-relative immediate, else None.
        """
        if self.mnemonic not in PC_RELATIVE and not self.mnemonic.startswith('b.'):
            return None
        if not self.operands:
            return None
        last = self.operands[-1]
        if not isinstance(last, Immediate):
            return None
        return last.value

    def text(self):
        """
        Spell the instruction the way capstone spells it in ARM syntax.

        Returns:
            str: Mnemonic, then the operand texts separated by `, `.
        """
        if not self.operands:
            return self.mnemonic
        return '{} {}'.format(self.mnemonic, ', '.join(operand.text() for operand in self.operands))

    def __repr__(self):
        """
        Show the instruction with its address and text.

        Returns:
            str: Address, size and text.
        """
        return 'Instruction(0x{:x}, {}, {!r})'.format(self.address, self.size, self.text())
