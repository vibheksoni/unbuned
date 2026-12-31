"""
Pure Python decoder for x86-64 machine code, in the form capstone prints it.

`decode` reads one instruction at an offset of a code buffer, and
`decode_range` sweeps a span linearly, emitting `(bad)` for bytes it cannot
decode. Every instruction carries its address, size, lowercase mnemonic,
operands in Intel order and raw bytes, and `text()` spells it the way capstone
does in Intel syntax.
"""

from .decoder import decode, decode_range
from .errors import DecodeError
from .instruction import Instruction
from .operands import Immediate, Memory
from .registers import Register

__all__ = [
    'DecodeError',
    'Immediate',
    'Instruction',
    'Memory',
    'Register',
    'decode',
    'decode_range',
]
