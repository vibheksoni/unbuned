"""
Analyze the shared stubs a program calls once, before lifting its units.

Every worker that lifts units needs to know what the shared stubs it calls
do, and finding that out means walking each stub's body. Done lazily, each
worker would walk the same popular stubs again. This pass first gathers the
shared targets that units call or jump to, then analyzes each target once;
the results seed the caches of the workers that lift.
"""

from ..x86 import DecodeError, decode
from .leaf_meaning import HELPER_KINDS

MAX_UNIT_BYTES = 1 << 20


def shared_targets(context, first, end):
    """
    Shared code offsets that the units in a range call or jump to.

    Args:
        context (ProgramContext): The program's tables.
        first (int): First unit index.
        end (int): End unit index.

    Returns:
        set: Code offsets of shared entries.
    """
    code = context.code
    stubs = context.stubs
    found = set()
    for unit in context.functions.units[first:end]:
        position = unit.start
        stop = min(unit.end, unit.start + MAX_UNIT_BYTES)
        while position < stop:
            try:
                instruction = decode(code, position, position)
            except DecodeError:
                position += 1
                continue
            position += instruction.size
            if (instruction.is_call or instruction.is_jump) and instruction.target is not None and stubs.is_shared(instruction.target):
                found.add(instruction.target)
    return found


def analyze(context, offsets):
    """
    Describe and classify shared entries.

    Args:
        context (ProgramContext): The program's tables.
        offsets (list): Code offsets of shared entries.

    Returns:
        tuple: (stub descriptions of unlisted entries whose operation the stub map must name, leaf classifications), both keyed by offset.
    """
    described = {}
    classified = {}
    for offset in offsets:
        if offset in context.stubs.listed:
            continue
        try:
            classified[offset] = context.leaves.classify(offset)
        except Exception:
            classified[offset] = None
        body = classified[offset]
        while body is not None and body.kind == 'move_then':
            body = body.details.get('body')
        if body is None or body.kind in HELPER_KINDS:
            described[offset] = context.stubs.describe(offset)
    return described, classified


def seed(context, described, classified):
    """
    Load analyses into a context's caches.

    Args:
        context (ProgramContext): The program's tables.
        described (dict): Offset to StubInfo of unlisted entries.
        classified (dict): Offset to LeafSemantics or None.
    """
    context.stubs.cache.update(described)
    context.leaves.cache.update(classified)
