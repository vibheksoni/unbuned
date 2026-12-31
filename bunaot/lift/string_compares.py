"""
JavaScript meaning of the shared stubs that compare two values or a value with a string.

Three kinds of bodies compare: the strict equality of two values, the equality
of two strings held in their cells, and the equality of a value with a text
that the caller passes. The first two read their operands in the registers
their bodies start with. The third takes the subject in rax, or in r9 when
the entry is reached after the move into r9, and either the text packed into
r10 or the place of the text in the image in rdi. The first two answer in rax
and in the flags. The third answers in the flags alone, with the zero flag set
when the values are equal, and leaves rax as it was.

A body is recognized from its first instructions, which the engine writes in
a fixed order: `cmp rax, rsi` followed by `je` opens the strict equality,
`cmp r9, rdi` followed by `je` opens the equality of two strings, and the two
fiber loads open the body for distinct strings. A text body moves rax into r9
and tests the cell bit, or starts at that test, or starts at the load of the
fiber; its length is the immediate of the first `cmp dword ptr [fiber + 4], n`
of the body. Every other body is left to the generic form.
"""

import collections

from ..x86 import DecodeError, Immediate, Memory, Register, decode
from .ir import Binary, Literal
from .values import as_value

STRING_COMPARE_KINDS = frozenset(('string_equal', 'string_equals_literal'))
LITERAL_OPERATION = 'StringEqualsLiteralInRegister'
CHARACTERS_OPERATION = 'StringEqualsCharacters'
BODY_INSTRUCTIONS = 96
INSTANCE_REGISTERS = ('r13', 'r14', 'rbp', 'rsp', 'rip')
LENGTH_DISPLACEMENT = 4
FIBER_DISPLACEMENT = 8
NOT_CELL_MASK_DISPLACEMENT = 0x68
LITERAL_LENGTHS = range(1, 9)
CHARACTER_LENGTHS = range(9, 64)
SEVEN_CHARACTERS = 7
NARROW_LIMIT = 4
NARROW_WIDTH = 4
WIDE_WIDTH = 8
MASK64 = (1 << 64) - 1
MASK32 = (1 << 32) - 1
STUB_SCRATCH = ('rdi', 'rsi', 'rdx', 'rcx', 'r8', 'r9', 'r10', 'r11', 'r12')
OPERAND_REGISTERS = {
    'values': ('rax', 'rsi'),
    'strings': ('r9', 'rdi'),
    'distinct': ('r9', 'rdi'),
}
TEXT_SUBJECTS = {
    'cell': 'rax',
    'cell_r9': 'r9',
    'fiber_r9': 'r9',
}
FLAG_FORMS = frozenset(('literal', 'characters'))

Contract = collections.namedtuple('Contract', ['form', 'length', 'subject'])


def is_register(operand, names):
    """
    Whether an operand is one of the named registers.

    Args:
        operand (object): An operand of a decoded instruction.
        names (tuple): Register names that qualify.

    Returns:
        bool: True for a register operand with one of the names.
    """
    return isinstance(operand, Register) and operand.name in names


def is_field(operand, base, displacement, size):
    """
    Whether an operand is a field of the object a register points to.

    Args:
        operand (object): An operand of a decoded instruction.
        base (str): The base register of the field.
        displacement (int): Offset of the field from the base.
        size (int): Size of the field in bytes.

    Returns:
        bool: True for a memory operand with that base, offset and size.
    """
    return (
        isinstance(operand, Memory)
        and operand.base == base
        and not operand.index
        and operand.displacement == displacement
        and operand.size == size
    )


def is_length_field(operand):
    """
    Whether an operand is the 32-bit length of the string a register points to.

    Args:
        operand (object): An operand of a decoded instruction.

    Returns:
        bool: True for a dword memory operand at offset 4 from a register other than the instance.
    """
    return (
        isinstance(operand, Memory)
        and operand.base is not None
        and operand.base not in INSTANCE_REGISTERS
        and not operand.index
        and operand.displacement == LENGTH_DISPLACEMENT
        and operand.size == 4
    )


def read_instructions(code, offset, count):
    """
    Decode the instructions at the start of a stub body.

    Args:
        code (bytes): The image's code.
        offset (int): Code offset of the first instruction.
        count (int): Most instructions to decode.

    Returns:
        list: The instructions decoded in order, fewer when decoding stops early.
    """
    instructions = []
    for _ in range(count):
        try:
            instruction = decode(code, offset, offset)
        except (DecodeError, IndexError):
            break
        instructions.append(instruction)
        offset += instruction.size
    return instructions


