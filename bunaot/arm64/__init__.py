"""
Pure Python decoder for AArch64 machine code, in the form capstone prints it.

`decode` reads one 32-bit word at an offset of a code buffer, and `decode_range`
sweeps a span linearly, emitting `(bad)` for words it cannot decode. Every
instruction carries its address, size, lowercase mnemonic, operands in ARM order
and raw bytes, and `text()` spells it the way capstone does in ARM syntax.
"""

from .decoder import decode, decode_range
from .errors import DecodeError
from .instruction import Instruction
from .operands import FloatImmediate, Immediate, Memory, Name, RegisterList, Shift
from .registers import Register

__all__ = [
    'DecodeError',
    'FloatImmediate',
    'Immediate',
    'Instruction',
    'Memory',
    'Name',
    'Register',
    'RegisterList',
    'Shift',
    'decode',
    'decode_range',
]
