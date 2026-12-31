"""
Recognizers that name what a shared stub body does, from the summary of its paths.

Structural recognizers read the shape of a fast path: a string constant is a
load from the string cell table indexed by the constant number, followed by a
cell reference relative to the cell cage; a truthiness test is a compare with
the undefined value followed by the low bit of the value. Operation kinds come
from the runtime operation a body calls, which the engine chose for each family
of stub. Each kind below names the engine generator that writes its bodies,
under `Source/JavaScriptCore/aot/stubs` of oven-sh/WebKit at commit
d5aeaf8c9da331994dff962d76f65a3e219e725b:

* value_is_truthy: `generateTruthiness(jit, true)` in AOTStubsValues.cpp, family ValueIsTruthy;
* to_boolean: `generateTruthiness(jit, false)` in AOTStubsValues.cpp, family ToBoolean;
* write_barrier: `generateWriteBarrier` in AOTStubsBarriers.cpp, family WriteBarrier;
* remember_element: `generateRememberElement` in AOTStubsBarriers.cpp, family RememberElement;
* string_constant: `returnStringConstant` in AOTStubsConstants.cpp;
* builtin_cell: `generateBuiltinCell` and `returnCellFromTable` in AOTStubsConstants.cpp;
* poll_at_prologue: `generatePollAtPrologue` in AOTStubsPolls.cpp, family PollAtPrologue;
* poll_before_entering: `generatePollBeforeEntering` in AOTStubsPolls.cpp;
* get_by_id: `generateReadSlotExit` in AOTStubsPropertyReadHandlers.cpp, which exits to GetByIdAndCache;
* throw_at_site: `generateThrowAtSite` in AOTStubsOperations.cpp, family ThrowAtSite;
* box_number: `generateBoxNumber` in AOTStubsArithmetic.cpp, family BoxNumber;
* allocate_object: `generateAllocateCell` and `generateAllocateInstance` in AOTStubsAllocation.cpp, which exit to AllocateSlow;
* new_closure: `generateNewClosure` in AOTStubsClosures.cpp, which exits to NewClosureSlow;
* string_equal and string_equals_literal: `generateStringEqualsLiteral` and `generateStringEqualsCharacters` in AOTStubsStringLiterals.cpp;
* to_string: the number-to-string stubs `generateIntegerToString` and `generateDoubleToString` in AOTStubsStringConversions.cpp;
* binary_operation: `generateBinaryOperation` in AOTStubsArithmetic.cpp;
* call_dispatch: the call families of AOTStubsCalls.cpp, which check callability with ThrowUnlessCallable before the table dispatch.
"""

import collections

from .leaf_stubs_summary import unwrap, values_of

LeafSemantics = collections.namedtuple('LeafSemantics', ['kind', 'inputs', 'result', 'details'])

