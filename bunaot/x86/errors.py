"""
Errors raised while decoding x86-64 machine code.
"""


class DecodeError(ValueError):
    """
    Raised when bytes do not form an instruction that the decoder accepts.
    """
