"""
Basic blocks and edges of one compiled unit.

A unit is decoded linearly from its start to its end. Blocks begin at the
unit start, at every branch target inside the unit and after every branch,
return or trap. Calls do not end blocks. Jumps that leave the unit are kept as
exits, so tail calls and jumps into shared code stay visible.
"""

import collections

from ..x86 import decode_range

ENDS_BLOCK = ('ret', 'int3', 'hlt', 'ud2', '(bad)')

BasicBlock = collections.namedtuple('BasicBlock', [
    'start',
    'end',
    'instructions',
    'successors',
    'exit_target',
    'kind',
])


class ControlFlow(object):
    """
    The blocks of one unit, keyed by start offset.
    """

    def __init__(self, code, start, end):
        """
        Decode a unit and split it into blocks.

        Args:
            code (bytes): The image's code.
            start (int): Code offset of the unit.
            end (int): Code offset where the unit ends.
        """
        self.start = start
        self.end = end
        self.instructions = decode_range(code, start, end, start)
        self.blocks = collections.OrderedDict()
        self.predecessors = collections.defaultdict(list)
        self.split()

    def inside(self, offset):
        """
        Whether a code offset lies within the unit.

        Args:
            offset (int): Code offset.

        Returns:
            bool: True inside the unit.
        """
        return self.start <= offset < self.end

    def split(self):
        """
        Find block starts and build every block with its successors.
        """
        leaders = {self.start}
        for instruction in self.instructions:
            following = instruction.address + instruction.size
            if instruction.is_jump:
                if instruction.target is not None and self.inside(instruction.target):
                    leaders.add(instruction.target)
                leaders.add(following)
            elif instruction.mnemonic in ENDS_BLOCK or instruction.is_return:
                leaders.add(following)
        current = []
        for instruction in self.instructions:
            if instruction.address in leaders and current:
                self.close(current)
                current = []
            current.append(instruction)
        if current:
            self.close(current)
        reachable = self.reachable()
        for start in list(self.blocks):
            if start not in reachable:
                del self.blocks[start]
        for block in self.blocks.values():
            for successor in block.successors:
                self.predecessors[successor].append(block.start)

    def close(self, instructions):
        """
        Make a block from its instructions.

        Args:
            instructions (list): Instructions of the block, in order.
        """
        last = instructions[-1]
        following = last.address + last.size
        successors = []
        exit_target = None
        kind = 'fall'
        if last.is_return:
            kind = 'return'
        elif last.mnemonic in ENDS_BLOCK:
            kind = 'trap'
        elif last.is_conditional_jump:
            kind = 'branch'
            if last.target is not None and self.inside(last.target):
                successors.append(last.target)
            else:
                exit_target = last.target
            if self.inside(following):
                successors.append(following)
        elif last.is_jump:
            if last.target is not None and self.inside(last.target):
                kind = 'jump'
                successors.append(last.target)
            else:
                kind = 'exit'
                exit_target = last.target
        elif self.inside(following):
            successors.append(following)
        else:
            kind = 'end'
        start = instructions[0].address
        self.blocks[start] = BasicBlock(start, following, tuple(instructions), tuple(successors), exit_target, kind)

    def reachable(self):
        """
        Find the blocks reachable from the unit start.

        Returns:
            set: Start offsets of reachable blocks.
        """
        seen = set()
        pending = [self.start]
        while pending:
            start = pending.pop()
            if start in seen or start not in self.blocks:
                continue
            seen.add(start)
            pending.extend(self.blocks[start].successors)
        return seen

    def reverse_postorder(self):
        """
        Order blocks so each comes before its successors, back edges aside.

        Returns:
            list: Block start offsets.
        """
        order = []
        seen = set()
        stack = [(self.start, iter(self.blocks[self.start].successors))] if self.start in self.blocks else []
        seen.add(self.start)
        while stack:
            start, successors = stack[-1]
            advanced = False
            for successor in successors:
                if successor not in seen and successor in self.blocks:
                    seen.add(successor)
                    stack.append((successor, iter(self.blocks[successor].successors)))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                order.append(start)
        order.reverse()
        return order

    def dominators(self):
        """
        Compute the immediate dominator of every block.

        Returns:
            dict: Block start to its immediate dominator's start; the entry maps to itself.
        """
        order = self.reverse_postorder()
        index = {start: place for place, start in enumerate(order)}
        idom = {self.start: self.start}
        changed = True
        while changed:
            changed = False
            for start in order[1:]:
                chosen = None
                for predecessor in self.predecessors[start]:
                    if predecessor not in idom:
                        continue
                    if chosen is None:
                        chosen = predecessor
                        continue
                    first, second = predecessor, chosen
                    while first != second:
                        while index[first] > index[second]:
                            first = idom[first]
                        while index[second] > index[first]:
                            second = idom[second]
                    chosen = first
                if chosen is not None and idom.get(start) != chosen:
                    idom[start] = chosen
                    changed = True
        return idom

    def back_edges(self):
        """
        Find edges that go to a block dominating their source: loop back edges.

        Returns:
            set: (source start, target start) pairs.
        """
        idom = self.dominators()
        edges = set()
        for block in self.blocks.values():
            for successor in block.successors:
                walker = block.start
                while True:
                    if walker == successor:
                        edges.add((block.start, successor))
                        break
                    parent = idom.get(walker)
                    if parent is None or parent == walker:
                        break
                    walker = parent
        return edges