STRING_CELL_SCALE = 4
CAGE_BASE = ('cage', 0)
STRING_CELL_TABLE = 'stringCells'
BUILTIN_CELL_TABLE = 'builtinCells'
BARRIER_THRESHOLD = 'barrierThreshold'
UNDEFINED_BOUNDARY = 0xa
SITE_ANSWER_SPAN = 0x10
CELL_STATE_OFFSET = 7
TRUTHY_BIT = 1
ARGUMENT_INDEX = {'rax': 0, 'rbx': 1, 'rcx': 2, 'rdx': 3, 'rsi': 4, 'rdi': 5, 'r8': 6, 'r9': 7, 'r10': 8, 'r11': 9, 'r12': 10}
OPERATION_KINDS = {
    'AllocateSlow': 'allocate_object',
    'AllocateSlowFromTemplate': 'allocate_from_template',
    'ArrayPush': 'array_push',
    'BarrierSlow': 'write_barrier',
    'BuiltinCell': 'builtin_cell',
    'CompareGreater': 'compare',
    'CompareLess': 'compare',
    'CompareStrictEq': 'strict_equal',
    'Concat': 'concat',
    'ConcatThree': 'concat',
    'CreateThis': 'create_this',
    'DidCreateFieldAt': 'write_barrier',
    'FinishSetThroughProxy': 'set_through_proxy',
    'GetByIdAndCache': 'get_by_id',
    'GetByVal': 'get_by_val',
    'GetGlobalBinding': 'get_global_binding',
    'GetWithProxyTrap': 'get_through_proxy',
    'MapHas': 'map_has',
    'MapGet': 'map_get',
    'NewArray': 'new_array',
    'NewArrayOfHoles': 'new_array',
    'NewClosureSlow': 'new_closure',
    'NewDictionary': 'new_dictionary',
    'NewRegExp': 'new_regexp',
    'NewSettledResult': 'new_settled_result',
    'NewTypedArray': 'new_typed_array',
    'PollAtPrologue': 'poll_at_prologue',
    'PollBeforeEntering': 'poll_before_entering',
    'PrivateGet': 'private_get',
    'PutByVal': 'put_by_val',
    'RememberElement': 'remember_element',
    'SetGlobalBinding': 'set_global_binding',
    'SetWithProxyTrap': 'set_through_proxy',
    'SingletonClosure': 'new_closure',
    'StringConstant': 'string_constant',
    'StringEqualsCharacters': 'string_equals_literal',
    'StringEqualsLiteralInRegister': 'string_equals_literal',
    'StringImplsAreEqual': 'string_equal',
    'StringsAreEqual': 'string_equal',
    'ThrowAtSite': 'throw_at_site',
    'ThrowStackOverflowError': 'throw_stack_overflow',
    'ThrowUnlessCallable': 'throw_unless_callable',
    'ToBoolean': 'to_boolean',
    'ToNumber': 'to_number',
    'ToNumeric': 'to_number',
    'ToString': 'to_string',
    'TypeOf': 'type_of',
    'ValidateAnswerOfProxyTrap': 'get_through_proxy',
    'ValueAdd': 'binary_operation',
}
SUBTREE_CACHE = {}
SUBTREE_CACHE_LIMIT = 1 << 16
POLL_PREFIXES = (
    ('PollAtPrologue', 'poll_at_prologue'),
    ('PollBeforeEntering', 'poll_before_entering'),
    ('PollAtLoop', 'poll_at_loop'),
)


def index_of(value):
    """
    The tuples inside a value, grouped by the tags that recognizers search for.

    Every tuple, the value included, is listed once under its first element
    and once under its first element paired with its second element's tag:
    the second element itself when it is a string, or that element's own
    first element when it is a tuple. Lists keep the order in which a
    depth-first walk first reaches the tuples, outermost first. The
    recognizers search the same register values again and again while one
    body is classified, and paths that agree build equal values of their
    own, so the index is kept by value until the next body.

    Args:
        value (tuple): The value to search.

    Returns:
        dict: Tag, or (tag, second tag), to the tuples carrying it.
    """
    try:
        index = SUBTREE_CACHE.get(value)
    except TypeError:
        return build_index(value)
    if index is None:
        index = build_index(value)
        if len(SUBTREE_CACHE) >= SUBTREE_CACHE_LIMIT:
            SUBTREE_CACHE.clear()
        SUBTREE_CACHE[value] = index
    return index


def build_index(value):
    """
    Group the tuples inside a value by their tags, as `index_of` describes.

    Args:
        value (tuple): The value to search.

    Returns:
        dict: Tag, or (tag, second tag), to the tuples carrying it.
    """
    index = {}
    if type(value) is tuple:
        seen = set()
        pending = [value]
        pop = pending.pop
        push = pending.append
        mark = seen.add
        while pending:
            current = pop()
            key = id(current)
            if key in seen:
                continue
            mark(key)
            if current:
                head = current[0]
                index.setdefault(head, []).append(current)
                if len(current) > 1:
                    second = current[1]
                    if type(second) is str:
                        index.setdefault((head, second), []).append(current)
                    elif type(second) is tuple and second:
                        index.setdefault((head, second[0]), []).append(current)
            for part in current:
                if type(part) is tuple and id(part) not in seen:
                    push(part)
    return index


