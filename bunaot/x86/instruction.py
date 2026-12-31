"""
One decoded x86-64 instruction and the questions a control-flow pass asks of it.
"""

from .operands import Immediate

CONDITIONS = ('o', 'no', 'b', 'ae', 'e', 'ne', 'be', 'a', 's', 'ns', 'p', 'np', 'l', 'ge', 'le', 'g')
CONDITIONAL_JUMPS = frozenset(
    ['j' + condition for condition in CONDITIONS] + ['jrcxz', 'jecxz', 'loop', 'loope', 'loopne']
)
JUMPS = CONDITIONAL_JUMPS | frozenset(['jmp', 'ljmp'])
CALLS = frozenset(['call', 'lcall'])
RETURNS = frozenset(['ret', 'retf', 'retfq', 'retq', 'lret'])


class Instruction(object):
    """
    One instruction at a known address, with its operands in Intel order.
    """

    __slots__ = ('address', 'size', 'mnemonic', 'operands', 'raw', 'base_mnemonic')

    def __init__(self, address, size, mnemonic, operands, raw):
        """
        Hold one decoded instruction.

        Args:
            address (int): Absolute address of the first byte.
            size (int): Length of the instruction in bytes.
            mnemonic (str): Lowercase mnemonic, with any lock or rep prefix spelled before it.
            operands (tuple): Register, Immediate and Memory operands in Intel order.
            raw (bytes): The instruction's bytes.
        """
        self.address = address
        self.size = size
        self.mnemonic = mnemonic
        self.operands = operands
        self.raw = raw
        self.base_mnemonic = mnemonic.rsplit(' ', 1)[-1] if ' ' in mnemonic else mnemonic

    @property
    def is_call(self):
        """
        Whether the instruction calls a function.

        Returns:
            bool: True for `call` and its far form.
        """
        return self.base_mnemonic in CALLS

    @property
    def is_jump(self):
        """
        Whether the instruction transfers control to another address without a call.

        Returns:
            bool: True for `jmp` and every conditional jump, loop and jrcxz.
        """
        return self.base_mnemonic in JUMPS

    @property
    def is_conditional_jump(self):
        """
        Whether the instruction jumps only when a condition holds.

        Returns:
            bool: True for jcc, loop, loope, loopne, jrcxz and jecxz.
        """
        return self.base_mnemonic in CONDITIONAL_JUMPS

    @property
    def is_return(self):
        """
        Whether the instruction returns from a function.

        Returns:
            bool: True for `ret` and the far return forms.
        """
        return self.base_mnemonic in RETURNS

    @property
    def target(self):
        """
        Absolute address that a direct call or jump transfers to.

        Returns:
            int|None: The target address for rel8 and rel32 branches, None otherwise.
        """
        if not (self.is_call or self.is_jump) or not self.operands:
            return None
        first = self.operands[0]
        if not isinstance(first, Immediate):
            return None
        return first.value

    def text(self):
        """
        Spell the instruction the way capstone spells it in Intel syntax.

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
