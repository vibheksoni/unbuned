"""
Gather the shared stubs AArch64 units call, before lifting them.

The multiprocess driver analyzes every shared entry once and seeds the caches
of the workers that lift. This is the AArch64 form of `prepass.shared_targets`:
it decodes the units with the AArch64 decoder and reports each target in the
first copy of shared code, which is how the stub map and the classifier key
their caches. `prepass.analyze` and `prepass.seed` serve both architectures.
"""

from ...arm64 import decode_range

MAX_UNIT_BYTES = 1 << 20


def shared_targets(context, first, end):
    """
    Shared code offsets that the units in a range call or branch to.

    Args:
        context (ProgramContext): The program's tables, set up for AArch64.
        first (int): First unit index.
        end (int): End unit index.

    Returns:
        set: Code offsets of shared entries, in the first copy.
    """
    stubs = context.stubs
    found = set()
    for unit in context.functions.units[first:end]:
        stop = min(unit.end, unit.start + MAX_UNIT_BYTES)
        for instruction in decode_range(context.code, unit.start, stop, unit.start):
            target = instruction.target
            if target is not None and (instruction.is_call or instruction.is_jump) and stubs.is_shared(target):
                found.add(stubs.canonical(target))
    return found
