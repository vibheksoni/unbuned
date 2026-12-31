"""
The `FaultSites` section: what each throwing place of the code throws.

A fault site is an offset in the code of the image, counted from the start of
the code part, where a null access faults, or a loop poll, where the engine
stops a loop. Sites are in ascending order. The section opens with a header,
then one checkpoint of 8 bytes for every block of 64 sites, which holds the
offset of the site before the block and where the block's steps begin. Then
come the first words of the throw sites, eight prefix codes, and the steps.

Each step is a varint of `isFrameless | isLoopPoll << 1 | distance << 2`,
where the distance is in bytes from the site before. A null access continues
with a varint of `firstWordNumber << 1 | hasLaterWords`, and when it has later
words, a code that names the second word and, through the block's later-word
table, the third. A throw word packs a kind, a representation, a register and
an argument, as `ThrowSiteWord` does in the engine.
"""

import collections
import struct

from .errors import ImageError
from .prefix_code import read_codes
from .side_tables_stream import CodedStream

HEADER_FORMAT = '<4I'
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
CHECKPOINT_FORMAT = '<2I'
CHECKPOINT_SIZE = struct.calcsize(CHECKPOINT_FORMAT)
SITES_BETWEEN_CHECKPOINTS = 64
FAULT_KIND_COUNT = 8
NARROW_NONE = (1 << 17) - 1
NONE_WORD = 0xFFFFFFFF
UNINITIALIZED_BINDING_KIND = 4
ERROR_WITH_MESSAGE_KIND = 6
RAW_WORD_REPRESENTATION = 11
THROW_KINDS = (
    'NullishRead',
    'NullishWrite',
    'NullishIterate',
    'NullishSpread',
    'UninitializedBinding',
    'NotAFunction',
    'ErrorWithMessage',
    'NullishUpdate',
)
REPRESENTATIONS = (
    'Unchosen',
    'Void',
    'Boolean',
    'Int32',
    'Int64',
    'Double',
    'OptionalInt64',
    'OptionalDouble',
    'Cell',
    'Cell32',
    'JSValue',
    'RawWord',
)
ERROR_KINDS = (
    'Error',
    'EvalError',
    'RangeError',
    'ReferenceError',
    'SyntaxError',
    'TypeError',
    'URIError',
    'AggregateError',
)
RUNTIME_ERROR_KINDS = (
    'UninitializedBinding',
    'ConstantAssignment',
    'UninitializedThis',
    'ThisAlreadyBound',
    'DeleteSuperProperty',
    'UnresolvableReference',
    'ImportAssignment',
    'NotDestructurable',
    'DerivedConstructorResult',
    'StaticPrototypeKey',
    'IteratorResultNotObject',
    'IteratorWithoutThrowMethod',
    'IteratorNotObject',
    'InvalidPrivateRead',
    'InvalidPrivateWrite',
    'InvalidPrivateBrand',
    'PrivateFieldExists',
    'PrivateMethodWrite',
    'PrivateAccessorWithoutGetter',
    'PrivateAccessorWithoutSetter',
    'StaticPrivateInNotObject',
    'SpreadResultNotObject',
    'OmittedFromExecutable',
    'FunctionNotCompiled',
    'AsyncFromSyncIteratorMissing',
    'AsyncFromSyncIteratorNotObject',
    'ResourceNotObject',
    'DisposeMethodAbsent',
    'DisposeMethodNotCallable',
)

FaultSite = collections.namedtuple('FaultSite', ['offset', 'kind', 'has_frame', 'throw'])
ThrowSite = collections.namedtuple(
    'ThrowSite',
    ['kind', 'representation', 'register', 'argument', 'text', 'error', 'runtime_error', 'false_proof', 'words'],
)


class FaultKind(object):
    """
    Indexes of the prefix codes of the fault sites, as `SiteByte` numbers them.
    """

    STEP_START = 0
    STEP_CONTINUATION = 1
    NUMBER_START = 2
    NUMBER_CONTINUATION = 3
    LATER_WORDS_CODE = 4
    SHORT_WORD_LOW = 5
    SHORT_WORD_HIGH = 6
    LATER_WORDS_VARINT = 7


