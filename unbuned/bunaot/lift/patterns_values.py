"""
Boxed JavaScript values, shape words and field accesses of compiled code.

The value encoding is the one the engine uses on x86-64: a cell is a pointer,
null, false, true and undefined are the small tags 2, 6, 7 and 10, an int32
carries the tag 0xfffe in its top sixteen bits, and a double is stored with
2^49 added to its bits. A shape word is the negated shape number, and the
shape of an object sits at offset 12 of its cell, as `object/AOTCellFormat.h`
lays it out. Field access follows the layout of `ObjectTable`: inline fields
start at offset 16 and out-of-line fields live in an extension that the cell
reaches through a 32-bit reference.
"""

import struct

from ..x86 import Immediate, Memory, Register
from .patterns_types import FieldAccess, JsConstant, canonical_register

MASK64 = (1 << 64) - 1
MASK32 = (1 << 32) - 1
NUMBER_TAG = 0xFFFE000000000000
OTHER_TAG = 0x2
NOT_CELL_MASK = NUMBER_TAG | OTHER_TAG
DOUBLE_ENCODE_OFFSET = 1 << 49
VALUE_NULL = 2
VALUE_FALSE = 6
VALUE_TRUE = 7
VALUE_UNDEFINED = 10
SHAPE_UNMARKED_BIT = 1 << 23
OFFSET_OF_SHAPE_WORD = 12
OFFSET_OF_FIRST_FIELD = 16
OFFSET_OF_CELL_STATE = 7
OFFSET_OF_CLOSURE_CAPTURES = 40
OFFSET_OF_SLIM_CLOSURE_CAPTURES = 16
BOXED_SMALL_CONSTANTS = {
    VALUE_NULL: ('null', None),
    VALUE_FALSE: ('false', False),
    VALUE_TRUE: ('true', True),
    VALUE_UNDEFINED: ('undefined', None),
}
INT32_TAG_SHIFT = 48
INT32_TAG = 0xFFFE


def signed_of(value, width):
    """
    Read an unsigned value of a width as a two's complement integer.

    Args:
        value (int): The value, reduced to the width first.
        width (int): Width in bits.

    Returns:
        int: The signed interpretation.
    """
    value &= (1 << width) - 1
    if value >> (width - 1):
        return value - (1 << width)
    return value


def shape_of_word(immediate, width=32):
    """
    Find the shape number that a shape word immediate names.

    A shape word is `-shape`, and the mark bit 23 may be cleared in a word compared against a marked object, so the bit is set before negating.

    Args:
        immediate (int): The immediate as the instruction carries it.
        width (int): Width of the compared word in bits.

    Returns:
        int: The shape number, which is the negated unmarked word modulo 2**width.
    """
    unmarked = (immediate | SHAPE_UNMARKED_BIT) & ((1 << width) - 1)
    return (-unmarked) & ((1 << width) - 1)


def classify_value(value):
    """
    Map a 64-bit integer to the JavaScript value that its boxed encoding holds.

    Args:
        value (int): The integer loaded into a register, negative values read as 64-bit two's complement.

    Returns:
        JsConstant: The kind (null, false, true, undefined, int32, double or raw) and the value it holds.
    """
    word = value & MASK64
    if word in BOXED_SMALL_CONSTANTS:
        kind, boxed = BOXED_SMALL_CONSTANTS[word]
        return JsConstant(kind, boxed)
    if word >> INT32_TAG_SHIFT == INT32_TAG:
        return JsConstant('int32', signed_of(word, 32))
    if DOUBLE_ENCODE_OFFSET <= word < NUMBER_TAG:
        bits = word - DOUBLE_ENCODE_OFFSET
        return JsConstant('double', struct.unpack('<d', struct.pack('<Q', bits))[0])
    return JsConstant('raw', value)


def classify_constant(value):
    """
    Classify an integer loaded into a register as a boxed JavaScript value or a raw integer.

    The small tags 2, 6, 7 and 10 are also small integers, so the caller must know that the register holds a boxed value before it reads them as null, false, true or undefined.

    Args:
        value (int|None): The integer loaded into a register.

    Returns:
        JsConstant|None: The classified value, or None when no integer is given.
    """
    if not isinstance(value, int):
        return None
    return classify_value(value)


