"""
Recognizers that name what an AArch64 shared stub body does, from its first instructions.

Each recognizer reads the window of instructions that a body starts with and
answers with a `LeafSemantics` of the kind the x86-64 classifier gives the same
engine generator, so one set of meanings serves both. The generators live under
`Source/JavaScriptCore/aot/stubs` of oven-sh/WebKit at commit
d5aeaf8c9da331994dff962d76f65a3e219e725b:

* string_constant: `returnStringConstant` in AOTStubsConstants.cpp loads the
  cell number from the string cells, `add x17, x26, #cells` and
  `ldr w16, [x17, xN, lsl #2]`, and returns `x25 + 8 * cell`;
* value_is_truthy and to_boolean: `generateTruthiness` in AOTStubsValues.cpp
  compares with undefined, `cmp x0, #0xa`, and reads the low bit;
* get_by_id: `generateReadSlotExit` in AOTStubsPropertyReadHandlers.cpp reads
  the site's answer index `ldrh w14, [x26, x9]` for the object in x2;
* put_by_id: a write that checks the object in x0 for being a cell, finds the
  slot from the identifier number in x9 and stores the value into the object;
* call_function: the call families of AOTStubsCalls.cpp check the callee in
  x10 and load its entry word `ldur x11, [x10, #8]` with the count in w9;
* call_method: a read at a site on the receiver in x8 that ends in a call;
* new_closure: `generateNewClosure` and `generateNewSlimClosure` in
  AOTStubsClosures.cpp, whose request is in x9; the slim form loads
  `slimClosureHeaders` and the full form shifts the request by 32;
* allocate_object: the bump allocation `ldp x0, x13, [x12, #0x18]` of
  AOTStubsAllocation.cpp;
* new_closure in place: the slim closure fill of a cell the caller allocated,
  often on its own stack, from the closure word the request in x9 indexes;
* throw_value: the thrown value stored into the instance and a branch to the
  listed `HandleException`;
* box_number: the boxing of d0, an int32 when exact and else the double less
  the number tag;
* throw_at_site: `dumpRegistersAndThrow` in AOTStubsOperations.cpp, whose
  entries put the site number in x16 and branch to the common body;
* stack_check: a compare of sp with the stack limit of the instance;
* get_length, get_by_val and put_by_val: the array fast paths that read the
  length word in front of the butterfly or index it by x1.
"""

from ...arm64 import Immediate, Memory, Register, Shift
from ..leaf_stubs_kinds import LeafSemantics
from .conventions import (
    CAGE_REGISTER,
    CALLEE_REGISTER,
    IMMEDIATE_REGISTER,
    INSTANCE_REGISTER,
    NOT_CELL_MASK_REGISTER,
    NUMBER_TAG_REGISTER,
    RESULT_REGISTER,
    THIS_REGISTER,
    THROW_WORD_REGISTER,
)
from .state import canonical

UNDEFINED_BOUNDARY = 0xA
SCRATCH_BASES = ('x26', 'x14', 'x15', 'x16', 'x17', 'sp')
SITE_WINDOW = 6
CORE_WINDOW = 8
PUT_WINDOW = 40
BOX_WINDOW = 12
EXCEPTION_HANDLER = 'HandleException'
ALLOCATION_RESULT_OFFSET = 0x18
ALLOCATION_SHIFT = 32


def register_of(operand):
    """
    The tracked name of a register operand.

    Args:
        operand (object): An operand.

    Returns:
        str: The canonical name, or None for other operands.
    """
    return canonical(operand.name) if isinstance(operand, Register) else None


def immediate_of(instruction):
    """
    Value of an instruction's immediate, with its `lsl` shift applied.

    Args:
        instruction (Instruction): The instruction.

    Returns:
        int: The value, or None when it has no immediate.
    """
    value = None
    shift = 0
    for operand in instruction.operands:
        if isinstance(operand, Immediate):
            value = operand.value
        elif isinstance(operand, Shift) and operand.kind == 'lsl':
            shift = operand.amount
    return value << shift if value is not None else None


def is_cell_test(instruction):
    """
    The register a `tst xN, x28` checks for being a cell.

    Args:
        instruction (Instruction): The instruction.

    Returns:
        str: The register, or None.
    """
    operands = instruction.operands
    if instruction.mnemonic == 'tst' and len(operands) == 2 and register_of(operands[1]) == NOT_CELL_MASK_REGISTER:
        return register_of(operands[0])
    return None


def path_to_end(window, start=0):
    """
    The instructions from an index to the first `ret` or `b` of a window.

    Args:
        window (list): Decoded instructions.
        start (int): First index.

    Returns:
        tuple: (instructions up to and including the end, the ending instruction or None).
    """
    for index in range(start, len(window)):
        if window[index].mnemonic in ('ret', 'b', 'udf', '(bad)'):
            return window[start:index + 1], window[index]
    return window[start:], None