class LaterWords(object):
    """
    The second and third words of the throw sites of one block, as the block names them.
    """

    CODE_OF_DEFAULT = 0
    FIRST_REPEATED = 1
    CODE_OF_WIDE = 62
    TWO_WORD_CODE = 63
    FIRST_SHORT = 64
    CAPACITY = CODE_OF_WIDE - FIRST_REPEATED

    def __init__(self, default_word):
        """
        Start the table of a block, with nothing noted yet.

        Args:
            default_word (int): The second word that code 0 stands for.
        """
        self.default_word = default_word
        self.noted = []

    def read(self, stream):
        """
        Read the later words of one site.

        Args:
            stream (CodedStream): The steps, positioned at a later-words code.

        Returns:
            tuple: (the next word, the one after it or 0).

        Raises:
            ImageError: When a code repeats a word that the block has not noted.
        """
        code = stream.symbol(FaultKind.LATER_WORDS_CODE)
        if code == self.CODE_OF_DEFAULT:
            return self.default_word, 0
        if code == self.TWO_WORD_CODE:
            first = stream.varint(FaultKind.LATER_WORDS_VARINT, FaultKind.LATER_WORDS_VARINT)
            second = stream.varint(FaultKind.LATER_WORDS_VARINT, FaultKind.LATER_WORDS_VARINT)
            return first, second
        if code < self.CODE_OF_WIDE:
            index = code - self.FIRST_REPEATED
            if index >= len(self.noted):
                raise ImageError('a fault site repeats word {} before the block notes it'.format(index))
            return self.noted[index], 0
        if code == self.CODE_OF_WIDE:
            word = stream.varint(FaultKind.LATER_WORDS_VARINT, FaultKind.LATER_WORDS_VARINT)
        else:
            low = stream.symbol(FaultKind.SHORT_WORD_LOW)
            high = stream.symbol(FaultKind.SHORT_WORD_HIGH)
            word = (code - self.FIRST_SHORT) << 16 | high << 8 | low
        if len(self.noted) < self.CAPACITY:
            self.noted.append(word)
        return word, 0


def decode_throw(words, image_text):
    """
    Decode the words of a throw site.

    Args:
        words (tuple): The first word, and the second and third words, of the site.
        image_text (ImageText|None): Resolves string numbers to text.

    Returns:
        ThrowSite: The kind, representation and argument of the throw, with
        the text it names where the image has one.
    """
    first, second, third = words
    kind = (first >> 5) & 7
    register = first & 31
    representation = (first >> 8) & 15
    has_wide_argument = bool((first >> 12) & 1)
    callee_is_read_from_receiver = bool((first >> 14) & 1)
    narrow = (first >> 15) & NARROW_NONE
    if has_wide_argument:
        argument = None if second == NONE_WORD else second
    elif kind == UNINITIALIZED_BINDING_KIND and callee_is_read_from_receiver:
        argument = register << 17 | narrow
    else:
        argument = None if narrow == NARROW_NONE else narrow
    if kind >= len(THROW_KINDS):
        raise ImageError('a throw site has kind {}'.format(kind))
    kind_name = THROW_KINDS[kind]
    representation_name = REPRESENTATIONS[representation] if representation < len(REPRESENTATIONS) else str(representation)
    false_proof = kind == ERROR_WITH_MESSAGE_KIND and callee_is_read_from_receiver
    error = None
    runtime_error = None
    text = None
    if kind == ERROR_WITH_MESSAGE_KIND and not false_proof:
        if representation == RAW_WORD_REPRESENTATION:
            runtime_error = RUNTIME_ERROR_KINDS[register] if register < len(RUNTIME_ERROR_KINDS) else str(register)
        else:
            error = ERROR_KINDS[register] if register < len(ERROR_KINDS) else str(register)
        text = _text_of(image_text, argument)
    elif not false_proof and kind_name in ('NullishRead', 'NullishWrite', 'NotAFunction', 'UninitializedBinding'):
        text = _text_of(image_text, argument)
    return ThrowSite(
        kind_name,
        representation_name,
        register,
        argument,
        text,
        error,
        runtime_error,
        false_proof,
        (first, second, third),
    )


def _text_of(image_text, number):
    """
    Read the text of a string number, if there is one.

    Args:
        image_text (ImageText|None): Resolves string numbers to text.
        number (int|None): String number, or None for no string.

    Returns:
        str|None: The text, or None when there is no string or no text source.
    """
    if image_text is None or number is None:
        return None
    return image_text.string(number)