def prologue_form(instructions):
    """
    Name the operand convention of a body by its first instructions.

    Args:
        instructions (list): The instructions at the start of the body, at least two.

    Returns:
        str|None: `values`, `strings`, `distinct`, `cell`, `cell_r9` or `fiber_r9`, or None for a body that is not recognized.
    """
    first, second = instructions[0], instructions[1]
    operands = first.operands
    if first.mnemonic == 'cmp' and len(operands) == 2 and second.mnemonic == 'je':
        if is_register(operands[0], ('rax',)) and is_register(operands[1], ('rsi',)):
            return 'values'
        if is_register(operands[0], ('r9',)) and is_register(operands[1], ('rdi',)):
            return 'strings'
    if first.mnemonic == 'mov' and len(operands) == 2 and second.mnemonic == 'mov' and len(second.operands) == 2:
        if is_register(operands[0], ('r12',)) and is_field(operands[1], 'r9', FIBER_DISPLACEMENT, 8):
            if is_register(second.operands[0], ('rcx',)) and is_field(second.operands[1], 'rdi', FIBER_DISPLACEMENT, 8):
                return 'distinct'
    if first.mnemonic == 'mov' and len(operands) == 2 and second.mnemonic == 'test' and len(second.operands) == 2:
        if is_register(operands[0], ('r9',)) and is_register(operands[1], ('rax',)):
            mask, subject = second.operands
            if is_field(mask, 'r13', NOT_CELL_MASK_DISPLACEMENT, 8) and is_register(subject, ('r9',)):
                return 'cell'
    if first.mnemonic == 'test' and len(first.operands) == 2:
        mask, subject = first.operands
        if is_field(mask, 'r13', NOT_CELL_MASK_DISPLACEMENT, 8) and is_register(subject, ('r9',)):
            return 'cell_r9'
    if first.mnemonic == 'mov' and len(operands) == 2:
        if is_register(operands[0], ('rdi', 'r12')) and is_field(operands[1], 'r9', FIBER_DISPLACEMENT, 8):
            return 'fiber_r9'
    return None


def body_length(instructions):
    """
    The length a text body compares its subject against.

    Args:
        instructions (list): The instructions at the start of the body.

    Returns:
        int|None: The immediate of the first `cmp dword ptr [fiber + 4], n`, or None when there is none.
    """
    for instruction in instructions:
        operands = instruction.operands
        if instruction.mnemonic != 'cmp' or len(operands) != 2:
            continue
        if is_length_field(operands[0]) and isinstance(operands[1], Immediate):
            return operands[1].value
    return None


def compares_with(instructions, names):
    """
    Whether a body compares a register with another operand.

    Args:
        instructions (list): The instructions at the start of the body.
        names (tuple): Register names that the comparison may use.

    Returns:
        bool: True when a `cmp` in the body has one of the names as an operand.
    """
    return any(
        instruction.mnemonic == 'cmp' and any(is_register(operand, names) for operand in instruction.operands)
        for instruction in instructions
    )


def loads_place_from_rdi(instructions):
    """
    Whether a body copies the place of the text, which the caller passes in rdi, into r10.

    Args:
        instructions (list): The instructions at the start of the body.

    Returns:
        bool: True for `mov r10d, edi` in the body.
    """
    return any(
        instruction.mnemonic == 'mov'
        and len(instruction.operands) == 2
        and is_register(instruction.operands[0], ('r10d',))
        and is_register(instruction.operands[1], ('edi',))
        for instruction in instructions
    )


def resolve_contract(code, offset, operation):
    """
    Work out the operand convention of a shared entry that compares.

    Args:
        code (bytes): The image's code.
        offset (int): Code offset of the entry.
        operation (str): The runtime operation the entry calls first, from its classification.

    Returns:
        Contract|None: The form, the length and the subject register of the comparison, or None when the entry is not recognized.
    """
    instructions = read_instructions(code, offset, BODY_INSTRUCTIONS)
    if len(instructions) < 2:
        return None
    form = prologue_form(instructions)
    if form in OPERAND_REGISTERS:
        return Contract(form, None, None)
    if form not in TEXT_SUBJECTS:
        return None
    subject = TEXT_SUBJECTS[form]
    length = body_length(instructions)
    if operation == LITERAL_OPERATION and length in LITERAL_LENGTHS and compares_with(instructions, ('r10', 'r10d')):
        return Contract('literal', length, subject)
    if operation == CHARACTERS_OPERATION and length in CHARACTER_LENGTHS and loads_place_from_rdi(instructions):
        return Contract('characters', length, subject)
    return None


