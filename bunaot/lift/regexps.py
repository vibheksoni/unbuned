"""
Regular expression literals, read back from the image's RegExps table.

Every regular expression the program writes is compiled into a 32-byte record:
the string number of its pattern, the numbers of its compiled code, its flags
and a byte of bit fields. Code names a record by number:

* a `NewRegExpLiteral` entry takes the number in `rsi`; its entry thunk loads
  the flags into `edx`;
* a shared literal entry takes the number in `r10`; its thunk loads the flags
  into `ecx` and the `SharedRegExpLiteral` runtime entry into `r11d`;
* a literal matcher takes the number in `r10` and scales it by the record size
  to find the record.

Each case is read off the stub's own instructions, and a pattern is printed
only when the record number reaching the stub is a known constant, so a
printed literal is always the one the code uses.
"""

import re
import struct

from ..x86.decoder import decode_range
from .ir import Call, Member, Raw
from .patterns_types import canonical_register

RECORD_SIZE = 32
RECORD_SHIFT = 5
RECORD_FORMAT = '<IIIIIIIHBB'
PATTERN_FIELD = 0
FLAGS_FIELD = 7
FLAG_LETTERS = ((0, 'd'), (1, 'g'), (2, 'i'), (3, 'm'), (4, 's'), (5, 'u'), (6, 'v'), (7, 'y'))
FLAG_MASK = 0xFF
RECORD_REGISTER = 'r10'
LITERAL_REGISTER = 'rsi'
NEW_FLAGS_REGISTER = 'rdx'
SHARED_FLAGS_REGISTER = 'rcx'
ENTRY_REGISTER = 'r11'
ENTRY_SIZE = 8
STRING_VALUE_OFFSET = 8
NEW_OPERATION = 'NewRegExpLiteral'
SHARED_OPERATION = 'SharedRegExpLiteral'
RECEIVER_METHODS = (('RegExpTestBoxed', 'test'), ('RegExpTest', 'test'), ('RegExpExec', 'exec'))
SUBJECT_METHODS = (('StringMatchRegExp', 'match'), ('StringSearchRegExp', 'search'))
THUNK_HOPS = 3
BODY_LIMIT = 16
WINDOW = 96
LINE_BREAKS = {'\n': '\\n', '\r': '\\r', '\u2028': '\\u2028', '\u2029': '\\u2029'}
JUMP = re.compile(r'^jmp (0x[0-9a-f]+)$')
SET_IMMEDIATE = re.compile(r'^mov (\w+), (0x[0-9a-f]+|\d+)$')
CLEAR = re.compile(r'^xor (\w+), (\w+)$')
COPY = re.compile(r'^mov (\w+), (\w+)$')
SHIFT = re.compile(r'^shl (\w+), (\d+)$')
VALUE_LOAD = re.compile(r'^mov \w+, qword ptr \[(\w+) \+ (0x[0-9a-f]+|\d+)\]$')


class RegExpTable(object):
    """
    The image's regular expression records.
    """

    def __init__(self, image, text):
        """
        Read the table.

        Args:
            image (Image): The AOT image.
            text (ImageText): The image's strings.
        """
        try:
            self.data = image.section('RegExps')
        except (KeyError, AttributeError):
            self.data = b''
        self.text = text
        self.count = len(self.data) // RECORD_SIZE
        self.cache = {}

    def literal(self, record, flags=None):
        """
        Source text of a record as a JavaScript literal.

        Args:
            record (object): Value holding the record number.
            flags (object): Raw flags of the literal, or None to take the
                flags the record stores.

        Returns:
            str: Text such as `/\\bgo on\\b/i`, or None when the record is unknown.
        """
        if not isinstance(record, int) or not 0 <= record < self.count:
            return None
        if not isinstance(flags, int):
            flags = None
        key = (record, flags)
        if key in self.cache:
            return self.cache[key]
        fields = struct.unpack_from(RECORD_FORMAT, self.data, record * RECORD_SIZE)
        pattern = self.text.string(fields[PATTERN_FIELD])
        result = None
        if isinstance(pattern, str):
            letters = flag_letters(fields[FLAGS_FIELD] if flags is None else flags)
            result = '/{}/{}'.format(escape_pattern(pattern), letters)
        self.cache[key] = result
        return result


class EntryShape(object):
    """
    What the first instructions of a stub entry do with its registers.
    """

    def __init__(self, values, aliases, body):
        """
        Hold the shape.

        Args:
            values (dict): Registers the entry thunks set to constants.
            aliases (dict): Registers copied from others, mapped to the entry register they hold.
            body (list): Instruction texts after the thunks, up to `BODY_LIMIT`.
        """
        self.values = values
        self.aliases = aliases
        self.body = body

    def indexes_records(self):
        """
        Whether the body scales `r10` by the record size, as a literal matcher does.

        Returns:
            bool: True when a copy of `r10` is shifted left by `RECORD_SHIFT`.
        """
        copies = set()
        for text in self.body:
            copy = COPY.match(text)
            if copy and canonical_register(copy.group(2)) == RECORD_REGISTER:
                copies.add(canonical_register(copy.group(1)))
                continue
            shift = SHIFT.match(text)
            if shift and canonical_register(shift.group(1)) in copies and int(shift.group(2)) == RECORD_SHIFT:
                return True
        return False

    def subject_register(self):
        """
        Entry register holding the string the matcher reads.

        Returns:
            str: The register whose string value the body loads first, or None.
        """
        for text in self.body:
            load = VALUE_LOAD.match(text)
            if load and int(load.group(2), 0) == STRING_VALUE_OFFSET:
                base = canonical_register(load.group(1))
                return self.aliases.get(base, base)
        return None


