"""
Summaries of the paths through one shared stub body, for the recognizers to read.

A summary gathers what the walk of a body found: the runtime operations its
paths call with the values of the argument registers at each call, the named
instance reads, the paths that return and the paths that jump away. Calls into
other shared code are followed one level down, so that a fast path whose slow
path calls a shared helper still names the operation that helper calls.

A prologue is a run of register moves followed by a direct jump into shared
code, the shape `mov rax, rbx; jmp body` that stubs use to enter a common body
with its operand in the register the body expects.
"""

import collections

from ..x86 import Register
from ..x86.registers import GPR64_NAMES
from .leaf_stubs_walk import CANONICAL

OperationCall = collections.namedtuple('OperationCall', ['name', 'arguments', 'depth'])
MOVE_MNEMONICS = ('mov', 'movabs')
MAX_PROLOGUE_INSTRUCTIONS = 8
CALLEE_DEPTH = 1
SHARED_END_OF_PATH = ('ret', 'trap', 'tail', 'dispatch', 'budget', 'loop')


class Prologue(collections.namedtuple('Prologue', ['moves', 'target'])):
    """
    The register moves at an entry and the shared body they lead to.
    """

    __slots__ = ()

    @property
    def is_move_then(self):
        """
        Whether the entry only moves registers and then jumps into shared code.

        Returns:
            bool: True for at least one move followed by a jump to a target.
        """
        return bool(self.moves) and self.target is not None


class BodySummary(object):
    """
    What the paths through one shared body do, collected for classification.
    """

    def __init__(self, walker, layout, entry, depth=0, cache=None):
        """
        Walk a body and collect its operations, reads and exits.

        Args:
            walker (Walker): The walker over the image's code.
            layout (InstanceLayout): Names for instance offsets and runtime entries.
            entry (int): Code offset of the body.
            depth (int): How many calls deep this summary is; callees are summarized one level down.
            cache (dict|None): Summaries already made, by entry, shared with the callees.
        """
        self.walker = walker
        self.layout = layout
        self.entry = entry
        self.depth = depth
        self.paths = walker.paths(entry)
        self.cache = {} if cache is None else cache
        self.returns = tuple(path for path in self.paths if path.end == 'ret')
        self.operations = self.collect_operations(walker, layout, depth)
        self.reads = self.collect_reads(layout)
        self.callees = self.collect_callees()
        self.ends = collections.Counter(path.end for path in self.paths)

    def collect_operations(self, walker, layout, depth):
        """
        Gather the runtime operations the paths call, in order of first call.

        Args:
            walker (Walker): The walker over the image's code.
            layout (InstanceLayout): Names for runtime entries.
            depth (int): How many calls deep this summary is.

        Returns:
            tuple: OperationCall values, each operation once for its first call on a path.
        """
        found = []
        seen = set()
        for path in self.paths:
            for event in path.events:
                if event[0] == 'rt':
                    name = layout.runtime_name(event[1])
                    if name not in seen:
                        seen.add(name)
                        found.append(OperationCall(name, event[2], depth))
        if depth < CALLEE_DEPTH:
            for target in self.collect_callees():
                callee = self.summary_of(walker, layout, target, depth + 1)
                for call in callee.operations:
                    if call.name not in seen:
                        seen.add(call.name)
                        found.append(call)
        return tuple(found)

    def summary_of(self, walker, layout, target, depth):
        """
        Summarize a callee, reusing a summary already made for the same entry.

        Args:
            walker (Walker): The walker over the image's code.
            layout (InstanceLayout): Names for instance offsets and runtime entries.
            target (int): Code offset of the callee.
            depth (int): How many calls deep the callee is.

        Returns:
            BodySummary: The callee's summary.
        """
        key = (target, depth)
        if key not in self.cache:
            self.cache[key] = BodySummary(walker, layout, target, depth, self.cache)
        return self.cache[key]

    def collect_reads(self, layout):
        """
        Gather the named instance reads of the paths, each read once.

        Args:
            layout (InstanceLayout): Names for instance offsets.

        Returns:
            tuple: (name, address, size) per distinct read, in order of first read.
        """
        found = []
        seen = set()
        for path in self.paths:
            for event in path.events:
                if event[0] != 'read':
                    continue
                address = event[1]
                name = layout.member_of(address[1])
                if address[0] == 'instx':
                    name = name + '[]'
                key = (name, address[0])
                if key not in seen:
                    seen.add(key)
                    found.append((name, address, event[2]))
        return tuple(found)

    def collect_callees(self):
        """
        List the shared bodies that the paths call directly.

        Returns:
            tuple: Code offsets of the direct call targets in shared code, in order of first call.
        """
        found = []
        for path in self.paths:
            for event in path.events:
                if event[0] == 'call' and event[1] not in found:
                    found.append(event[1])
        return tuple(found)

    def operation_names(self):
        """
        Give the names of the runtime operations of the body.

        Returns:
            tuple: Operation names, in order.
        """
        return tuple(call.name for call in self.operations)

    def has_operation(self, prefix):
        """
        Whether the body calls a runtime operation whose name starts with a prefix.

        Args:
            prefix (str): The name prefix, such as `Poll`.

        Returns:
            bool: True when an operation name starts with the prefix.
        """
        return any(name.startswith(prefix) for name in self.operation_names())

    def first_operation(self):
        """
        Give the first runtime operation the body calls.

        Returns:
            str|None: The name, or None when the body calls no runtime operation.
        """
        names = self.operation_names()
        return names[0] if names else None


def read_prologue(walker, entry):
    """
    Read the register moves at an entry and the jump that follows them.

    Args:
        walker (Walker): The walker over the image's code.
        entry (int): Code offset of the entry.

    Returns:
        Prologue: The (destination, source) pairs of the register moves and the jump target, None when no jump follows.
    """
    moves = []
    offset = entry
    for _ in range(MAX_PROLOGUE_INSTRUCTIONS):
        ins = walker.instruction(offset)
        if ins is None:
            break
        if ins.base_mnemonic in MOVE_MNEMONICS and len(ins.operands) == 2:
            destination, source = ins.operands
            if isinstance(destination, Register) and isinstance(source, Register) and destination.size == 8 and source.size == 8:
                moves.append((CANONICAL.get(destination.name, destination.name), CANONICAL.get(source.name, source.name)))
                offset += ins.size
                continue
            break
        if ins.base_mnemonic == 'jmp' and ins.target is not None and walker.is_shared(ins.target):
            return Prologue(tuple(moves), ins.target)
        break
    return Prologue(tuple(moves), None)


def values_of(path):
    """
    Give the registers a path ends with.

    Args:
        path (Path): A finished path.

    Returns:
        dict: Register name to value, for every 64-bit general-purpose register.
    """
    return {name: path.regs.get(name) for name in GPR64_NAMES}


def unwrap(value):
    """
    Strip extensions and low-byte views from a value, leaving the value they narrow.

    Args:
        value (tuple): A value of the walk.

    Returns:
        tuple: The innermost value, which is the value the walk started from.
    """
    while isinstance(value, tuple) and value and value[0] in ('zx', 'sx', 'low', 'high') and len(value) == 3:
        value = value[2]
    while isinstance(value, tuple) and value and value[0] in ('zx', 'sx', 'low', 'high') and len(value) == 3:
        value = value[2]
    return value
