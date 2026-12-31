"""
Turn the blocks of a unit into nested `if`, loops, `break` and `continue`.

Conditionals are closed at the immediate post-dominator of their branch
block. Loops are natural loops around back edges; inside one, edges to its
header continue it and edges to its exit break out of it. Anything that does
not fit is kept as a labeled jump so no code is lost.
"""

import collections

from .conditions import invert
from .ir import Block, If, Jump, Loop, Unary

EXIT = -1
TAIL_BLOCKS = 64
TAIL_STATEMENTS = 40
COPY_BUDGET = 400
COPY_DEPTH = 3
REACH_LIMIT = 4096
MEETING_TRIES = 4


def negate(test):
    """
    Logical negation of a condition, folding a double negation.

    Args:
        test (Node): The condition.

    Returns:
        Node: Its negation.
    """
    if isinstance(test, Unary) and test.operator == '!':
        return test.operand
    inverted = invert(test)
    return inverted if inverted is not None else Unary('!', test)


def statement_count(statements):
    """
    How many statements a list holds, counting those nested in branches and loops.

    Args:
        statements (list): Statements.

    Returns:
        int: The count.
    """
    total = 0
    pending = list(statements)
    while pending:
        statement = pending.pop()
        total += 1
        for value in statement.__dict__.values():
            if isinstance(value, Block):
                pending.extend(value.statements)
    return total


