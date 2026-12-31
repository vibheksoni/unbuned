"""
Lifting compiled AOT functions back to readable JavaScript.

The machine code of an image calls shared stubs and runtime operations for
almost everything it does with JavaScript values. This package names those
calls, follows the values passed to them, and prints what each function does.
"""

from .stubs import StubInfo, StubMap

__all__ = [
    'StubInfo',
    'StubMap',
]