def is_object_memory(operand, base):
    """
    Test whether a memory operand is a plain `[base + disp]` with no index.

    Args:
        operand (object): Any decoded operand.
        base (str): Canonical 64-bit name of the register that must be the base.

    Returns:
        bool: True for a memory operand whose base is `base` and that has no index.
    """
    return (
        isinstance(operand, Memory)
        and operand.index is None
        and canonical_register(operand.base) == base
    )


def canonical_of(operand):
    """
    Give the canonical 64-bit name of a register operand.

    Args:
        operand (object): Any decoded operand.

    Returns:
        str|None: The canonical name, or None for an operand that is not a register.
    """
    if isinstance(operand, Register):
        return canonical_register(operand.name)
    return None


def writes_register(instruction, register):
    """
    Test whether an instruction writes a register, judged by its destination operand.

    Args:
        instruction (Instruction): The decoded instruction.
        register (str): Canonical 64-bit name of the register.

    Returns:
        bool: True when the first operand is that register and the mnemonic is not a compare or a test.
    """
    if not instruction.operands or instruction.base_mnemonic in ('cmp', 'test', 'bt'):
        return False
    return canonical_of(instruction.operands[0]) == register


def shape_guard_on(instructions, start, register, shape_limit):
    """
    Find the nearest shape guard on a register, walking back from an index.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        start (int): Index of the access; the walk begins just before it.
        register (str): Canonical 64-bit name of the object register.
        shape_limit (int): Number of shapes the image has, the largest valid shape number.

    Returns:
        int|None: The shape number of the guard, or None when no guard on the register comes first.
    """
    position = start - 1
    lowest = max(0, start - 24)
    while position >= lowest:
        instruction = instructions[position]
        if instruction.base_mnemonic == 'cmp' and len(instruction.operands) == 2:
            left, right = instruction.operands
            if (
                isinstance(left, Memory)
                and left.size == 4
                and left.displacement == OFFSET_OF_SHAPE_WORD
                and is_object_memory(left, register)
                and isinstance(right, Immediate)
            ):
                shape = shape_of_word(right.value)
                return shape if 1 <= shape <= shape_limit else None
        if writes_register(instruction, register):
            return None
        position -= 1
    return None


def writer_before(instructions, start, register):
    """
    Find the nearest instruction before an index that writes a register.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        start (int): Index the walk begins just before.
        register (str): Canonical 64-bit name of the register.

    Returns:
        int|None: The index of the writer, or None when none lies within the window.
    """
    position = start - 1
    lowest = max(0, start - 24)
    while position >= lowest:
        if writes_register(instructions[position], register):
            return position
        position -= 1
    return None


def owner_of_extension(instructions, start, register):
    """
    Find the object that an extension pointer belongs to, and that object's shape.

    An extension pointer is `lea reg, [r14 + index*8 + k]`, where the index holds the 32-bit extension reference that the object carries in a hidden word, so the owner is the base of the load that fetched the index.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        start (int): Index of the access through the extension pointer.
        register (str): Canonical 64-bit name of the extension pointer.

    Returns:
        tuple|None: (owner register, shape number) or None when the pointer is not an extension of a guarded object.
    """
    lea_index = writer_before(instructions, start, register)
    if lea_index is None:
        return None
    lea = instructions[lea_index]
    if lea.base_mnemonic != 'lea' or len(lea.operands) != 2:
        return None
    source = lea.operands[1]
    if not isinstance(source, Memory) or canonical_register(source.base) != 'r14' or source.index is None:
        return None
    index_register = canonical_register(source.index)
    load_index = writer_before(instructions, lea_index, index_register)
    if load_index is None:
        return None
    load = instructions[load_index]
    if load.base_mnemonic not in ('mov', 'movzx') or len(load.operands) != 2:
        return None
    loaded = load.operands[1]
    if not isinstance(loaded, Memory) or loaded.index is not None or loaded.base in (None, 'r13', 'rip', 'rsp', 'rbp', 'r14'):
        return None
    owner = canonical_register(loaded.base)
    return owner, load_index