def find_all(value, tag, predicate=None):
    """
    Collect the sub-values of a value that carry a tag and satisfy a predicate.

    Args:
        value (tuple): The value to search.
        tag (object): A first element, or a (first element, second tag) pair, as `index_of` groups them.
        predicate (callable|None): Called with each tagged tuple; True keeps it. None keeps every one.

    Returns:
        list: The matching sub-values, outermost first.
    """
    tagged = index_of(value).get(tag, ())
    if predicate is None:
        return list(tagged)
    return [node for node in tagged if predicate(node)]


def is_cell_reference(value):
    """
    Whether a value is a cell reference: the cell cage base plus an eight-byte scaled reference.

    Args:
        value (tuple): A value of the walk.

    Returns:
        bool: True for ('addr', ('cage', 0), reference, 8, 0).
    """
    return value[0] == 'addr' and value[1] == CAGE_BASE and value[3] == 8 and value[4] == 0 and value[2] is not None


def instance_table_name(summary, address):
    """
    Name the instance table an address reads, when the address is relative to the instance.

    Args:
        summary (BodySummary): The body's summary, which knows the layout.
        address (tuple): An ('instx', offset, index, scale) address.

    Returns:
        str: The table name for a table base, such as `stringCells`.
    """
    return summary.layout.member_of(address[1])


def string_constant(summary):
    """
    Recognize a load of a string constant by number from the string cell table.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `string_constant`, the number input and the cell register, or None.
    """
    for path in summary.returns:
        registers = values_of(path)
        for name, value in registers.items():
            if value is None or not is_cell_reference(value):
                continue
            loads = find_all(value[2], ('mem', 'instx'))
            for load in loads:
                base = load[1]
                if instance_table_name(summary, base) != STRING_CELL_TABLE or base[3] != STRING_CELL_SCALE:
                    continue
                index = base[2]
                if index[0] != 'in':
                    continue
                return LeafSemantics('string_constant', {'number': index[1]}, name, {'table': 'string_cells'})
    return None


