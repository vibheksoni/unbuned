"""
Meaning of the AArch64 shared stubs that compiled code calls but the image does not list.

`Arm64Leaves` gives the same answers as the x86-64 `LeafStubs`: `classify`
returns what an entry does, which register carries each operand and which
register or the flags carry the result. The recognizers of `leaves_kinds` read
the first instructions of the body. An entry that only moves registers or
constants before it falls or branches into another entry is a `move_then`,
whose details hold the moves and the body's own meaning. A body no recognizer
names is named by the first runtime operation it calls, with the kinds of the
x86-64 classifier, so the semantics treat both alike.
"""

from ...arm64 import DecodeError, Immediate, Register, decode
from ..leaf_stubs import STRING_CONSTANT_BASE_WORD, source_of
from ..leaf_stubs_kinds import OPERATION_KINDS, LeafSemantics, operation_family, poll_prefix_kind
from .leaves_kinds import STRUCTURAL, throw_at_site
from .state import canonical

MAX_MOVE_DEPTH = 4
WINDOW_SIZE = 64
MAX_MOVES = 4
SLIM_CLOSURE_HEADERS = 'slimClosureHeaders'
SLIM_CLOSURE_FORMS = 8
POINTER_SIZE = 8
HELPER_OPERATIONS = frozenset(('BarrierSlow', 'DidCreateFieldAt', 'RememberElement', 'HandleException', 'WriteBarrier', 'LookupExceptionHandler'))
OPERATION_INPUTS = {
    'SingletonClosure': {'table_index': 'x1'},
}