def memory_access_of(instruction):
    """
    Find the memory operand of a load or a store that reaches an object through a register.

    Args:
        instruction (Instruction): The decoded instruction.

    Returns:
        tuple: (the memory operand, True for a store, the other operand or None) or None when no such operand exists.
    """
    if instruction.base_mnemonic in ('lea', 'call', 'jmp') or instruction.is_jump or instruction.is_call:
        return None
    operands = instruction.operands
    if not operands:
        return None
    first = operands[0]
    if isinstance(first, Memory) and first.base not in (None, 'r13', 'rip', 'rsp', 'rbp', 'r14'):
        other = operands[1] if len(operands) > 1 else None
        return first, instruction.base_mnemonic == 'mov', other
    for operand in operands[1:]:
        if isinstance(operand, Memory) and operand.base not in (None, 'r13', 'rip', 'rsp', 'rbp', 'r14'):
            return operand, False, first
    return None


def resolve_shape(instructions, index, register, shape_limit):
    """
    Find the shape of the object that a register reaches, inline or through an extension.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        index (int): Index of the access.
        register (str): Canonical 64-bit name of the register the access goes through.
        shape_limit (int): Number of shapes the image has.

    Returns:
        tuple|None: (shape number, True for an extension field) or None when no shape guard resolves the register.
    """
    shape = shape_guard_on(instructions, index, register, shape_limit)
    if shape is not None:
        return shape, False
    owner = owner_of_extension(instructions, index, register)
    if owner is None:
        return None
    owner_register, load_index = owner
    shape = shape_guard_on(instructions, load_index, owner_register, shape_limit)
    if shape is None:
        return None
    return shape, True


def field_access(instructions, index, objects, shape_limit):
    """
    Resolve the property that a load or a store reaches, when a shape guard on its object precedes it.

    Inline fields sit at offsets from 16 on. Out-of-line fields are reached through an extension pointer, and their names come from the layout's out-of-line fields.

    Args:
        instructions (list): Decoded instructions of one function, in address order.
        index (int): Index of the load or the store.
        objects (ObjectTable|None): Object tables that name the fields of a shape, or None to leave names out.
        shape_limit (int): Number of shapes the image has.

    Returns:
        FieldAccess|None: The base register, shape, offset, property name, whether it stores, and the value register, or None.
    """
    found = memory_access_of(instructions[index])
    if found is None:
        return None
    operand, is_store, other = found
    register = canonical_register(operand.base)
    resolved = resolve_shape(instructions, index, register, shape_limit)
    if resolved is None:
        return None
    shape, out_of_line = resolved
    if not out_of_line and operand.displacement < OFFSET_OF_FIRST_FIELD:
        return None
    name = None
    if objects is not None:
        name = objects.field_name(shape, operand.displacement, out_of_line=out_of_line)
        if name is None and not out_of_line:
            name = objects.field_name(shape, operand.displacement, out_of_line=True)
    value_register = canonical_of(other)
    return FieldAccess(register, shape, operand.displacement, name, is_store, value_register)


def capture_index(displacement, form='auto'):
    """
    Give the capture index of a closure callee load at `[r8 + displacement]`.

    A full closure keeps its entry word at 32 and its captures from 40 on, and a slim closure keeps its captures from 16 on. The two forms overlap at displacements of 40 and above, so `form` chooses the reading: `auto` takes a slim capture below 40 and a full closure capture from 40 on.

    Args:
        displacement (int): The displacement of the memory operand.
        form (str): `auto`, `full` or `slim`.

    Returns:
        int|None: The capture index, or None for a displacement that is not a capture slot of the form.
    """
    if form == 'slim' or (form == 'auto' and displacement < OFFSET_OF_CLOSURE_CAPTURES):
        base = OFFSET_OF_SLIM_CLOSURE_CAPTURES
    else:
        base = OFFSET_OF_CLOSURE_CAPTURES
    if displacement < base or (displacement - base) % 8:
        return None
    return (displacement - base) // 8
