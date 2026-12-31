"""
Interpretation of AArch64 floating point instructions over a `MachineState`.

Moves and conversions between the general and the vector registers pass the
value through, since JavaScript sees one number either way; arithmetic, negation
and conditional selects build expressions, and `fcmp` records the flags that
the branches and selects after it read.
"""

from ...arm64 import FloatImmediate, Register
from ..ir import Binary, Conditional, Literal, Raw, Unary
from ..values import as_number
from .conditions import condition_of

FLOAT_ARITHMETIC = {'fadd': '+', 'fsub': '-', 'fmul': '*', 'fdiv': '/'}
FLOAT_PASSING = frozenset((
    'fmov', 'scvtf', 'ucvtf', 'fcvtzs', 'fcvtzu', 'fcvt', 'fcvtns', 'fcvtnu', 'fcvtas', 'fcvtau', 'fcvtms', 'fcvtmu',
    'fcvtps', 'fcvtpu', 'frintm', 'frintp', 'frintz', 'frintn', 'frinta', 'frintx', 'frinti',
))


class FloatInterpreter(object):
    """
    Steps the floating point instructions for the unit lifter.
    """

    def interpret_float(self, instruction, state):
        """
        Interpret the floating point moves, conversions, arithmetic and compares.

        Args:
            instruction (Instruction): The instruction.
            state (MachineState): State, updated in place.

        Returns:
            bool: True when the instruction was one of them.
        """
        mnemonic = instruction.mnemonic
        operands = instruction.operands
        if mnemonic in ('fcmp', 'fcmpe') and len(operands) == 2:
            left = state.get(operands[0].name) if isinstance(operands[0], Register) else Raw('?', pure=True)
            right = state.get(operands[1].name) if isinstance(operands[1], Register) else Literal(0)
            state.flags = ('fcmp', as_number(left), as_number(right))
            return True
        if not operands or not isinstance(operands[0], Register):
            return False
        destination = operands[0].name
        if mnemonic in FLOAT_PASSING and len(operands) == 2:
            source = operands[1]
            if isinstance(source, FloatImmediate):
                state.set(destination, Literal(float(source.value)))
            elif isinstance(source, Register):
                state.set(destination, state.get(source.name))
            else:
                state.forget(destination)
            return True
        if mnemonic in FLOAT_ARITHMETIC and len(operands) == 3:
            left = as_number(state.get(operands[1].name))
            right = as_number(state.get(operands[2].name))
            state.set(destination, Binary(FLOAT_ARITHMETIC[mnemonic], left, right))
            return True
        if mnemonic == 'fneg' and len(operands) == 2:
            state.set(destination, Unary('-', as_number(state.get(operands[1].name))))
            return True
        if mnemonic == 'fcsel' and len(operands) == 4:
            test = condition_of(state.flags, operands[3].name)
            if test is None:
                state.forget(destination)
            else:
                state.set(destination, Conditional(test, as_number(state.get(operands[1].name)), as_number(state.get(operands[2].name))))
            return True
        return False