def string_constant(leaves, window):
    """
    Recognize a string constant: a cell number from the string cells, made a cell reference.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `string_constant`, or None.
    """
    if len(window) < 5 or window[0].mnemonic != 'add' or register_of(window[0].operands[1]) != INSTANCE_REGISTER:
        return None
    if immediate_of(window[0]) != leaves.string_cells_offset:
        return None
    table = register_of(window[0].operands[0])
    load = window[1]
    source = load.operands[-1] if load.operands else None
    if load.mnemonic != 'ldr' or not isinstance(source, Memory) or canonical(source.base) != table or source.index is None:
        return None
    cell = register_of(load.operands[0])
    for index in range(2, min(len(window) - 1, 5)):
        made = window[index]
        if made.mnemonic == 'add' and len(made.operands) >= 3 and register_of(made.operands[1]) == CAGE_REGISTER and register_of(made.operands[2]) == cell:
            if window[index + 1].mnemonic != 'ret':
                return None
            return LeafSemantics('string_constant', {'number': canonical(source.index)}, register_of(made.operands[0]), {'table': 'stringCells'})
    return None


def truthiness(leaves, window):
    """
    Recognize a truthiness test or a conversion to a boolean.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `value_is_truthy` with the flags as result, or `to_boolean`, or None.
    """
    if len(window) < 4 or window[0].mnemonic != 'cmp' or not window[1].mnemonic.startswith('b.'):
        return None
    if immediate_of(window[0]) != UNDEFINED_BOUNDARY:
        return None
    value = register_of(window[0].operands[0])
    third = window[2]
    if third.mnemonic == 'tst' and register_of(third.operands[0]) == value and window[3].mnemonic == 'ret':
        return LeafSemantics('value_is_truthy', {'value': value}, 'flags', {})
    if third.mnemonic == 'and' and register_of(third.operands[1]) == value and window[3].mnemonic == 'ret':
        return LeafSemantics('to_boolean', {'value': value}, register_of(third.operands[0]), {})
    return None


def site_read(leaves, window):
    """
    Recognize a read at a site, as a property read or as a method call.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `get_by_id` or `call_method`, or None.
    """
    found = None
    for index, instruction in enumerate(window[:SITE_WINDOW]):
        source = instruction.operands[-1] if instruction.operands else None
        if instruction.mnemonic == 'ldrh' and isinstance(source, Memory) and source.base == INSTANCE_REGISTER and source.index is not None and canonical(source.index) == IMMEDIATE_REGISTER:
            found = index
            break
    if found is None:
        return None
    subject = is_cell_test(window[0])
    if subject is None:
        for instruction in window[found + 1:found + 6]:
            source = instruction.operands[-1] if instruction.operands else None
            if instruction.mnemonic.startswith('ld') and isinstance(source, Memory) and source.index is None and canonical(source.base) not in SCRATCH_BASES:
                subject = canonical(source.base)
                break
    if subject is None:
        return None
    path, end = path_to_end(window, found)
    if end is None:
        return None
    if end.mnemonic == 'ret':
        result = 'x0'
        for instruction in reversed(path[:-1]):
            if instruction.mnemonic in ('cbz', 'cbnz'):
                continue
            if instruction.mnemonic.startswith('ld') and instruction.operands and isinstance(instruction.operands[0], Register):
                result = register_of(instruction.operands[0])
            break
        return LeafSemantics('get_by_id', {'object': subject, 'site': IMMEDIATE_REGISTER}, result, {})
    if end.mnemonic == 'b' and end.target is not None:
        call = leaves.resolve(end.target, 1)
        if call is not None and call.kind == 'call_function':
            details = dict(call.details)
            return LeafSemantics('call_method', {'object': subject, 'site': IMMEDIATE_REGISTER}, 'x0', details)
    return None


def call_core(leaves, window):
    """
    Count of a call dispatch core: the callee's entry word is loaded and w9 gets the count.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): Instructions at the core.

    Returns:
        int: The argument count, or None when the window is no call core.
    """
    if not window or window[0].mnemonic != 'ldur':
        return None
    source = window[0].operands[-1]
    if not isinstance(source, Memory) or canonical(source.base) != CALLEE_REGISTER or source.displacement != 8:
        return None
    for instruction in window[1:CORE_WINDOW]:
        if instruction.mnemonic == 'mov' and len(instruction.operands) == 2 and register_of(instruction.operands[0]) == 'x9' and isinstance(instruction.operands[1], Immediate):
            return instruction.operands[1].value
    return None


