"""
Meaning of the shared stubs that compiled code calls but the image does not list.

Most calls from compiled code into shared code go to entries that the image's
`StubAddresses` do not name, because the runtime looks stubs up by key only
and the compiled code calls them directly. `LeafStubs` names such an entry by
walking its machine code: `classify` returns what the entry does, which register
carries each operand and which register or flags carry the result.

An entry that only moves registers and then jumps into a shared body is a
`move_then`: its `details` hold the body's own meaning and the registers the
entry moves from, so the operand reaches the body in the register it expects.

`coverage` counts calls by the kind of their target, and `string_constant_text`
resolves a string constant number, as a string constant stub loads it, to the
text of the image.
"""

from ..layout import (
    STRING_HAS_LISTED_HASH,
    STRING_HAS_NO_HEADER,
    STRING_HAS_TEXT,
    STRING_IS_CODED,
)
from .leaf_stubs_kinds import LeafSemantics, classify_summary
from .leaf_stubs_layout import InstanceLayout
from .leaf_stubs_summary import BodySummary, read_prologue
from .leaf_stubs_walk import Walker

MAX_MOVE_DEPTH = 4
UNCLASSIFIED = 'unclassified'
STRING_CONSTANT_BASE_WORD = STRING_HAS_TEXT | STRING_HAS_NO_HEADER | STRING_IS_CODED | STRING_HAS_LISTED_HASH

__all__ = [
    'LeafSemantics',
    'LeafStubs',
]


def source_of(moves, register):
    """
    Follow the register moves of a prologue back to the register an operand comes from.

    Args:
        moves (tuple): (destination, source) pairs of the moves, in order.
        register (str): The register the body reads.

    Returns:
        str: The register at the entry that holds the operand.
    """
    mapping = {}
    for destination, source in moves:
        mapping[destination] = source
    current = register
    for _ in range(len(moves) + 1):
        if current not in mapping:
            break
        current = mapping[current]
    return current


class LeafStubs(object):
    """
    Names the shared stub entries of one image by the machine code of their bodies.
    """

    def __init__(self, image, code, stub_map):
        """
        Prepare to classify the shared entries of an image.

        Args:
            image (Image): The image whose entries to classify.
            code (bytes): The image's code part.
            stub_map (StubMap): The stub map of the image, which gives the end of shared code.
        """
        self.image = image
        self.code = code
        self.stub_map = stub_map
        self.layout = InstanceLayout(image)
        self.walker = Walker(code, stub_map.end_of_shared_code)
        self.walker.decoded = stub_map.decoded
        self.cache = {}
        self.bodies = {}
        self.summaries = {}

    def classify(self, offset):
        """
        Give the meaning of a shared entry, found once and then cached.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            LeafSemantics|None: The meaning, or None when no recognizer names the entry or it is not shared.
        """
        if offset not in self.cache:
            self.cache[offset] = self.resolve(offset, 0)
        return self.cache[offset]

    def resolve(self, offset, depth):
        """
        Work out the meaning of an entry, following move prologues into the bodies they reach.

        Args:
            offset (int): Code offset of the entry.
            depth (int): How many move prologues have been followed already.

        Returns:
            LeafSemantics|None: The meaning of the entry.
        """
        if not self.walker.is_shared(offset):
            return None
        if offset in self.bodies:
            return self.bodies[offset]
        prologue = read_prologue(self.walker, offset)
        if prologue.is_move_then and depth < MAX_MOVE_DEPTH:
            return self.move_then(prologue, depth)
        meaning = classify_summary(BodySummary(self.walker, self.layout, offset, 0, self.summaries))
        self.bodies[offset] = meaning
        return meaning

    def move_then(self, prologue, depth):
        """
        Describe an entry that moves registers and jumps into a body, with that body's meaning inside.

        Args:
            prologue (Prologue): The moves and the jump target.
            depth (int): How many move prologues have been followed already.

        Returns:
            LeafSemantics: Kind `move_then`, the body's inputs as registers of the entry, the body's result, and the body in details.
        """
        body = self.resolve(prologue.target, depth + 1)
        if body is None:
            return LeafSemantics('move_then', {}, None, {'target': prologue.target, 'from': {}, 'body': None})
        origin = {role: source_of(prologue.moves, register) for role, register in body.inputs.items()}
        return LeafSemantics('move_then', origin, body.result, {
            'target': prologue.target,
            'from': origin,
            'moves': prologue.moves,
            'body': body,
        })

    def coverage(self, call_counts):
        """
        Count calls by the kind of the entry each call goes to.

        Args:
            call_counts (dict): Code offset of a shared entry to the number of calls to it.

        Returns:
            dict: Kind to the number of calls, with `unclassified` for entries no recognizer names.
        """
        totals = {}
        for offset, calls in call_counts.items():
            meaning = self.classify(offset)
            kind = UNCLASSIFIED if meaning is None else meaning.kind
            totals[kind] = totals.get(kind, 0) + calls
        return totals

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
