"""
Header tests of JavaScript cells, read as the predicates they compute.

A cell begins with a 32-bit word at offset 4: the indexing type and misc byte,
the JSType byte, the inline type flags and the cell state, as the static
assertion in `runtime/JSCell.h` lays them out. Compiled code tests these bytes
with masks, and the lifter names a field at offset 4, 5 or 6 `_4`, `_5` or
`_6`. A test is split into one predicate per byte it reads, and a byte whose
meaning JavaScriptCore names is written with that name: `typeof` for the
string type, `$hasJSType` for the other types, `$hasTypeInfoFlag` for the
inline flags, and `$hasIndexingFlag`, `$indexingTypeIs`, `$indexingShapeIs` or
`$indexingShapeIn` for the indexing type. A test without an exact name stays
as it is.
"""

from .cleanup import children
from .ir import ArrayLiteral, Binary, Call, Conditional, If, Literal, Loop, Member, Name, Unary

FIELD_OFFSETS = {'_4': 4, '_5': 5, '_6': 6}
WORD_OFFSET = 4
STRING_TYPE = 2
HAS_JS_TYPE = '$hasJSType'
HAS_TYPE_INFO_FLAG = '$hasTypeInfoFlag'
HAS_INDEXING_FLAG = '$hasIndexingFlag'
INDEXING_TYPE_IS = '$indexingTypeIs'
INDEXING_SHAPE_IS = '$indexingShapeIs'
INDEXING_SHAPE_IN = '$indexingShapeIn'
EQUALITY_OPERATORS = ('===', '!==', '==', '!=')
NEGATED_OPERATORS = ('!==', '!=')
JS_TYPE_NAMES = (
    'CellType', 'StructureType', 'StringType', 'HeapBigIntType', 'SymbolType', 'GetterSetterType',
    'CustomGetterSetterType', 'APIValueWrapperType', 'NativeExecutableType', 'ProgramExecutableType',
    'ModuleProgramExecutableType', 'EvalExecutableType', 'FunctionExecutableType', 'UnlinkedFunctionExecutableType',
    'UnlinkedProgramCodeBlockType', 'UnlinkedModuleProgramCodeBlockType', 'UnlinkedEvalCodeBlockType',
    'UnlinkedFunctionCodeBlockType', 'CodeBlockType', 'JSCellButterflyType', 'JSSourceCodeType',
    'JSSlimPromiseReactionType', 'JSFullPromiseReactionType', 'JSPromiseCombinatorsContextType',
    'JSPromiseCombinatorsGlobalContextType', 'JSWebAssemblyStreamingContextType', 'JSMicrotaskDispatcherType',
    'ModuleRegistryEntryType', 'ModuleLoadingContextType', 'ModuleLoaderPayloadType', 'ModuleGraphLoadingStateType',
    'JSModuleLoaderType', 'SentinelType', 'CompiledEnvironmentType', 'ObjectType', 'FinalObjectType', 'JSCalleeType',
    'JSFunctionType', 'CompiledClosureType', 'InternalFunctionType', 'NullSetterFunctionType', 'BooleanObjectType',
    'NumberObjectType', 'ErrorInstanceType', 'GlobalProxyType', 'DirectArgumentsType', 'ScopedArgumentsType',
    'ClonedArgumentsType', 'ArrayType', 'DerivedArrayType', 'ArrayBufferType', 'Int8ArrayType', 'Uint8ArrayType',
    'Uint8ClampedArrayType', 'Int16ArrayType', 'Uint16ArrayType', 'Int32ArrayType', 'Uint32ArrayType',
    'Float16ArrayType', 'Float32ArrayType', 'Float64ArrayType', 'BigInt64ArrayType', 'BigUint64ArrayType',
    'DataViewType', 'GlobalObjectType', 'GlobalLexicalEnvironmentType', 'LexicalEnvironmentType',
    'ModuleEnvironmentType', 'StrictEvalActivationType', 'WithScopeType', 'AsyncDisposableStackType',
    'DisposableStackType', 'ModuleNamespaceObjectType', 'ShadowRealmType', 'RegExpObjectType', 'JSDateType',
    'ProxyObjectType', 'JSGeneratorType', 'JSAsyncFunctionGeneratorType', 'JSAsyncGeneratorType',
    'JSArrayIteratorType', 'JSIteratorType', 'JSIteratorHelperType', 'JSMapIteratorType', 'JSSetIteratorType',
    'JSStringIteratorType', 'JSWrapForValidIteratorType', 'JSRegExpStringIteratorType',
    'JSAsyncFromSyncIteratorType', 'JSPromiseType', 'JSMapType', 'JSSetType', 'JSWeakMapType', 'JSWeakSetType',
    'WebAssemblyModuleType', 'WebAssemblyInstanceType', 'WebAssemblyGCObjectType', 'CompiledObjectType',
    'SlimClosureType', 'SlimClosureWithPropertiesType', 'StringObjectType', 'DerivedStringObjectType',
    'InternalFieldTupleType',
)
INLINE_TYPE_FLAGS = (
    'MasqueradesAsUndefined', 'ImplementsDefaultHasInstance', 'OverridesGetCallData', 'OverridesGetOwnPropertySlot',
    'OverridesGetPrototype', 'HasStaticPropertyTable', 'IsPristine', 'TypeInfoPerCellBit',
)
IS_ARRAY = 0x01
INDEXING_FLAGS = ((0x10, 'CopyOnWrite'), (0x20, 'MayHaveIndexedAccessors'))
INDEXING_TYPE_MASK = 0x0F
SHAPE_MASK = 0x0E
LOCK_BITS = 0xC0
NO_SHAPE = 0x0C
INDEXING_SHAPES = (
    (0x00, 'NoIndexingShape'), (0x02, 'UndecidedShape'), (0x04, 'Int32Shape'), (0x06, 'DoubleShape'),
    (0x08, 'ContiguousShape'), (0x0A, 'ArrayStorageShape'), (0x0E, 'SlowPutArrayStorageShape'),
)
INDEXING_TYPES = {
    0x00: 'NonArray', 0x01: 'ArrayClass', 0x03: 'ArrayWithUndecided', 0x04: 'NonArrayWithInt32',
    0x05: 'ArrayWithInt32', 0x06: 'NonArrayWithDouble', 0x07: 'ArrayWithDouble', 0x08: 'NonArrayWithContiguous',
    0x09: 'ArrayWithContiguous', 0x0A: 'NonArrayWithArrayStorage', 0x0B: 'ArrayWithArrayStorage',
    0x0E: 'NonArrayWithSlowPutArrayStorage', 0x0F: 'ArrayWithSlowPutArrayStorage',
}