class Structurer(object):
    """
    Structures one unit's control flow.
    """

    def __init__(self, flow, lift_block, skipped_edges=None):
        """
        Prepare the analyses structuring needs.

        Args:
            flow (ControlFlow): The unit's blocks.
            lift_block (callable): Called with a block start; returns (Block of statements, taken condition or None, ending statement or None).
            skipped_edges (set): (source, target) edges into slow paths to leave out.
        """
        self.flow = flow
        self.lift_block = lift_block
        self.skipped = skipped_edges or set()
        self.successors = {}
        for start, block in flow.blocks.items():
            self.successors[start] = tuple(target for target in block.successors if (start, target) not in self.skipped and target in flow.blocks)
        self.reachable = self.find_reachable()
        self.back_edges = self.find_back_edges()
        self.loops = self.find_loops()
        self.postdominators = self.find_postdominators()
        self.emitted = set()
        self.labels = set()
        self.tails = {}
        self.position = None
        self.copied = 0
        self.copy_depth = 0
        self.too_large = set()

    def find_reachable(self):
        """
        Blocks reachable from the entry without skipped edges.

        Returns:
            set: Block starts.
        """
        seen = set()
        pending = [self.flow.start]
        while pending:
            start = pending.pop()
            if start in seen or start not in self.flow.blocks:
                continue
            seen.add(start)
            pending.extend(self.successors[start])
        return seen

    def order(self):
        """
        Reverse postorder of the reachable blocks.

        Returns:
            list: Block starts.
        """
        order = []
        seen = {self.flow.start}
        stack = [(self.flow.start, iter(self.successors.get(self.flow.start, ())))]
        while stack:
            start, successors = stack[-1]
            advanced = False
            for successor in successors:
                if successor not in seen:
                    seen.add(successor)
                    stack.append((successor, iter(self.successors.get(successor, ()))))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                order.append(start)
        order.reverse()
        return order

    def find_back_edges(self):
        """
        Edges that close a loop in a depth-first walk.

        Returns:
            set: (source, header) pairs.
        """
        edges = set()
        state = {}
        stack = [(self.flow.start, iter(self.successors.get(self.flow.start, ())))]
        state[self.flow.start] = 1
        while stack:
            start, successors = stack[-1]
            advanced = False
            for successor in successors:
                mark = state.get(successor)
                if mark == 1:
                    edges.add((start, successor))
                elif mark is None:
                    state[successor] = 1
                    stack.append((successor, iter(self.successors.get(successor, ()))))
                    advanced = True
                    break
            if not advanced:
                state[start] = 2
                stack.pop()
        return edges

    def find_loops(self):
        """
        Natural loop bodies, by header.

        Returns:
            dict: Header start to the set of block starts in its loop.
        """
        predecessors = {}
        for start in self.reachable:
            for successor in self.successors[start]:
                predecessors.setdefault(successor, []).append(start)
        loops = {}
        for source, header in self.back_edges:
            body = loops.setdefault(header, {header})
            pending = [source]
            while pending:
                start = pending.pop()
                if start in body:
                    continue
                body.add(start)
                pending.extend(predecessors.get(start, ()))
        return loops

    def find_postdominators(self):
        """
        Immediate post-dominator of every block, with one virtual exit.

        Returns:
            dict: Block start to its immediate post-dominator, `EXIT` when none.
        """
        nodes = list(self.reachable)
        successors = {start: list(self.successors[start]) or [EXIT] for start in nodes}
        predecessors = {EXIT: []}
        for start in nodes:
            predecessors.setdefault(start, [])
        for start, targets in successors.items():
            for target in targets:
                predecessors.setdefault(target, []).append(start)
        order = []
        seen = {EXIT}
        stack = [(EXIT, iter(predecessors[EXIT]))]
        while stack:
            node, items = stack[-1]
            advanced = False
            for item in items:
                if item not in seen:
                    seen.add(item)
                    stack.append((item, iter(predecessors.get(item, ()))))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                order.append(node)
        order.reverse()
        index = {node: place for place, node in enumerate(order)}
        ipdom = {EXIT: EXIT}
        changed = True
        while changed:
            changed = False
            for node in order[1:]:
                chosen = None
                for successor in successors.get(node, ()):
                    if successor not in ipdom:
                        continue
                    if chosen is None:
                        chosen = successor
                        continue
                    first, second = successor, chosen
                    while first != second:
                        while index.get(first, -1) > index.get(second, -1):
                            first = ipdom[first]
                        while index.get(second, -1) > index.get(first, -1):
                            second = ipdom[second]
                    chosen = first
                if chosen is not None and ipdom.get(node) != chosen:
                    ipdom[node] = chosen
                    changed = True
        return ipdom

    def run(self):
        """
        Structure the whole unit.

        Returns:
            Block: The unit's statements.
        """
        return self.region(self.flow.start, EXIT, ())

    def label_of(self, start):
        """
        Label name for a block that needs one.

        Args:
            start (int): Block start.

        Returns:
            str: The label.
        """
        return 'L{:x}'.format(start)

    def loop_exit(self, header):
        """
        The block a loop leaves to.

        Exits whose code is small enough to copy where they are taken are
        passed over, then the exit most edges leave to wins, then the closest
        one after the header.

        Args:
            header (int): Loop header start.

        Returns:
            int: Exit block start, or `EXIT` when the loop never leaves normally.
        """
        body = self.loops[header]
        exits = collections.Counter()
        for start in body:
            for successor in self.successors[start]:
                if successor not in body:
                    exits[successor] += 1
        if not exits:
            return EXIT
        return min(exits, key=lambda start: (self.tail_of(start) is not None and len(exits) > 1, -exits[start], start < header, start))

    def jump_to(self, target, stop, loops):
        """
        Statements for an edge that leaves the current region.

        Args:
            target (int): Target block start.
            stop (int): Where the current region ends.
            loops (tuple): Active loops, innermost last, as (header, exit) pairs.

        Returns:
            list: Statements, empty when the edge simply falls into `stop`.
        """
        if target == stop:
            return []
        for depth, (header, exit_block) in enumerate(reversed(loops)):
            label = None if depth == 0 else self.label_of(header)
            if target == header:
                if label:
                    self.labels.add(header)
                return [Jump('continue', label)]
            if target == exit_block:
                if label:
                    self.labels.add(header)
                return [Jump('break', label)]
        tail = self.tail_of(target)
        if tail is not None:
            copy = self.duplicate(target, tail, loops)
            if copy is not None:
                return copy
        return [Jump('goto', self.label_of(target))]

    def tail_of(self, target):
        """
        The blocks reachable from a block, when they are few.

        Args:
            target (int): Block start.

        Returns:
            frozenset: The block starts, or None when too many blocks follow.
        """
        if target in self.tails:
            return self.tails[target]
        found = set()
        pending = [target]
        tail = None
        while pending:
            start = pending.pop()
            if start in found or start == EXIT:
                continue
            found.add(start)
            if len(found) > TAIL_BLOCKS:
                break
            pending.extend(self.successors.get(start, ()))
        else:
            tail = frozenset(found)
        self.tails[target] = tail
        return tail

    def duplicate(self, target, tail, loops):
        """
        Structure a small tail again where an edge jumps to it.

        The copy is kept only when it prints as few statements, so a jump to
        a large region stays a jump. A tail found too large under the same
        loops is not tried again, since every later attempt would structure
        the same blocks only to throw them away.

        Args:
            target (int): First block of the tail.
            tail (frozenset): Blocks of the tail.
            loops (tuple): Active loops.

        Returns:
            list: The tail's statements, or None when the copy is too large.
        """
        if self.copied >= COPY_BUDGET or self.copy_depth >= COPY_DEPTH:
            return None
        key = (target, loops)
        if key in self.too_large:
            return None
        saved = self.emitted
        self.emitted = saved - tail
        statements = None
        self.copy_depth += 1
        try:
            statements = self.region(target, EXIT, loops).statements
        finally:
            self.copy_depth -= 1
            cost = statement_count(statements) if statements is not None else None
            if cost is None or cost > TAIL_STATEMENTS:
                self.emitted = saved
            else:
                self.emitted = saved | tail
        if cost > TAIL_STATEMENTS:
            self.too_large.add(key)
            return None
        self.copied += cost
        return statements

    def region(self, start, stop, loops):
        """
        Structure blocks from `start` until `stop`.

        Args:
            start (int): First block.
            stop (int): Block that ends the region, or `EXIT`.
            loops (tuple): Active loops, innermost last, as (header, exit) pairs.

        Returns:
            Block: Statements of the region.
        """
        out = Block()
        node = start
        active_headers = {header for header, _ in loops}
        while node != stop and node != EXIT:
            if node in self.emitted:
                out.statements.extend(self.jump_to(node, stop, loops))
                break
            if node in self.loops and node not in active_headers:
                exit_block = self.loop_exit(node)
                body = self.loop_body(node, exit_block, loops)
                loop = Loop(body)
                out.statements.append(loop)
                if node in self.labels:
                    loop.label = self.label_of(node)
                if exit_block == EXIT or exit_block in self.emitted:
                    break
                node = exit_block
                continue
            self.emitted.add(node)
            statements, condition, ending = self.lift_block(node)
            out.statements.extend(statements.statements)
            if ending is not None:
                out.statements.append(ending)
                break
            successors = self.successors[node]
            if len(successors) == 2 and condition is not None:
                taken, fallthrough = successors
                join = self.postdominators.get(node, EXIT)
                if join == node:
                    join = EXIT
                if join == EXIT:
                    join = self.meeting_point(taken, fallthrough, loops)
                if self.inside_loop_exit(join, loops):
                    join = stop
                then = self.branch(taken, join, stop, loops)
                otherwise = self.branch(fallthrough, join, stop, loops)
                if not then.statements and otherwise.statements:
                    out.statements.append(If(negate(condition), otherwise))
                elif then.statements:
                    out.statements.append(If(condition, then, otherwise if otherwise.statements else None))
                if join == EXIT or join == stop:
                    break
                node = join
                continue
            if len(successors) == 2:
                successors = successors[1:]
            if not successors:
                break
            target = successors[0]
            if target in active_headers or target in {exit_block for _, exit_block in loops} or target == stop:
                out.statements.extend(self.jump_to(target, stop, loops))
                break
            if target in self.emitted:
                out.statements.extend(self.jump_to(target, stop, loops))
                break
            node = target
        return out

    def forward_reach(self, start, loops, cut=EXIT):
        """
        Blocks an arm can reach before it leaves the code still to structure.

        Args:
            start (int): First block of the arm.
            loops (tuple): Active loops.
            cut (int): A block not to pass through, or `EXIT`.

        Returns:
            set: Reached block starts, stopping at emitted blocks, at `cut` and at the headers and exits of active loops.
        """
        barriers = {header for header, _ in loops} | {exit_block for _, exit_block in loops} | {cut}
        found = set()
        pending = [start]
        while pending and len(found) < REACH_LIMIT:
            block = pending.pop()
            if block in found or block == EXIT or block in barriers or block in self.emitted:
                continue
            found.add(block)
            pending.extend(self.successors.get(block, ()))
        return found

    def meeting_point(self, taken, fallthrough, loops):
        """
        The first block both arms of a branch reach, when no block postdominates the branch.

        A branch whose one arm returns has no postdominator, yet its arms may
        still meet; joining them there keeps the shared code after the `if`
        instead of inside one arm with a jump from the other. A block is only
        a join when the arms cannot meet without passing through it.

        Args:
            taken (int): Target of the taken edge.
            fallthrough (int): Target of the other edge.
            loops (tuple): Active loops.

        Returns:
            int: The meeting block, or `EXIT` when the arms never meet.
        """
        common = self.forward_reach(taken, loops) & self.forward_reach(fallthrough, loops)
        if not common:
            return EXIT
        active = {header for header, _ in loops}
        inner = [body for header, body in self.loops.items() if header not in active]
        candidates = [block for block in common if not any(block in body and block not in self.loops for body in inner)]
        if not candidates:
            return EXIT
        position = self.positions()
        candidates.sort(key=lambda block: position.get(block, len(position)))
        for join in candidates[:MEETING_TRIES]:
            if not self.forward_reach(taken, loops, join) & self.forward_reach(fallthrough, loops, join):
                return join
        return EXIT

    def positions(self):
        """
        Position of every reachable block in reverse postorder, computed once.

        Returns:
            dict: Block start to position.
        """
        if self.position is None:
            self.position = {start: index for index, start in enumerate(self.order())}
        return self.position

    def inside_loop_exit(self, join, loops):
        """
        Whether a join point lies outside the innermost active loop.

        Args:
            join (int): Join block start.
            loops (tuple): Active loops.

        Returns:
            bool: True when the join is not part of the innermost loop body.
        """
        if not loops or join == EXIT:
            return False
        header, _ = loops[-1]
        return join not in self.loops[header]

    def branch(self, target, join, stop, loops):
        """
        Structure one arm of a conditional.

        Args:
            target (int): First block of the arm.
            join (int): Where the arms meet.
            stop (int): End of the enclosing region.
            loops (tuple): Active loops.

        Returns:
            Block: Statements of the arm.
        """
        if target == join:
            return Block()
        headers = {header for header, _ in loops}
        exits = {exit_block for _, exit_block in loops}
        if target in headers or target in exits or target == stop or target in self.emitted:
            return Block(self.jump_to(target, stop, loops))
        return self.region(target, join, loops)

    def loop_body(self, header, exit_block, loops):
        """
        Structure a loop's body.

        Args:
            header (int): Loop header start.
            exit_block (int): Block the loop exits to.
            loops (tuple): Enclosing active loops.

        Returns:
            Block: The body.
        """
        inner = loops + ((header, exit_block),)
        body = self.region(header, EXIT, inner)
        while body.statements and isinstance(body.statements[-1], Jump) and body.statements[-1].kind == 'continue' and body.statements[-1].label is None:
            body.statements.pop()
        return body