class Arm64Leaves(object):
    """
    Names the shared stub entries of one AArch64 image by the machine code of their bodies.
    """

    def __init__(self, image, code, stub_map, tables):
        """
        Prepare to classify the shared entries of an image.

        Args:
            image (Image): The image whose entries to classify.
            code (bytes): The image's code part.
            stub_map (Arm64StubMap): The stub map, which knows the copies of shared code.
            tables (EngineTables): Engine tables with the AArch64 instance constants.
        """
        self.image = image
        self.code = code
        self.stub_map = stub_map
        self.string_cells_offset = tables.constant('offsetOfStringCells')
        self.slim_headers = tables.instance_members.get(SLIM_CLOSURE_HEADERS)
        self.cache = {}
        self.bodies = {}

    def is_slim_closure_header(self, displacement):
        """
        Whether an instance offset reads one of the slim closure headers.

        Args:
            displacement (int): Offset from the instance.

        Returns:
            bool: True inside `slimClosureHeaders`.
        """
        if self.slim_headers is None:
            return False
        return self.slim_headers <= displacement < self.slim_headers + SLIM_CLOSURE_FORMS * POINTER_SIZE

    def window(self, offset, count=WINDOW_SIZE):
        """
        Decode the instructions a body starts with.

        Args:
            offset (int): Code offset of the body.
            count (int): Most instructions to decode.

        Returns:
            list: The instructions, ending early at the end of the copy or an undecodable word.
        """
        copy = self.stub_map.copy_of(offset)
        if copy is None:
            return []
        end = copy + self.stub_map.shared_size
        found = []
        while offset < end and len(found) < count:
            try:
                instruction = decode(self.code, offset, offset)
            except DecodeError:
                break
            found.append(instruction)
            offset += instruction.size
        return found

    def classify(self, offset):
        """
        Give the meaning of a shared entry, found once and then cached.

        Args:
            offset (int): Code offset of the entry, in any copy.

        Returns:
            LeafSemantics|None: The meaning, or None when no recognizer names the entry.
        """
        offset = self.stub_map.canonical(offset)
        if offset not in self.cache:
            self.cache[offset] = self.resolve(offset, 0)
        return self.cache[offset]

    def resolve(self, offset, depth):
        """
        Work out the meaning of an entry, following moves and branches into the bodies they reach.

        Args:
            offset (int): Code offset of the entry.
            depth (int): How many prologues have been followed already.

        Returns:
            LeafSemantics|None: The meaning of the entry.
        """
        offset = self.stub_map.canonical(offset)
        if not self.stub_map.is_shared(offset):
            return None
        if offset in self.bodies:
            return self.bodies[offset]
        window = self.window(offset)
        if not window:
            return None
        thrown = throw_at_site(self, window)
        if thrown is not None:
            self.bodies[offset] = thrown
            return thrown
        if depth < MAX_MOVE_DEPTH:
            if window[0].mnemonic == 'b' and window[0].target is not None:
                return self.resolve(window[0].target, depth + 1)
            moves, rest = read_moves(window)
            if moves:
                body = self.resolve(rest, depth + 1)
                if body is not None:
                    return self.move_then(moves, rest, body)
        meaning = self.recognize(offset, window)
        self.bodies[offset] = meaning
        return meaning

    def recognize(self, offset, window):
        """
        Name a body by its first instructions, else by the runtime operation it calls.

        Args:
            offset (int): Code offset of the body.
            window (list): Its first instructions.

        Returns:
            LeafSemantics|None: The meaning, or None.
        """
        for recognizer in STRUCTURAL:
            found = recognizer(self, window)
            if found is not None:
                return found
        operations = self.stub_map.describe(offset).operations
        if not operations:
            return None
        name = next((operation for operation in operations if operation not in HELPER_OPERATIONS), operations[0])
        kind = OPERATION_KINDS.get(name) or poll_prefix_kind(name) or operation_family(name)
        inputs = dict(OPERATION_INPUTS.get(name, {}))
        return LeafSemantics(kind, inputs, None, {'operation': name})

    def move_then(self, moves, target, body):
        """
        Describe an entry that moves registers before the body it reaches.

        Args:
            moves (tuple): (destination, source) pairs, a source being a register or an int.
            target (int): Code offset of the body.
            body (LeafSemantics): The body's meaning.

        Returns:
            LeafSemantics: Kind `move_then`, the body's inputs as registers of the entry, the body's result, and the body in details.
        """
        origin = {}
        for role, register in body.inputs.items():
            source = source_of(moves, register)
            if isinstance(source, str):
                origin[role] = source
        return LeafSemantics('move_then', origin, body.result, {
            'target': target,
            'from': origin,
            'moves': moves,
            'body': body,
        })

    def string_constant_text(self, number, image_text):
        """
        Read the text of a string constant, as the string constant stub loads it by number.

        Args:
            number (int): The string constant number that the stub receives in its operand register.
            image_text (ImageText): Reader of the image's strings.

        Returns:
            str|None: The text, or None for a constant without text.
        """
        placed = len(image_text.placed_hashes)
        if number < 0 or number >= len(image_text.constant_words):
            return None
        if number < placed:
            word = STRING_CONSTANT_BASE_WORD | number
        else:
            word = image_text.constant_words[number]
        return image_text.view(word)


def read_moves(window):
    """
    Read the register and constant moves an entry starts with.

    Args:
        window (list): The entry's first instructions.

    Returns:
        tuple: ((destination, source) pairs, code offset after the moves and any branch), or ((), None).
    """
    moves = []
    index = 0
    while index < min(len(window), MAX_MOVES):
        instruction = window[index]
        operands = instruction.operands
        if instruction.mnemonic != 'mov' or len(operands) != 2 or not isinstance(operands[0], Register):
            break
        destination = canonical(operands[0].name)
        if not destination.startswith('x') or destination == 'xzr':
            break
        if isinstance(operands[1], Register):
            source = canonical(operands[1].name)
            if not source.startswith('x') or source == 'xzr':
                break
        elif isinstance(operands[1], Immediate):
            source = operands[1].value & ((1 << 64) - 1)
        else:
            break
        moves.append((destination, source))
        index += 1
    if not moves or index >= len(window):
        return (), None
    following = window[index]
    if following.mnemonic == 'b' and following.target is not None:
        return tuple(moves), following.target
    return tuple(moves), following.address