def call_function(leaves, window):
    """
    Recognize a call of the function in x10 with the receiver in x8.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `call_function` with the count in its details, or None.
    """
    count = call_core(leaves, window)
    if count is None and len(window) >= 2 and is_cell_test(window[0]) == CALLEE_REGISTER and window[1].mnemonic == 'b.eq' and window[1].target is not None:
        count = call_core(leaves, leaves.window(window[1].target, CORE_WINDOW))
    if count is None:
        return None
    return LeafSemantics('call_function', {'callee': CALLEE_REGISTER, 'this': THIS_REGISTER}, 'x0', {'count': count})


def allocation(leaves, window):
    """
    Recognize an allocation: a closure from its request, or an object.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `new_closure` or `allocate_object`, or None.
    """
    path, end = path_to_end(window)
    if end is None or end.mnemonic != 'ret':
        return None
    result = None
    closure = False
    for instruction in path:
        operands = instruction.operands
        source = operands[-1] if operands else None
        if instruction.mnemonic == 'ldp' and isinstance(source, Memory) and source.displacement == ALLOCATION_RESULT_OFFSET and result is None:
            result = register_of(operands[0])
        if instruction.mnemonic.startswith('ld') and isinstance(source, Memory) and source.base == INSTANCE_REGISTER and source.index is None and leaves.is_slim_closure_header(source.displacement):
            closure = True
        if instruction.mnemonic == 'lsr' and len(operands) == 3 and register_of(operands[1]) == IMMEDIATE_REGISTER and immediate_of(instruction) == ALLOCATION_SHIFT:
            closure = True
    if result is None:
        return None
    if closure:
        return LeafSemantics('new_closure', {'table_index': IMMEDIATE_REGISTER}, result, {})
    return LeafSemantics('allocate_object', {}, result, {})


def throw_at_site(leaves, window):
    """
    Recognize an entry that puts a site number in x16 and branches to the throwing body.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `throw_at_site` with the site number, or None.
    """
    value = 0
    for instruction in window[:3]:
        operands = instruction.operands
        if instruction.mnemonic in ('mov', 'movk') and operands and register_of(operands[0]) == THROW_WORD_REGISTER:
            shift = operands[2].amount if len(operands) > 2 and isinstance(operands[2], Shift) else 0
            if instruction.mnemonic == 'mov':
                value = operands[1].value & ((1 << 64) - 1) if isinstance(operands[1], Immediate) else 0
            else:
                value = (value & ~(0xFFFF << shift)) | (operands[1].value << shift)
            continue
        if instruction.mnemonic == 'b' and instruction.target is not None:
            operations = leaves.stub_map.describe(leaves.stub_map.canonical(instruction.target)).operations
            if 'ThrowAtSite' in operations:
                return LeafSemantics('throw_at_site', {}, None, {'site': value, 'operation': 'ThrowAtSite'})
        return None
    return None


def stack_check(leaves, window):
    """
    Recognize a stack check: the stack limit loaded from the instance and compared with sp.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `stack_check`, or None.
    """
    if len(window) < 2:
        return None
    source = window[0].operands[-1] if window[0].operands else None
    if not window[0].mnemonic.startswith('ld') or not isinstance(source, Memory) or source.base != INSTANCE_REGISTER:
        return None
    compare = window[1]
    if compare.mnemonic == 'cmp' and register_of(compare.operands[0]) == 'sp' and register_of(compare.operands[1]) == register_of(window[0].operands[0]):
        return LeafSemantics('stack_check', {}, None, {})
    return None


def array_access(leaves, window):
    """
    Recognize the array fast paths: the length, an indexed read and an indexed write.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `get_length`, `get_by_val` or `put_by_val`, or None.
    """
    subject = is_cell_test(window[0]) if window else None
    if subject is None:
        return None
    path, end = path_to_end(window)
    if end is None or end.mnemonic != 'ret' or len(path) < 3:
        return None
    last = path[-2]
    if last.mnemonic == 'orr' and len(last.operands) == 3 and register_of(last.operands[2]) == NUMBER_TAG_REGISTER:
        before = path[-3]
        source = before.operands[-1] if before.operands else None
        if before.mnemonic.startswith('ld') and isinstance(source, Memory) and source.displacement == -8:
            return LeafSemantics('get_length', {'object': subject}, register_of(last.operands[0]), {})
    for instruction in path:
        source = instruction.operands[-1] if instruction.operands else None
        if not isinstance(source, Memory) or source.index is None or canonical(source.index) != 'x1' or source.shift != 3:
            continue
        if instruction.mnemonic == 'ldr' and subject == 'x0':
            return LeafSemantics('get_by_val', {'object': subject, 'key': 'x1'}, 'x0', {})
        if instruction.mnemonic == 'str' and subject == 'x0':
            return LeafSemantics('put_by_val', {'object': subject, 'key': 'x1', 'value': register_of(instruction.operands[0])}, None, {})
    return None