def is_integer(node):
    """
    Whether a node is an integer literal.

    Args:
        node (Node): The node.

    Returns:
        bool: True for a literal integer that is not a boolean.
    """
    return isinstance(node, Literal) and isinstance(node.value, int) and not isinstance(node.value, bool)


def is_pure(node):
    """
    Whether evaluating a node twice is the same as evaluating it once.

    Args:
        node (Node): The node.

    Returns:
        bool: True when the node has no effect.
    """
    return bool(getattr(node, 'pure', False))


def byte_of(word, index):
    """
    One byte of a word of the header.

    Args:
        word (int): The word, with byte 0 at offset 4 of the cell.
        index (int): Index of the byte, 0 for the indexing type and misc byte.

    Returns:
        int: The byte, from 0 to 255.
    """
    return (word >> (8 * index)) & 0xFF


def negate(node):
    """
    The logical negation of a predicate, without a double negation.

    Args:
        node (Node): The predicate.

    Returns:
        Node: The negation.
    """
    if isinstance(node, Binary) and node.operator == '===' and isinstance(node.left, Unary) and node.left.operator == 'typeof':
        return Binary('!==', node.left, node.right)
    if isinstance(node, Unary) and node.operator == '!':
        return node.operand
    return Unary('!', node)


def join(nodes, operator, target):
    """
    Combine predicates of one cell with a logical operator.

    Args:
        nodes (list): Predicates, at least one.
        operator (str): `&&` or `||`.
        target (Node): The cell that every predicate tests, which must have no effect when it repeats.

    Returns:
        Node: The combined predicate, or None when the cell expression would repeat with effects.
    """
    if len(nodes) == 1:
        return nodes[0]
    if not is_pure(target):
        return None
    combined = nodes[0]
    for node in nodes[1:]:
        combined = Binary(operator, combined, node)
    return combined


