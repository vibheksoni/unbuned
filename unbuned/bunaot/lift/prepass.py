"""
Analyze the shared stubs a program calls once, before lifting its units.

Every worker that lifts units needs to know what the shared stubs it calls
do, and finding that out means walking each stub's body. Done lazily, each
worker would walk the same popular stubs again. This pass first gathers the
shared targets that units call or jump to, then analyzes each target once;
the results seed the caches of the workers that lift.
"""

import re

MAX_UNIT_BYTES = 1 << 20
BRANCH_OPCODES = re.compile(b'[\xe8\xe9]|\x0f[\x80-\x8f]')
REL32_SIZE = 4


def shared_targets(context, first, end):
    """
    Shared code offsets that the units in a range call or jump to.

    A unit reaches shared code with a rel32 `call`, `jmp` or `jcc`, so
    instead of decoding every instruction the bytes are searched for those
    opcodes and each rel32 after one is followed. Every real target is found;
    the rare match inside another instruction that also lands in shared code
    only adds an entry that is analyzed and never used.

    Args:
        context (ProgramContext): The program's tables.
        first (int): First unit index.
        end (int): End unit index.

    Returns:
        set: Code offsets of shared entries.
    """
    code = context.code
    is_shared = context.stubs.is_shared
    limit = len(code) - REL32_SIZE
    found = set()
    for unit in context.functions.units[first:end]:
        stop = min(unit.end, unit.start + MAX_UNIT_BYTES)
        for match in BRANCH_OPCODES.finditer(code, unit.start, stop):
            at = match.end()
            if at > limit:
                continue
            target = at + REL32_SIZE + int.from_bytes(code[at:at + REL32_SIZE], 'little', signed=True)
            if is_shared(target):
                found.add(target)
    return found


def analyze(context, offsets):
    """
    Describe and classify shared entries.

    Args:
        context (ProgramContext): The program's tables.
        offsets (list): Code offsets of shared entries.

    Returns:
        tuple: (stub descriptions of every unlisted entry, leaf classifications), both keyed by offset.

    Every unlisted entry is described here, once, so that workers lifting
    units never describe the same entry again on their own.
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
