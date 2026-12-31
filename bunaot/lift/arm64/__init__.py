"""
Lifting compiled AArch64 units back to readable JavaScript.

AArch64 builds run the same engine as x86-64 builds with other registers, a
shared code region placed among the units instead of in front of them, and,
on Linux, 64 KiB pages. This package holds the AArch64 forms of the
architecture-specific parts: control flow, machine state, conditions, guards,
the stub map and stub classifier, the semantics and the unit lifter. The IR,
the structurer and the cleanup are shared with x86-64.
"""

from .context import configure
from .lifter import Arm64FunctionLifter
from .prepass import shared_targets

__all__ = [
    'Arm64FunctionLifter',
    'configure',
    'shared_targets',
]
