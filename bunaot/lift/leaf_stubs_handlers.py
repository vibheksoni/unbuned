"""
Instruction handlers of the symbolic walk, one per family of instructions.

Each handler takes the walker, the instruction, the path's state and the
operands, applies the instruction and returns True, or returns False when the
operand shapes are not the ones it models. `DATA_HANDLERS` maps moves, loads
of addresses, stack operations and exchanges to their handlers, and
`ARITHMETIC_HANDLERS` maps compares, logic, shifts and unary arithmetic. Any
instruction that no handler takes is recorded as an unknown result.
"""

from ..x86 import Memory, Register
from .leaf_stubs_values import STACK_REGISTER, combine, evaluate, immediate_value, is_imm, mask_of, signed_of

def operand_width(operands):
    """
    Give the size of an instruction from its first sized operand.

    Args:
        operands (tuple): The operands in Intel order.

    Returns:
        int: The size in bytes of the first register or memory operand, 8 when there is none.
    """
    for operand in operands:
        if isinstance(operand, (Register, Memory)) and operand.size:
            return operand.size
    return 8

def handle_move(walker, ins, state, operands):
    """
    Apply a plain move between a register or memory and a register or immediate.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The operands.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2:
        return False
    destination, source = operands
    width = operand_width(operands)
    value = walker.operand_value(source, state, width)
    store_or_write(walker, destination, value, state)
    return True

def store_or_write(walker, destination, value, state):
    """
    Put a value into a register or memory destination.

    Args:
        walker (Walker): The walker.
        destination (Register|Memory): Where the value goes.
        value (tuple): The value.
        state (State): The path's state, updated in place.
    """
    if isinstance(destination, Register):
        walker.write(destination, value, state)
    else:
        address = walker.address(destination, state)
        state.stores[(address, destination.size)] = value

def handle_extend(walker, ins, state, operands):
    """
    Apply movzx, movsx and movsxd.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The operands, destination first.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2 or not isinstance(operands[0], Register):
        return False
    destination, source = operands
    value = walker.operand_value(source, state, destination.size)
    kind = 'zx' if ins.base_mnemonic == 'movzx' else 'sx'
    if is_imm(value):
        size = source.size
        number = value[1] & mask_of(size)
        if kind == 'sx':
            number = signed_of(number, size) & (mask_of(destination.size))
        walker.write(destination, immediate_value(number), state)
    else:
        walker.write(destination, (kind, source.size, value), state)
    return True

def handle_lea(walker, ins, state, operands):
    """
    Apply lea, which takes an address and does not read memory.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The destination and the memory operand.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2 or not isinstance(operands[0], Register) or not isinstance(operands[1], Memory):
        return False
    address = walker.address(operands[1], state)
    walker.write(operands[0], address, state)
    return True

def handle_stack(walker, ins, state, operands):
    """
    Apply push and pop, which move the stack pointer by eight bytes.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The operand.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 1:
        return False
    stack = state.regs[STACK_REGISTER]
    if stack[0] != 'stack':
        state.regs[STACK_REGISTER] = ('unknown', 'rsp', 0)
        return True
    if ins.base_mnemonic == 'push':
        value = walker.operand_value(operands[0], state, 8)
        location = ('stack', stack[1] - 8)
        state.regs[STACK_REGISTER] = location
        state.stores[(location, 8)] = value
        return True
    value = state.stores.get((stack, 8), ('mem', stack, 8))
    state.regs[STACK_REGISTER] = ('stack', stack[1] + 8)
    if isinstance(operands[0], Register):
        walker.write(operands[0], value, state)
    return True

def handle_exchange(walker, ins, state, operands):
    """
    Apply xchg between two registers.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The two registers.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2 or not all(isinstance(operand, Register) for operand in operands):
        return False
    first, second = operands
    left = walker.read_register(first, state)
    right = walker.read_register(second, state)
    walker.write(first, right, state)
    walker.write(second, left, state)
    return True

def handle_conditional_move(walker, ins, state, operands):
    """
    Apply cmovcc, which moves only when its condition holds.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The destination and the source.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2 or not isinstance(operands[0], Register):
        return False
    condition = ins.base_mnemonic[3:]
    verdict = evaluate(condition, state.flags)
    source = walker.operand_value(operands[1], state, operands[0].size)
    if verdict is True:
        walker.write(operands[0], source, state)
    elif verdict is None:
        old = walker.read_register(operands[0], state)
        walker.write(operands[0], ('select', condition, old, source), state)
    return True