class RegExpCalls(object):
    """
    Recognizes stub calls that create or run a known regular expression.
    """

    def __init__(self, context):
        """
        Hold the program's tables.

        Args:
            context (ProgramContext): The program's tables.
        """
        self.context = context
        self.table = RegExpTable(context.image, context.text)
        self.shapes = {}

    def shape(self, offset):
        """
        Follow a stub entry through its thunks.

        Args:
            offset (int): Code offset of the entry.

        Returns:
            EntryShape: The shape, cached per entry.
        """
        if offset in self.shapes:
            return self.shapes[offset]
        code = self.context.code
        values = {}
        aliases = {}
        body = []
        start = offset
        hops = 0
        while start is not None and 0 <= start < len(code):
            jumped = None
            for instruction in decode_range(code, start, min(len(code), start + WINDOW), start):
                text = instruction.text()
                jump = JUMP.match(text)
                if jump and not body:
                    jumped = int(jump.group(1), 16)
                    break
                if not body and self.thunk_step(text, values, aliases):
                    continue
                body.append(text)
                if len(body) >= BODY_LIMIT:
                    break
                self.copy_step(text, values, aliases)
            hops += 1
            start = jumped if jumped is not None and hops <= THUNK_HOPS else None
        result = EntryShape(values, aliases, body)
        self.shapes[offset] = result
        return result

    def thunk_step(self, text, values, aliases):
        """
        Apply one thunk instruction that sets a register to a constant.

        Args:
            text (str): Instruction text.
            values (dict): Constants so far, updated in place.
            aliases (dict): Copies so far, updated in place.

        Returns:
            bool: True when the instruction was a constant load.
        """
        load = SET_IMMEDIATE.match(text)
        if load:
            register = canonical_register(load.group(1))
            values[register] = int(load.group(2), 0)
            aliases.pop(register, None)
            return True
        clear = CLEAR.match(text)
        if clear and clear.group(1) == clear.group(2):
            register = canonical_register(clear.group(1))
            values[register] = 0
            aliases.pop(register, None)
            return True
        return False

    def copy_step(self, text, values, aliases):
        """
        Track a register copy in the body.

        Args:
            text (str): Instruction text.
            values (dict): Constants so far, updated in place.
            aliases (dict): Copies so far, updated in place.
        """
        copy = COPY.match(text)
        if not copy:
            return
        destination = canonical_register(copy.group(1))
        source = canonical_register(copy.group(2))
        aliases[destination] = aliases.get(source, source)
        values.pop(destination, None)

    def expression(self, offset, state, as_value):
        """
        JavaScript for a call into shared code, when it handles a known regular expression.

        Args:
            offset (int): Code offset called.
            state (MachineState): State before the call.
            as_value (callable): Turns a register value into a node.

        Returns:
            Node: The expression, or None when the call is not one, or its
                record number is not a known constant.
        """
        if not self.table.count:
            return None
        info = self.context.stubs.describe(offset)
        operations = info.operations
        shape = self.shape(offset)
        if operations == (NEW_OPERATION,):
            flags = shape.values.get(NEW_FLAGS_REGISTER, state.get(NEW_FLAGS_REGISTER))
            text = self.table.literal(state.get(LITERAL_REGISTER), flags)
            return Raw(text, pure=True) if text else None
        entry = shape.values.get(ENTRY_REGISTER)
        if isinstance(entry, int) and self.context.stubs.runtime_entry(entry // ENTRY_SIZE) == SHARED_OPERATION:
            record = shape.values.get(RECORD_REGISTER, state.get(RECORD_REGISTER))
            text = self.table.literal(record, shape.values.get(SHARED_FLAGS_REGISTER))
            return Raw(text, pure=True) if text else None
        receiver = method_of(operations, RECEIVER_METHODS)
        subject_method = method_of(operations, SUBJECT_METHODS)
        if receiver is None and subject_method is None:
            return None
        if not shape.indexes_records():
            return None
        register = shape.subject_register()
        if register is None:
            return None
        text = self.table.literal(state.get(RECORD_REGISTER))
        value = state.get(register)
        if text is None or value is None:
            return None
        literal = Raw(text, pure=True)
        subject = as_value(value)
        if receiver is not None:
            return Call(Member(literal, receiver), [subject])
        return Call(Member(subject, subject_method), [literal])


def flag_letters(flags):
    """
    Letters of a raw flag set, in the order JavaScript prints them.

    Args:
        flags (int): Raw flags: bit 0 `d`, 1 `g`, 2 `i`, 3 `m`, 4 `s`, 5 `u`, 6 `v`, 7 `y`.

    Returns:
        str: The letters.
    """
    flags &= FLAG_MASK
    return ''.join(letter for bit, letter in FLAG_LETTERS if flags >> bit & 1)


def escape_pattern(pattern):
    """
    Make a pattern safe to print between slashes.

    Args:
        pattern (str): Pattern source.

    Returns:
        str: The source with bare slashes and line breaks escaped.
    """
    if not pattern:
        return '(?:)'
    out = []
    escaped = False
    in_class = False
    for character in pattern:
        if escaped:
            out.append(LINE_BREAKS.get(character, character))
            escaped = False
            continue
        if character == '\\':
            out.append(character)
            escaped = True
            continue
        if character == '[':
            in_class = True
        elif character == ']':
            in_class = False
        elif character == '/' and not in_class:
            out.append('\\/')
            continue
        out.append(LINE_BREAKS.get(character, character))
    return ''.join(out)


def method_of(operations, table):
    """
    The JavaScript method an answer operation stands for.

    Args:
        operations (tuple): Operations the stub reaches.
        table (tuple): (operation, method) pairs.

    Returns:
        str: The method, or None.
    """
    for operation, method in table:
        if operation in operations:
            return method
    return None
