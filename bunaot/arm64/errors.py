"""
Errors raised while decoding AArch64 machine code.
"""


class DecodeError(ValueError):
    """
    Raised when a word does not form an instruction that the decoder accepts.
    """