def handle_compare(walker, ins, state, operands):
    """
    Apply cmp and test, which set flags without writing a result.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The two operands.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2:
        return False
    width = operand_width(operands)
    left = walker.operand_value(operands[0], state, width)
    right = walker.operand_value(operands[1], state, width)
    kind = 'cmp' if ins.base_mnemonic == 'cmp' else 'test'
    state.flags = (kind, left, right, width)
    return True

def handle_binary(walker, ins, state, operands):
    """
    Apply two-operand arithmetic and logic, writing the destination and setting flags.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The destination and the source.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2:
        return False
    destination, source = operands
    width = operand_width(operands)
    name = ins.base_mnemonic
    if name == 'xor' and isinstance(destination, Register) and isinstance(source, Register) and destination.name == source.name:
        result = immediate_value(0)
        walker.write(destination, result, state)
        state.flags = ('test', result, result, width)
        return True
    left = walker.operand_value(destination, state, width)
    right = walker.operand_value(source, state, width)
    result = combine(name, left, right, width)
    if name in ('and', 'or', 'xor'):
        state.flags = ('test', result, result, width)
    elif name == 'sub':
        state.flags = ('cmp', left, right, width)
    else:
        state.flags = ('result', result, width)
    store_or_write(walker, destination, result, state)
    return True

def handle_unary(walker, ins, state, operands):
    """
    Apply neg, not, inc and dec.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The single operand.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 1 or not isinstance(operands[0], Register):
        return False
    operand = operands[0]
    name = ins.base_mnemonic
    value = walker.read_register(operand, state)
    if is_imm(value):
        mask = mask_of(operand.size)
        number = value[1]
        result = {'neg': -number, 'not': ~number, 'inc': number + 1, 'dec': number - 1}[name] & mask
        walker.write(operand, immediate_value(result), state)
    else:
        walker.write(operand, ('op', name, value, ('imm', 0), operand.size), state)
    state.flags = ('result', ('unknown', name, ins.address), operand.size)
    return True

def handle_shift(walker, ins, state, operands):
    """
    Apply the shifts, with a constant or cl as the count.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): The destination and the count.

    Returns:
        bool: True when handled.
    """
    if len(operands) != 2 or not isinstance(operands[0], Register):
        return False
    name = {'sal': 'shl'}.get(ins.base_mnemonic, ins.base_mnemonic)
    width = operands[0].size
    left = walker.read_register(operands[0], state)
    right = walker.operand_value(operands[1], state, 1)
    result = combine(name, left, right, width)
    walker.write(operands[0], result, state)
    state.flags = ('result', result, width)
    return True

def handle_multiply(walker, ins, state, operands):
    """
    Apply two- and three-operand imul.

    Args:
        walker (Walker): The walker.
        ins (Instruction): The instruction.
        state (State): The path's state.
        operands (tuple): Destination, source and optionally an immediate.

    Returns:
        bool: True when handled.
    """
    if len(operands) not in (2, 3) or not isinstance(operands[0], Register):
        return False
    width = operands[0].size
    left = walker.operand_value(operands[1], state, width) if len(operands) == 3 else walker.read_register(operands[0], state)
    right = walker.operand_value(operands[-1], state, width)
    result = combine('imul', left, right, width)
    walker.write(operands[0], result, state)
    state.flags = ('result', result, width)
    return True

DATA_HANDLERS = {
    'mov': handle_move,
    'movabs': handle_move,
    'movzx': handle_extend,
    'movsx': handle_extend,
    'movsxd': handle_extend,
    'lea': handle_lea,
    'push': handle_stack,
    'pop': handle_stack,
    'xchg': handle_exchange,
}

ARITHMETIC_HANDLERS = {
    'cmp': handle_compare,
    'test': handle_compare,
    'add': handle_binary,
    'sub': handle_binary,
    'and': handle_binary,
    'or': handle_binary,
    'xor': handle_binary,
    'neg': handle_unary,
    'not': handle_unary,
    'inc': handle_unary,
    'dec': handle_unary,
    'shl': handle_shift,
    'sal': handle_shift,
    'shr': handle_shift,
    'sar': handle_shift,
    'imul': handle_multiply,
}