def put_by_id(leaves, window):
    """
    Recognize a property write: the object checked for being a cell, its
    property found from the identifier in x9, and a value stored into a slot
    of the object.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `put_by_id` with the object, value and identifier registers, or None.
    """
    if not window:
        return None
    subject = is_cell_test(window[0])
    if subject is None:
        return None
    uses_identifier = False
    for instruction in window[1:PUT_WINDOW]:
        operands = instruction.operands
        if not uses_identifier and instruction.mnemonic in ('add', 'lsl', 'eor') and any(register_of(operand) == IMMEDIATE_REGISTER for operand in operands[1:]):
            uses_identifier = True
        if instruction.mnemonic in ('ldrh', 'ldurh') and operands and isinstance(operands[-1], Memory) and operands[-1].base == INSTANCE_REGISTER:
            return None
        if uses_identifier and instruction.mnemonic in ('str', 'stur') and len(operands) == 2 and isinstance(operands[1], Memory):
            memory = operands[1]
            value = register_of(operands[0])
            if canonical(memory.base) == subject and value not in (subject, None) and value != IMMEDIATE_REGISTER:
                return LeafSemantics('put_by_id', {'object': subject, 'value': value, 'identifier': IMMEDIATE_REGISTER}, None, {})
    return None


def closure_init(leaves, window):
    """
    Recognize the filling of a slim closure in a cell the caller allocated: the
    closure word indexed by the request in x9 and the slim closure header
    stored into the cell in x0.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `new_closure` with the request in x9, or None.
    """
    if len(window) < 3:
        return None
    first, second, third = window[:3]
    source = first.operands[-1] if first.operands else None
    if first.mnemonic != 'ldr' or not isinstance(source, Memory) or source.base != INSTANCE_REGISTER or source.index is not None:
        return None
    table = register_of(first.operands[0])
    indexed = second.operands[-1] if second.operands else None
    if second.mnemonic != 'ldr' or not isinstance(indexed, Memory) or canonical(indexed.base) != table or indexed.index is None or canonical(indexed.index) != IMMEDIATE_REGISTER:
        return None
    header = third.operands[-1] if third.operands else None
    if third.mnemonic not in ('ldr', 'ldur') or not isinstance(header, Memory) or header.base != INSTANCE_REGISTER or not leaves.is_slim_closure_header(header.displacement):
        return None
    return LeafSemantics('new_closure', {'table_index': IMMEDIATE_REGISTER}, RESULT_REGISTER, {'form': 'slim', 'in_place': True})


def throw_value(leaves, window):
    """
    Recognize a throw of a value: the value stored into the instance's
    exception word and a branch to the listed exception handler.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `throw_value` with the thrown register, or None.
    """
    if len(window) < 2:
        return None
    store, branch = window[:2]
    target = store.operands[-1] if store.operands else None
    if store.mnemonic != 'str' or not isinstance(target, Memory) or target.base != INSTANCE_REGISTER or target.index is not None:
        return None
    if branch.mnemonic != 'b' or branch.target is None:
        return None
    name = leaves.stub_map.listed.get(leaves.stub_map.canonical(branch.target), '')
    if not name.startswith(EXCEPTION_HANDLER):
        return None
    return LeafSemantics('throw_value', {'value': register_of(store.operands[0])}, None, {})


def box_number(leaves, window):
    """
    Recognize the boxing of a double in d0: an int32 when it converts exactly,
    else the double's bits less the number tag, returned in x10.

    Args:
        leaves (Arm64Leaves): The classifier.
        window (list): The body's first instructions.

    Returns:
        LeafSemantics|None: Kind `box_number` with the double as input, or None.
    """
    if len(window) < 3 or window[0].mnemonic != 'fcvtns' or window[1].mnemonic != 'scvtf' or window[2].mnemonic != 'fcmp':
        return None
    value = register_of(window[0].operands[1])
    for instruction in window[3:BOX_WINDOW]:
        if instruction.mnemonic == 'ret':
            break
        if instruction.mnemonic == 'add' and len(instruction.operands) >= 3 and register_of(instruction.operands[1]) == NUMBER_TAG_REGISTER:
            return LeafSemantics('box_number', {'value': value}, register_of(instruction.operands[0]), {})
    return None


STRUCTURAL = (
    string_constant,
    closure_init,
    throw_value,
    box_number,
    truthiness,
    site_read,
    put_by_id,
    call_function,
    throw_at_site,
    stack_check,
    allocation,
    array_access,
)