def flag_clause(helper, target, label, value):
    """
    A predicate on one flag of a cell.

    Args:
        helper (str): Name of the helper that reads the flag.
        target (Node): The cell.
        label (str): Name of the flag.
        value (bool): Whether the flag is set.

    Returns:
        Node: The predicate, negated when the flag must be clear.
    """
    clause = Call(Name(helper), [target, Literal(label)])
    return clause if value else Unary('!', clause)


def shape_clause(target, names):
    """
    A predicate on the indexing shape of a cell, which is one of some names.

    Args:
        target (Node): The cell.
        names (list): Names of the indexing shapes that the predicate accepts.

    Returns:
        Node: `$indexingShapeIs` for one name, else `$indexingShapeIn` with an array of them.
    """
    if len(names) == 1:
        return Call(Name(INDEXING_SHAPE_IS), [target, Literal(names[0])])
    return Call(Name(INDEXING_SHAPE_IN), [target, ArrayLiteral([Literal(name) for name in names])])


def indexing_group_equal(target, mask, value):
    """
    Predicates on the bits of the indexing type and misc byte that concern the array flag and the shape.

    Args:
        target (Node): The cell.
        mask (int): Bits to test, within the low four bits and not all four.
        value (int): Expected value of those bits.

    Returns:
        list: Predicates, or None when a byte value that no shape has would pass the test.
    """
    clauses = []
    if mask & IS_ARRAY:
        clauses.append(flag_clause(HAS_INDEXING_FLAG, target, 'IsArray', value & IS_ARRAY))
    shape_mask = mask & SHAPE_MASK
    if shape_mask:
        shape_value = value & shape_mask
        if (NO_SHAPE & shape_mask) == shape_value:
            return None
        names = [label for shape, label in INDEXING_SHAPES if (shape & shape_mask) == shape_value]
        if not names:
            return None
        clauses.append(shape_clause(target, names))
    return clauses


def indexing_equal(target, mask, value):
    """
    Predicates on the indexing type and misc byte of a cell.

    Args:
        target (Node): The cell.
        mask (int): Bits of the byte that the test reads.
        value (int): Expected value of those bits.

    Returns:
        list: Predicates to combine with `&&`, or None when a bit has no name.
    """
    if mask & LOCK_BITS:
        return None
    clauses = []
    type_mask = mask & INDEXING_TYPE_MASK
    if type_mask == INDEXING_TYPE_MASK:
        name = INDEXING_TYPES.get(value & INDEXING_TYPE_MASK)
        if name is None:
            return None
        clauses.append(Call(Name(INDEXING_TYPE_IS), [target, Literal(name)]))
    elif type_mask:
        group = indexing_group_equal(target, type_mask, value & type_mask)
        if group is None:
            return None
        clauses.extend(group)
    for bit, label in INDEXING_FLAGS:
        if mask & bit:
            clauses.append(flag_clause(HAS_INDEXING_FLAG, target, label, value & bit))
    return clauses


def js_type_equal(target, mask, value):
    """
    The predicate on the JSType byte of a cell.

    Args:
        target (Node): The cell.
        mask (int): Bits of the byte that the test reads, which must be all of them.
        value (int): The JSType expected.

    Returns:
        list: One predicate, or None when the byte is only partly read or names no type.
    """
    if mask != 0xFF or value >= len(JS_TYPE_NAMES):
        return None
    if value == STRING_TYPE:
        return [Binary('===', Unary('typeof', target), Literal('string'))]
    return [Call(Name(HAS_JS_TYPE), [target, Literal(JS_TYPE_NAMES[value])])]