def pack_text(text):
    """
    Pack a text the way the caller packs the text of a register comparison.

    Args:
        text (str): The characters, one byte each.

    Returns:
        int: The packed word; seven characters repeat their fourth character at byte four.
    """
    word = 0
    if len(text) == SEVEN_CHARACTERS:
        for index in range(4):
            word |= (ord(text[index]) << (8 * index)) | (ord(text[3 + index]) << (32 + 8 * index))
        return word
    for index, character in enumerate(text):
        word |= ord(character) << (8 * index)
    return word


def unpack_text(word, length):
    """
    Read the text that a packed register holds for a comparison of a given length.

    Args:
        word (int): The 64-bit value that the caller passes in the text register.
        length (int): Number of characters the comparison checks.

    Returns:
        str|None: The text, or None when the value is not exactly the packing of such a text.
    """
    data = (word & MASK64).to_bytes(8, 'little')
    if length == SEVEN_CHARACTERS:
        data = data[:4] + data[5:8]
    else:
        data = data[:length]
    text = data.decode('latin-1')
    width = NARROW_WIDTH if length <= NARROW_LIMIT else WIDE_WIDTH
    if pack_text(text) != word & ((1 << (8 * width)) - 1):
        return None
    return text


class StringCompares(object):
    """
    Builds the comparison expressions of the shared stubs that compare strings and values.
    """

    def __init__(self, context):
        """
        Keep the program tables the comparisons read.

        Args:
            context (ProgramContext): The program's tables.
        """
        self.context = context
        self.contracts = {}

    def call(self, meaning, offset, leaf, state, out, tail):
        """
        Interpret a call to a shared comparison stub.

        Args:
            meaning (LeafMeaning): The owner, which delivers the value of the call.
            offset (int): Code offset called.
            leaf (LeafSemantics): The classification of the entry.
            state (MachineState): State, updated in place.
            out (Block): Statements being emitted.
            tail (bool): Whether the call ends the path.

        Returns:
            tuple: (statement ending the path or None,) when the comparison is recognized, else None.
        """
        contract = self.contract(offset, leaf.details.get('operation'))
        if contract is None:
            return None
        expression = self.expression(contract, state)
        if expression is None:
            return None
        if contract.form in FLAG_FORMS:
            if tail:
                return None
            state.clobber(STUB_SCRATCH)
            state.flags = ('zero-condition', expression, None)
            return (None,)
        handled = meaning.produce(expression, 'rax', state, out, tail, clobbers=STUB_SCRATCH)
        if not tail:
            state.flags = ('test-condition', state.get('rax'), None)
        return handled

    def contract(self, offset, operation):
        """
        The comparison contract of an entry, found once and then cached.

        Args:
            offset (int): Code offset of the entry.
            operation (str): The runtime operation the entry calls first.

        Returns:
            Contract|None: The contract, or None for an entry that is not recognized.
        """
        key = (offset, operation)
        if key not in self.contracts:
            self.contracts[key] = resolve_contract(self.context.leaves.code, offset, operation)
        return self.contracts[key]

    def expression(self, contract, state):
        """
        The JavaScript comparison a recognized call performs, from the registers at the call.

        Args:
            contract (Contract): The comparison's contract.
            state (MachineState): State before the call.

        Returns:
            Node|None: The comparison, or None when the registers do not hold what the contract needs.
        """
        if contract.form in OPERAND_REGISTERS:
            left, right = OPERAND_REGISTERS[contract.form]
            return Binary('===', as_value(state.get(left)), as_value(state.get(right)))
        if contract.form == 'literal':
            word = state.get('r10')
            if not isinstance(word, int):
                return None
            text = unpack_text(word & MASK64, contract.length)
        else:
            place = state.get('rdi')
            if not isinstance(place, int):
                return None
            text = self.text_at(place & MASK32, contract.length)
        if text is None:
            return None
        return Binary('===', as_value(state.get(contract.subject)), Literal(text))

    def text_at(self, place, length):
        """
        Read the characters a comparison by characters finds at a place of the image text.

        Args:
            place (int): Offset of the characters in the image's text.
            length (int): Number of characters.

        Returns:
            str|None: The text, or None when the place lies outside the image's text.
        """
        data = bytes(self.context.text.text[place:place + length])
        if len(data) != length:
            return None
        return data.decode('latin-1')
