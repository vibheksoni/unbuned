"""
Operand construction for the decoder: the ModRM, vector, string and immediate operands.

The decoder reads the prefixes, the opcode, the ModRM and SIB bytes and the
immediates. This mixin turns the state it leaves behind into Register,
Immediate and Memory operands, and names the instruction the way capstone does.
"""

from .errors import DecodeError
from .operands import MASK64, Immediate, Memory
from .opcodes_sse import PREDICATES
from .registers import DX, MMX, SEGMENTS, ST, XMM, YMM, gpr
from .tables import FLAG_ADDRESS, FLAG_NOP90, FLAG_STACK

OPSIZE_INDEX = {2: 0, 4: 1, 8: 2}
SIZE_BYTES = {'': 0, 'b': 1, 'w': 2, 'd': 4, 'q': 8, 't': 10, 'x': 16}
IMMEDIATE_OPERAND_KINDS = frozenset(['I', 'J', 'O', 'L'])
STRING_BASES = {False: ('rsi', 'esi'), True: ('rdi', 'edi')}


class OperandBuilder(object):
    """
    Builds the operands of one instruction from the state that its decode left behind.
    """

    def _identity(self, op):
        """
        Choose the mnemonic and the operand specs that the instruction takes.

        Args:
            op (Op): The instruction form.

        Returns:
            tuple: The mnemonic without prefix words, and the operand specs.
        """
        name = op.name
        if name.__class__ is tuple:
            if op.flags & FLAG_STACK:
                name = name[OPSIZE_INDEX[self.stack]]
            elif op.flags & FLAG_ADDRESS:
                name = name[1 if self.addr32 else 0]
            elif len(name) == 2:
                name = name[1 if self.rex_w else 0]
            else:
                name = name[OPSIZE_INDEX[self.opsize]]
        specs = op.specs
        if op.flags & FLAG_NOP90 and not self.rex_b:
            name = 'nop'
            specs = ()
        return name, specs

    def _operands(self, specs):
        """
        Build the operand objects of the instruction in Intel order.

        Args:
            specs (tuple): `(kind, size)` tuples, one per operand.

        Returns:
            list: The operands.
        """
        operands = []
        values = iter(self.values)
        for kind, size in specs:
            if kind == 'K':
                if size == '1' or self.mod == 3:
                    operands.append(Immediate(1, 1))
            elif kind in IMMEDIATE_OPERAND_KINDS:
                operands.append(self._immediate_operand(kind, size, next(values)))
            else:
                operands.append(self._operand(kind, size))
        return operands

    def _operand(self, kind, size):
        """
        Build one ModRM, register or string operand from its spec.

        Args:
            kind (str): Spec kind, such as E for a ModRM register or memory operand.
            size (str): Spec size code.

        Returns:
            object: A Register or a Memory operand.

        Raises:
            DecodeError: When the ModRM form does not allow the operand.
        """
        if kind == 'E':
            if self.mod == 3:
                return gpr(self.rm | self.rex_b, self.opsize if size == 'e' else self._size(size), self.rex != 0)
            return self._memory(2 if size == 'e' else self._size(size))
        if kind == 'G':
            return gpr(self.reg, self._size(size), self.rex != 0)
        if kind == 'W' or kind == 'U':
            if self.mod == 3:
                return self._vector(self.rm | self.rex_b, size)
            return self._memory(self._size(size))
        if kind == 'V':
            return self._vector(self.reg, size)
        if kind == 'H':
            return self._vector(self.vvvv, size)
        if kind == 'M':
            if self.mod == 3:
                raise DecodeError('memory-only operand names a register at offset {}'.format(self.start))
            return self._memory(self._size(size))
        if kind == 'Z':
            return gpr((self.opcode & 7) | self.rex_b, self._size(size), self.rex != 0)
        if kind == 'A':
            return gpr(0, self._size(size), self.rex != 0)
        if kind == 'C':
            return gpr(1, 1, self.rex != 0)
        if kind == 'D':
            return DX
        if kind == 'P':
            return MMX[self.reg & 7]
        if kind == 'Q' or kind == 'N':
            if self.mod == 3:
                return MMX[self.rm]
            return self._memory(self._size(size))
        if kind == 'S':
            return SEGMENTS[self.reg & 7]
        if kind == 'F':
            return SEGMENTS[4] if size == 'fs' else SEGMENTS[5]
        if kind == 'R':
            return ST[self.rm]
        if kind == 'T':
            return ST[0]
        if kind == 'X':
            return self._string(False, size)
        if kind == 'Y':
            return self._string(True, size)
        raise DecodeError('unknown operand kind {} at offset {}'.format(kind, self.start))

    def _size(self, code):
        """
        Turn a spec size code into a byte count for the instruction at hand.

        Args:
            code (str): Spec size code: a fixed letter, v for the operand size, s for the
                stack size, y for 4 or 8 by REX.W, l for 16 or 32 by VEX.L.

        Returns:
            int: The size in bytes, 0 for an operand without a size.
        """
        if code == 'v':
            return self.opsize
        if code == 's':
            return self.stack
        if code == 'y':
            return 8 if self.rex_w else 4
        if code == 'l':
            return 32 if self.vex_l else 16
        if code == 'c':
            return 16 if self.rex_w else 8
        if code == 'h':
            return 4 if self.opsize == 8 else self.opsize
        return SIZE_BYTES[code]

    def _vector(self, index, size):
        """
        Name a vector register, a ymm register when the size is l and VEX.L is set.

        Args:
            index (int): Register number from 0 to 15.
            size (str): Spec size code of the operand.

        Returns:
            Register: The xmm or ymm register.
        """
        if size == 'l' and self.vex_l:
            return YMM[index]
        return XMM[index]

    def _memory(self, size):
        """
        Build the memory operand of the ModRM byte.

        Args:
            size (int): Size of the operand in bytes.

        Returns:
            Memory: The memory operand, with its absolute target when RIP-relative.
        """
        base, index, scale, displacement, rip = self.mem
        absolute = None
        if rip:
            absolute = (self.address + (self.pos - self.start) + displacement) & MASK64
        return Memory(base, index, scale, displacement, size, self.segment, absolute)

    def _string(self, destination, size):
        """
        Build the implicit string operand, `[rsi]` for a source and `[rdi]` for a destination.

        Args:
            destination (bool): True for the `[rdi]` operand, False for `[rsi]`.
            size (str): Spec size code of the operand.

        Returns:
            Memory: The string operand, carrying a segment prefix only on the source.
        """
        names = STRING_BASES[destination]
        base = names[1] if self.addr32 else names[0]
        segment = None if destination else self.segment
        return Memory(base, None, 1, 0, self._size(size), segment)

    def _immediate_operand(self, kind, size, value):
        """
        Build an immediate, a branch target, a moffs address or a vector register from an imm8.

        Args:
            kind (str): Spec kind I, J, O or L.
            size (str): Spec size code.
            value (int): The value read from the stream.

        Returns:
            object: An Immediate, a Memory for moffs, or a vector Register.
        """
        if kind == 'J':
            target = (self.address + (self.pos - self.start) + value) & MASK64
            return Immediate(target, 8)
        if kind == 'O':
            return Memory(None, None, 1, value, self._size(size), self.segment, None)
        if kind == 'L':
            return (YMM if self.vex_l else XMM)[value >> 4]
        return Immediate(value, self._immediate_size(size), size in ('mz', 'sbm'))

    def _immediate_size(self, size):
        """
        Give the size that an immediate is displayed at.

        Args:
            size (str): Spec size code of the immediate.

        Returns:
            int: The operand size for sized immediates, 1 or 2 for a byte or word.
        """
        if size in ('b', 'sb'):
            return 1
        if size == 'w':
            return 2
        if size in ('z', 'mz', 'v', 'sbm'):
            return self.opsize
        return 4

    def _predicate(self, name, operands):
        """
        Fold the imm8 of a comparison into its mnemonic, as capstone prints cmpltsd and friends.

        Args:
            name (str): Mnemonic, such as cmpsd.
            operands (list): Operands with the imm8 last.

        Returns:
            tuple: The mnemonic, and the operands without the imm8 when it names a predicate.
        """
        predicate = operands[-1].value
        if predicate < len(PREDICATES):
            return 'cmp' + PREDICATES[predicate] + name[3:], operands[:-1]
        return name, operands