def flags_equal(target, mask, value):
    """
    Predicates on the inline type flags of a cell.

    Args:
        target (Node): The cell.
        mask (int): Bits of the flags that the test reads.
        value (int): Expected value of those bits.

    Returns:
        list: One predicate per bit that is read.
    """
    return [
        flag_clause(HAS_TYPE_INFO_FLAG, target, INLINE_TYPE_FLAGS[bit], (value >> bit) & 1)
        for bit in range(8) if (mask >> bit) & 1
    ]


def flags_any(target, mask):
    """
    Predicates whose disjunction is true when one of the masked inline type flags of a cell is set.

    Args:
        target (Node): The cell.
        mask (int): Bits of the flags that the test reads.

    Returns:
        list: One predicate per bit that is read.
    """
    return [flag_clause(HAS_TYPE_INFO_FLAG, target, INLINE_TYPE_FLAGS[bit], True) for bit in range(8) if (mask >> bit) & 1]


EQUAL_BYTES = (indexing_equal, js_type_equal, flags_equal)


def equal_clauses(target, word_mask, word_value):
    """
    Predicates whose conjunction is a masked comparison of the header word.

    Args:
        target (Node): The cell.
        word_mask (int): Mask on the header word, with byte 0 at offset 4 of the cell.
        word_value (int): Value that the masked word must equal.

    Returns:
        list: Predicates to combine with `&&`, or None when the test reads the cell state or has no name.
    """
    if not word_mask or word_mask >> 24 or word_value & ~word_mask:
        return None
    clauses = []
    for index, reader in enumerate(EQUAL_BYTES):
        byte_mask = byte_of(word_mask, index)
        if not byte_mask:
            continue
        group = reader(target, byte_mask, byte_of(word_value, index))
        if group is None:
            return None
        clauses.extend(group)
    return clauses


def indexing_any(target, mask):
    """
    Predicates whose disjunction is true when one of the masked bits of the indexing type and misc byte is set.

    Args:
        target (Node): The cell.
        mask (int): Bits of the byte that the test reads.

    Returns:
        list: Predicates to combine with `||`, or None when the test reads a lock bit or cannot be named.
    """
    if mask & LOCK_BITS:
        return None
    terms = []
    type_mask = mask & INDEXING_TYPE_MASK
    if type_mask & NO_SHAPE:
        zero = indexing_equal(target, type_mask, 0)
        combined = join(zero, '&&', target) if zero else None
        if combined is None:
            return None
        terms.append(negate(combined))
    elif type_mask:
        if type_mask & IS_ARRAY:
            terms.append(flag_clause(HAS_INDEXING_FLAG, target, 'IsArray', True))
        shape_mask = type_mask & SHAPE_MASK
        if shape_mask:
            names = [label for shape, label in INDEXING_SHAPES if shape & shape_mask]
            terms.append(shape_clause(target, names))
    terms.extend(flag_clause(HAS_INDEXING_FLAG, target, label, True) for bit, label in INDEXING_FLAGS if mask & bit)
    return terms


def js_type_any(target, mask):
    """
    Predicates whose disjunction is true when the JSType byte of a cell has one of the masked bits set.

    Args:
        target (Node): The cell.
        mask (int): Bits of the byte that the test reads, which must be all of them.

    Returns:
        list: One predicate, or None when the byte is only partly read.
    """
    zero = js_type_equal(target, mask, 0)
    combined = join(zero, '&&', target) if zero else None
    if combined is None:
        return None
    return [negate(combined)]


def any_terms(target, word_mask):
    """
    Predicates whose disjunction is true when a masked header word is not zero.

    Args:
        target (Node): The cell.
        word_mask (int): Mask on the header word, with byte 0 at offset 4 of the cell.

    Returns:
        list: Predicates to combine with `||`, or None when the test reads the cell state or has no name.
    """
    if not word_mask or word_mask >> 24:
        return None
    terms = []
    for index, reader in enumerate(ANY_BYTES):
        byte_mask = byte_of(word_mask, index)
        if not byte_mask:
            continue
        group = reader(target, byte_mask)
        if group is None:
            return None
        terms.extend(group)
    return terms


ANY_BYTES = (indexing_any, js_type_any, flags_any)