class FaultSites(object):
    """
    The fault sites of an image, found by code offset.
    """

    def __init__(self, image, image_text):
        """
        Open the `FaultSites` section of an image.

        Args:
            image (Image): The image whose fault sites to read.
            image_text (ImageText): Resolves string numbers to text.
        """
        self._setup(image.section('FaultSites'), image_text, image.header.code.functions_end)

    @classmethod
    def from_bytes(cls, data, image_text=None, functions_end=None):
        """
        Open a `FaultSites` section that is already in memory.

        Args:
            data (bytes): The section.
            image_text (ImageText|None): Resolves string numbers to text.
            functions_end (int|None): Offset past the last function of the code, or None to skip that check.

        Returns:
            FaultSites: The fault sites of the section.
        """
        sites = cls.__new__(cls)
        sites._setup(data, image_text, functions_end)
        return sites

    def _setup(self, data, image_text, functions_end):
        """
        Read the header, the checkpoints, the first words and the prefix codes.

        Args:
            data (bytes): The section.
            image_text (ImageText|None): Resolves string numbers to text.
            functions_end (int|None): Offset past the last function of the code.

        Raises:
            ImageError: When the section is shorter than its header says.
        """
        self.image_text = image_text
        self.functions_end = functions_end
        self.count = 0
        self._checkpoints = ()
        self._first_words = ()
        self._codes = []
        self._steps = b''
        self._default_word = 0
        if not data:
            return
        if len(data) < HEADER_SIZE:
            raise ImageError('the fault sites are shorter than their header')
        number, first_word_count, default_word, size_of_codes = struct.unpack_from(HEADER_FORMAT, data, 0)
        checkpoints = (number + SITES_BETWEEN_CHECKPOINTS - 1) // SITES_BETWEEN_CHECKPOINTS
        first_words_at = HEADER_SIZE + checkpoints * CHECKPOINT_SIZE
        codes_at = first_words_at + first_word_count * 4
        steps_at = codes_at + size_of_codes
        if steps_at > len(data):
            raise ImageError('the fault sites end past the section')
        self.count = number
        self._default_word = default_word
        self._checkpoints = tuple(struct.iter_unpack(CHECKPOINT_FORMAT, data[HEADER_SIZE:first_words_at]))
        self._first_words = struct.unpack_from('<{}I'.format(first_word_count), data, first_words_at)
        self._codes = read_codes(data[codes_at:steps_at], FAULT_KIND_COUNT)
        self._steps = data[steps_at:]

    def _sites_of_block(self, block):
        """
        Decode the sites of one block of 64.

        Args:
            block (int): Index of the block.

        Yields:
            FaultSite: Each site of the block, in order.

        Raises:
            ImageError: When a first word number is past the table.
        """
        previous, steps_at = self._checkpoints[block]
        stream = CodedStream(self._codes, self._steps, steps_at)
        later = LaterWords(self._default_word)
        first = block * SITES_BETWEEN_CHECKPOINTS
        for _ in range(min(SITES_BETWEEN_CHECKPOINTS, self.count - first)):
            word = stream.varint(FaultKind.STEP_START, FaultKind.STEP_CONTINUATION)
            has_frame = not (word & 1)
            previous += word >> 2
            if word & 2:
                yield FaultSite(previous, 'LoopPoll', has_frame, None)
                continue
            number = stream.varint(FaultKind.NUMBER_START, FaultKind.NUMBER_CONTINUATION)
            index = number >> 1
            if index >= len(self._first_words):
                raise ImageError('a fault site names first word {} of {}'.format(index, len(self._first_words)))
            if number & 1:
                second, third = later.read(stream)
            else:
                second, third = self._default_word, 0
            throw = decode_throw((self._first_words[index], second, third), self.image_text)
            yield FaultSite(previous, 'NullCheck', has_frame, throw)

    def all(self):
        """
        Decode every fault site of the section, checking each block against its checkpoint.

        Yields:
            FaultSite: Each site, in ascending offset order.

        Raises:
            ImageError: When a block does not end where the next checkpoint says it does.
        """
        for block in range(len(self._checkpoints)):
            last = None
            for site in self._sites_of_block(block):
                last = site.offset
                yield site
            if block + 1 < len(self._checkpoints) and last != self._checkpoints[block + 1][0]:
                raise ImageError('fault block {} ends at {}, its checkpoint says {}'.format(
                    block, last, self._checkpoints[block + 1][0]))

    def at(self, offset):
        """
        Find the fault site at a code offset.

        Args:
            offset (int): Offset of the site in the code part of the image.

        Returns:
            FaultSite|None: The site, or None when no fault site is there.
        """
        if not self.count:
            return None
        if self.functions_end is not None and offset >= self.functions_end:
            return None
        checkpoints = self._checkpoints
        low = 0
        high = len(checkpoints)
        while low < high:
            middle = (low + high) // 2
            if checkpoints[middle][0] < offset:
                low = middle + 1
            else:
                high = middle
        if low == 0:
            return None
        for site in self._sites_of_block(low - 1):
            if site.offset == offset:
                return site
            if site.offset > offset:
                return None
        return None
