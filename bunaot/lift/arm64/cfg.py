"""
Basic blocks and edges of one compiled AArch64 unit.

The unit is decoded linearly with the AArch64 decoder. Blocks begin at the
unit start, at every branch target inside the unit and after every branch,
return or trap; `b.cond`, `cbz`, `cbnz`, `tbz` and `tbnz` are the conditional
branches, `b` and `br` the unconditional ones. Calls do not end blocks. A
branch that leaves the unit is kept as an exit, and so is `br`, whose target is
a register. The blocks have the shape `ControlFlow` gives, so the structurer
and the dominator analyses work on them unchanged.
"""

import collections

from ...arm64 import Memory, Register, decode_range
from ..cfg import BasicBlock, ControlFlow

ENDS_BLOCK = ('udf', 'brk', 'hlt', '(bad)')
EPILOGUE_COPIES = 3
EPILOGUE_LENGTH = 8
EPILOGUE_MNEMONICS = frozenset(('mov', 'add', 'ldp', 'ldr'))
RESTORED = frozenset(('x19', 'x20', 'x21', 'x22', 'x23', 'x24', 'x29', 'x30', 'd8', 'd9', 'd10', 'd11', 'd12', 'd13', 'd14', 'd15'))


class Arm64ControlFlow(ControlFlow):
    """
    The blocks of one AArch64 unit, keyed by start offset.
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
        self.copy_epilogues()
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

    def copy_epilogues(self):
        """
        Give the predecessors of a shared epilogue their own copies of it.

        Compiled units often reach one `ret` from several paths. Each path
        returns its own value, so the copies let each path end with its own
        return instead of a jump. AArch64 blocks start at multiples of four, so
        a copy is keyed one, two or three bytes after the epilogue it copies.
        """
        users = collections.defaultdict(list)
        for block in self.blocks.values():
            for successor in block.successors:
                if successor not in users[successor] and block.start not in users[successor]:
                    users[successor].append(block.start)
        for start, sources in list(users.items()):
            epilogue = self.blocks.get(start)
            if epilogue is None or len(sources) < 2 or not is_epilogue(epilogue):
                continue
            for copy, source in enumerate(sorted(sources)[1:EPILOGUE_COPIES + 1], 1):
                key = start + copy
                self.blocks[key] = epilogue._replace(start=key)
                block = self.blocks[source]
                self.blocks[source] = block._replace(successors=tuple(key if successor == start else successor for successor in block.successors))


def is_epilogue(block):
    """
    Whether a block only tears down the frame and returns.

    Args:
        block (BasicBlock): A block.

    Returns:
        bool: True for a returning block of frame moves and pair loads.
    """
    if block.kind != 'return' or len(block.instructions) > EPILOGUE_LENGTH:
        return False
    for instruction in block.instructions[:-1]:
        if instruction.mnemonic not in EPILOGUE_MNEMONICS:
            return False
        registers = [operand for operand in instruction.operands if isinstance(operand, Register)]
        memory = [operand for operand in instruction.operands if isinstance(operand, Memory)]
        if instruction.mnemonic in ('ldp', 'ldr'):
            if len(memory) != 1 or memory[0].base != 'sp' or any(register.name not in RESTORED for register in registers):
                return False
        elif not registers or registers[0].name != 'sp':
            return False
    return True