def field_member(node):
    """
    The cell and offset of a field read `_4`, `_5` or `_6`.

    Args:
        node (Node): The node.

    Returns:
        tuple: The cell expression and the offset of the field, or None for another node.
    """
    if isinstance(node, Member) and not node.optional and isinstance(node.key, str) and node.key in FIELD_OFFSETS:
        return node.target, FIELD_OFFSETS[node.key]
    return None


def masked_field(node):
    """
    The cell, offset and mask of a header field ANDed with a constant.

    Args:
        node (Node): The node, a binary `&`.

    Returns:
        tuple: The cell expression, the offset of the field and the mask, or None for another node.
    """
    if not (isinstance(node, Binary) and node.operator == '&'):
        return None
    for field, constant in ((node.left, node.right), (node.right, node.left)):
        found = field_member(field)
        if found is not None and is_integer(constant) and constant.value >= 0:
            return found[0], found[1], constant.value
    return None


def compare_test(node):
    """
    The predicate of a comparison of a header field, masked or not.

    Args:
        node (Binary): An equality comparison.

    Returns:
        Node: The predicate, or None when the comparison is not a header test with a name.
    """
    if is_integer(node.right):
        operand, constant = node.left, node.right.value
    elif is_integer(node.left):
        operand, constant = node.right, node.left.value
    else:
        return None
    located = masked_field(operand)
    if located is None:
        plain = field_member(operand)
        if plain is None or plain[1] != 5 or operand.size not in (None, 1):
            return None
        located = (plain[0], plain[1], 0xFF)
    target, offset, mask = located
    shift = 8 * (offset - WORD_OFFSET)
    clauses = equal_clauses(target, mask << shift, constant << shift)
    if clauses is None:
        return None
    result = join(clauses, '&&', target)
    if result is None:
        return None
    if node.operator in NEGATED_OPERATORS:
        return negate(result)
    return result


def truth_test(node):
    """
    The predicate of a header field ANDed with a constant, used as a condition.

    Args:
        node (Binary): A binary `&` with a header field.

    Returns:
        Node: The predicate, or None when the mask has no name.
    """
    located = masked_field(node)
    if located is None:
        return None
    target, offset, mask = located
    terms = any_terms(target, mask << (8 * (offset - WORD_OFFSET)))
    if terms is None:
        return None
    return join(terms, '||', target)


def header_test(node, boolean):
    """
    The predicate that a header test computes, if it has one.

    Args:
        node (Node): The expression.
        boolean (bool): Whether the value of the expression is used as a truth value.

    Returns:
        Node: The predicate, or None when the expression is not a header test with a name.
    """
    if not isinstance(node, Binary):
        return None
    if node.operator in EQUALITY_OPERATORS:
        return compare_test(node)
    if node.operator == '&' and boolean:
        return truth_test(node)
    return None


def consumes_truth(item, attribute, boolean):
    """
    Whether a child of an IR item is used only as a truth value.

    Args:
        item (object): The parent node or statement.
        attribute (str): Attribute of the parent that holds the child.
        boolean (bool): Whether the parent's own value is used as a truth value.

    Returns:
        bool: True when the child's value only decides a branch or a negation.
    """
    if isinstance(item, (If, Loop, Conditional)) and attribute == 'test':
        return True
    if isinstance(item, Unary) and item.operator == '!':
        return True
    if isinstance(item, Binary) and item.operator in ('&&', '||'):
        return boolean
    return False


def replace_type_tests(item, boolean=False):
    """
    Replace the header tests under an IR item with their predicates, outermost first.

    Args:
        item (object): A node or statement, changed in place.
        boolean (bool): Whether the value of the item is used as a truth value.
    """
    for holder, attribute, index, child in children(item):
        if holder is None:
            continue
        child_boolean = consumes_truth(item, attribute, boolean)
        replacement = header_test(child, child_boolean)
        if replacement is None:
            replace_type_tests(child, child_boolean)
        elif index is None:
            setattr(holder, attribute, replacement)
        else:
            getattr(holder, attribute)[index] = replacement