def builtin_cell(summary):
    """
    Recognize a load of a builtin cell from the builtin cell table, by a constant or a register number.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `builtin_cell`, the number or the register holding it, or None.
    """
    for path in summary.returns:
        for name, value in values_of(path).items():
            if value is None or value[0] != 'mem' or value[2] != 8 or value[1][0] != 'addr':
                continue
            table = value[1][1]
            if table is None or table[0] != 'mem' or table[1][0] != 'inst':
                continue
            if summary.layout.member_of(table[1][1]) != BUILTIN_CELL_TABLE:
                continue
            address = value[1]
            index = address[2]
            if index is None:
                return LeafSemantics('builtin_cell', {}, name, {'number': address[4] // 8})
            if unwrap(index)[0] == 'in':
                return LeafSemantics('builtin_cell', {'number': unwrap(index)[1]}, name, {'table': BUILTIN_CELL_TABLE})
    return None


def value_is_truthy(summary):
    """
    Recognize the truthiness test that answers in flags: the value's low bit, after the undefined bound.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `value_is_truthy` with the value register, or None.
    """
    for path in summary.returns:
        flags = path.flags
        if flags is None or flags[0] != 'test' or flags[2] != ('imm', TRUTHY_BIT):
            continue
        source = unwrap(flags[1])
        if source[0] != 'in':
            continue
        return LeafSemantics('value_is_truthy', {'value': source[1]}, 'flags', {
            'helper': 'ValueIsTruthy',
            'boundary': UNDEFINED_BOUNDARY,
        })
    return None


def to_boolean(summary):
    """
    Recognize the truthiness test that answers in the result register as zero or one.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `to_boolean` with the value register, or None.
    """
    for path in summary.returns:
        for name, value in values_of(path).items():
            if value is None:
                continue
            ands = find_all(value, ('op', 'and'))
            for node in ands:
                left, right = node[2], node[3]
                if right == ('imm', TRUTHY_BIT) and unwrap(left)[0] == 'in':
                    return LeafSemantics('to_boolean', {'value': unwrap(left)[1]}, name, {
                        'helper': 'ToBoolean',
                        'boundary': UNDEFINED_BOUNDARY,
                    })
    return None


def write_barrier(summary):
    """
    Recognize the write barrier, which compares the owner's cell state with the barrier threshold.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `write_barrier` with the owner register, or None.
    """
    for path in summary.returns:
        flags = path.flags
        if flags is None or flags[0] != 'cmp':
            continue
        for owner_side, threshold_side in ((flags[1], flags[2]), (flags[2], flags[1])):
            owners = find_all(owner_side, ('mem', 'addr'), lambda node: node[1][2] is None and node[2] == 1)
            for owner in owners:
                address = owner[1]
                if address[4] != CELL_STATE_OFFSET or address[1][0] != 'in':
                    continue
                if not barrier_threshold_read(summary, threshold_side):
                    continue
                return LeafSemantics('write_barrier', {'object': address[1][1]}, None, {
                    'helper': 'WriteBarrier',
                })
    return None


def barrier_threshold_read(summary, value):
    """
    Whether a value reads the barrier threshold from the instance.

    Args:
        summary (BodySummary): The body's summary, which knows the layout.
        value (tuple): The value to test.

    Returns:
        bool: True when the value is the instance word named `barrierThreshold`.
    """
    loads = find_all(value, ('mem', 'inst'))
    return any(summary.layout.member_of(load[1][1]) == BARRIER_THRESHOLD for load in loads)


def get_by_id(summary):
    """
    Recognize a cached property read: the object's slot read through the site's answer, with the cache key in r10.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `get_by_id` with the object and site registers, or None.
    """
    answers = summary.layout.constant('offsetOfSiteAnswers')
    for path in summary.returns:
        if not any(event[0] == 'read' and event[1][0] == 'instx' and answers <= event[1][1] <= answers + SITE_ANSWER_SPAN for event in path.events):
            continue
        for name, value in values_of(path).items():
            if value is None or value[0] != 'mem' or value[1][0] != 'addr':
                continue
            base = value[1][1]
            if base is None or base[0] != 'in':
                continue
            site = None
            for load in find_all(value[1][2], ('mem', 'instx')):
                if load[1][2][0] == 'in':
                    site = load[1][2][1]
                    break
            inputs = {'object': base[1]}
            if site is not None:
                inputs['site'] = site
            details = {'cache': 'site_answers'}
            key = path.regs.get('r10')
            if key is not None and key[0] == 'imm':
                details['key'] = key[1]
            return LeafSemantics('get_by_id', inputs, name, details)
    return None


def box_number(summary):
    """
    Recognize the boxing of a double or an int32 result: the number tag is or-ed into the converted bits.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `box_number` with the result register, or None.
    """
    for path in summary.returns:
        for name, value in values_of(path).items():
            if value is None:
                continue
            for node in find_all(value, ('op', 'or')):
                right = node[3]
                if right[0] == 'mem' and right[1][0] == 'inst' and summary.layout.member_of(right[1][1]) == 'numberTag':
                    return LeafSemantics('box_number', {'number': 'xmm0'}, name, {'helper': 'BoxNumber'})
    return None


def throw_at_site(summary):
    """
    Recognize a throw at a site, which passes the site's number in r11d to the runtime.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind `throw_at_site` with the site number, or None.
    """
    for call in summary.operations:
        if call.name != 'ThrowAtSite':
            continue
        site = call.arguments[ARGUMENT_INDEX['r11']]
        number = site[1] if site is not None and site[0] == 'imm' else None
        return LeafSemantics('throw_at_site', {}, None, {'site': number, 'operation': 'ThrowAtSite'})
    return None


STRUCTURAL = (
    string_constant,
    builtin_cell,
    value_is_truthy,
    to_boolean,
    write_barrier,
    get_by_id,
    box_number,
    throw_at_site,
)


def poll_kind(summary):
    """
    Recognize a poll: a stack check that calls the runtime when the stack or the trap word is due.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The poll kind named by its own operation, or None.
    """
    for call in summary.operations:
        kind = poll_prefix_kind(call.name)
        if call.depth == 0 and kind is not None:
            return LeafSemantics(kind, {}, None, {'operation': call.name})
    return None


def operation_kind(summary):
    """
    Name a body by the first runtime operation it calls itself, or else by a shared callee's operation.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The kind of the operation, marked `via_callee` when only a callee calls it, or None.
    """
    own = [call for call in summary.operations if call.depth == 0]
    dispatches = summary.ends.get('dispatch', 0) > 0
    if dispatches and any(call.name == 'ThrowUnlessCallable' for call in own):
        return LeafSemantics('call_dispatch', {}, None, {'checks': 'ThrowUnlessCallable', 'dispatch': 'table'})
    if own:
        return table_inputs(summary, named_by_operation(own[0], own[0].name, False))
    if dispatches:
        return LeafSemantics('table_dispatch', {}, None, {'via': 'indirect_jump'})
    callee = [call for call in summary.operations if call.depth > 0 and poll_prefix_kind(call.name) is None]
    if callee:
        return named_by_operation(callee[0], callee[0].name, True)
    return None


def poll_prefix_kind(name):
    """
    Give the poll kind of a runtime operation by its name prefix.

    Args:
        name (str): The operation's name.

    Returns:
        str|None: The poll kind, or None for an operation that is not a poll.
    """
    for prefix, kind in POLL_PREFIXES:
        if name.startswith(prefix):
            return kind
    return None


def operation_family(name):
    """
    Give the kind of an operation that belongs to a family of operations by its name.

    Args:
        name (str): The operation's name.

    Returns:
        str: The family's kind, or `runtime_call` for an operation outside the families.
    """
    if name.startswith('Value') and name not in ('ValueIsTruthy',):
        return 'binary_operation'
    if name.startswith('Compare'):
        return 'compare'
    return 'runtime_call'


def table_index_input(summary):
    """
    Find the register that indexes a table whose pointer the instance holds, as allocation and closure bodies do.

    Args:
        summary (BodySummary): The body's summary, which knows the layout.

    Returns:
        tuple: (register name, table name) for the first such index, or (None, None).
    """
    for path in summary.paths:
        for value in values_of(path).values():
            if value is None:
                continue
            for load in find_all(value, ('mem', 'addr'), lambda node: node[1][1] is not None and node[1][1][0] == 'mem'):
                table = load[1][1]
                if table[1][0] != 'inst':
                    continue
                index = unwrap(load[1][2]) if load[1][2] is not None else None
                if index is not None and index[0] == 'in':
                    return index[1], summary.layout.member_of(table[1][1])
    return None, None


def named_by_operation(call, name, via_callee):
    """
    Give the kind of a runtime operation, or a `runtime_call` when the operation has no kind of its own.

    Args:
        call (OperationCall): The operation call.
        name (str): The operation's name.
        via_callee (bool): Whether a shared callee makes the call rather than the body itself.

    Returns:
        LeafSemantics: The kind with the operation name in its details.
    """
    kind = OPERATION_KINDS.get(name) or poll_prefix_kind(name) or operation_family(name)
    details = {'operation': name}
    if via_callee:
        details['via_callee'] = True
    return LeafSemantics(kind, {}, None, details)


def table_inputs(summary, found):
    """
    Attach the table index register of a body to a kind found by its operation.

    Args:
        summary (BodySummary): The body's summary.
        found (LeafSemantics|None): The kind found by the operation.

    Returns:
        LeafSemantics|None: The kind with a `table_index` input and the table in its details, when the body indexes a table.
    """
    if found is None:
        return None
    register, table = table_index_input(summary)
    if register is None:
        return found
    details = dict(found.details, table=table)
    return LeafSemantics(found.kind, dict(found.inputs, table_index=register), found.result, details)


def classify_summary(summary):
    """
    Name the body that a summary describes, trying the structural recognizers before the operation kinds.

    Args:
        summary (BodySummary): The body's summary.

    Returns:
        LeafSemantics|None: The first recognized meaning, or None when no recognizer applies.
    """
    SUBTREE_CACHE.clear()
    for recognizer in STRUCTURAL:
        found = recognizer(summary)
        if found is not None:
            return found
    poll = poll_kind(summary)
    if poll is not None:
        return poll
    return operation_kind(summary)
