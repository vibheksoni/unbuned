"""
Tests for the header tests of JavaScript cells, which read as the predicates they compute.

The rewrites are checked against the bits they replace: a predicate must
agree with the masked comparison on the bytes that the test reads, and a test
without a name must stay as it is.
"""

import itertools
import random
import unittest

from unbuned.bunaot.lift.idioms import rewrite
from unbuned.bunaot.lift.ir import Binary, Block, Call, Do, If, Literal, Member, Name, Raw, Unary
from unbuned.bunaot.lift.type_tests import (
    INDEXING_SHAPES,
    INDEXING_TYPES,
    INLINE_TYPE_FLAGS,
    JS_TYPE_NAMES,
    header_test,
)

INTERESTING_BYTES = (0x00, 0x01, 0x02, 0x08, 0x09, 0x0C, 0x0E, 0x10, 0x20, 0x21, 0x30, 0x31, 0x40, 0x63, 0x80, 0xC0, 0xFF)
INDEXING_FLAG_BITS = {'IsArray': 0x01, 'CopyOnWrite': 0x10, 'MayHaveIndexedAccessors': 0x20}
SHAPE_VALUES = {label: shape for shape, label in INDEXING_SHAPES}
TYPE_VALUES = {label: value for value, label in INDEXING_TYPES.items()}


def cell():
    """
    A plain cell reference for the tests.

    Returns:
        Name: The name `x`.
    """
    return Name('x')


def masked_of(target, field, mask):
    """
    A header field of a given cell ANDed with a mask.

    Args:
        target (Node): The cell.
        field (str): Name of the field, such as `_4`.
        mask (int): The mask.

    Returns:
        Binary: The `&` of the field and the mask.
    """
    return Binary('&', Member(target, field), Literal(mask))


def masked(field, mask):
    """
    A header field of the cell ANDed with a mask.

    Args:
        field (str): Name of the field, such as `_4`.
        mask (int): The mask.

    Returns:
        Binary: The `&` of the field and the mask.
    """
    return masked_of(cell(), field, mask)


def compare(operator, left, value):
    """
    A comparison with an integer.

    Args:
        operator (str): The comparison operator.
        left (Node): The compared expression.
        value (int): The integer on the right.

    Returns:
        Binary: The comparison.
    """
    return Binary(operator, left, Literal(value))


def helper_value(name, arguments, word):
    """
    The value of one helper of the rewrite on a header word.

    Args:
        name (str): Name of the helper.
        arguments (list): The helper's arguments, the cell and the name or names.
        word (int): The header word, with byte 0 at offset 4 of the cell.

    Returns:
        bool: The value of the predicate.
    """
    if name == '$hasJSType':
        return ((word >> 8) & 0xFF) == JS_TYPE_NAMES.index(arguments[1].value)
    if name == '$hasTypeInfoFlag':
        return bool(((word >> 16) & 0xFF) & (1 << INLINE_TYPE_FLAGS.index(arguments[1].value)))
    if name == '$hasIndexingFlag':
        return bool((word & 0xFF) & INDEXING_FLAG_BITS[arguments[1].value])
    if name == '$indexingTypeIs':
        return (word & 0x0F) == TYPE_VALUES[arguments[1].value]
    if name == '$indexingShapeIs':
        return (word & 0x0E) == SHAPE_VALUES[arguments[1].value]
    if name == '$indexingShapeIn':
        return (word & 0x0E) in {SHAPE_VALUES[element.value] for element in arguments[1].elements}
    raise ValueError(name)


def evaluate(node, word):
    """
    The value of a predicate built by the rewrite on a header word.

    Args:
        node (Node): The predicate.
        word (int): The header word, with byte 0 at offset 4 of the cell.

    Returns:
        object: The truth value, or the string of a typeof.
    """
    if isinstance(node, Literal):
        return node.value
    if isinstance(node, Call):
        return helper_value(node.callee.name, node.arguments, word)
    if isinstance(node, Unary):
        if node.operator == 'typeof':
            return 'string' if ((word >> 8) & 0xFF) == 2 else 'other'
        return not evaluate(node.operand, word)
    if node.operator == '&&':
        return evaluate(node.left, word) and evaluate(node.right, word)
    if node.operator == '||':
        return evaluate(node.left, word) or evaluate(node.right, word)
    left = evaluate(node.left, word)
    right = evaluate(node.right, word)
    return left == right if node.operator == '===' else left != right


def statement_text(statement):
    """
    Text of one statement.

    Args:
        statement (Statement): The statement.

    Returns:
        str: Its lines joined by newlines.
    """
    return '\n'.join(statement.lines(''))


class PredicateTests(unittest.TestCase):
    """
    The names given to the tests of one header byte or of one flag.
    """

    def test_string_type_is_typeof(self):
        """
        The string type is the `typeof` test of a string.
        """
        self.assertEqual(header_test(compare('!==', Member(cell(), '_5'), 2), False).render(), 'typeof x !== "string"')

    def test_other_types_are_named_helpers(self):
        """
        A JSType compares with the name of its type.
        """
        self.assertEqual(header_test(compare('!==', Member(cell(), '_5'), 48), False).render(), '!$hasJSType(x, "ArrayType")')
        self.assertEqual(
            header_test(compare('===', Member(cell(), '_5'), 99), False).render(),
            '$hasJSType(x, "SlimClosureWithPropertiesType")',
        )

    def test_type_outside_the_table_stays(self):
        """
        A JSType with no name in JavaScriptCore stays as it is.
        """
        self.assertIsNone(header_test(compare('===', Member(cell(), '_5'), 103), False))

    def test_inline_flag_truth_and_negation(self):
        """
        A single inline flag is a helper call, negated when the test asks for a clear bit.
        """
        self.assertEqual(header_test(masked('_6', 64), True).render(), '$hasTypeInfoFlag(x, "IsPristine")')
        self.assertEqual(header_test(compare('===', masked('_6', 64), 0), False).render(), '!$hasTypeInfoFlag(x, "IsPristine")')

    def test_several_flags_are_joined_with_or(self):
        """
        A mask of several inline flags is true when any of them is set.
        """
        self.assertEqual(
            header_test(masked('_6', 144), True).render(),
            '$hasTypeInfoFlag(x, "OverridesGetPrototype") || $hasTypeInfoFlag(x, "TypeInfoPerCellBit")',
        )

    def test_indexing_shape_sets(self):
        """
        Shape tests name the shapes they accept.
        """
        self.assertEqual(header_test(compare('!==', masked('_4', 14), 6), False).render(), '!$indexingShapeIs(x, "DoubleShape")')
        self.assertEqual(
            header_test(compare('===', masked('_4', 12), 4), False).render(),
            '$indexingShapeIn(x, ["Int32Shape", "DoubleShape"])',
        )
        self.assertEqual(
            header_test(masked('_4', 2), True).render(),
            '$indexingShapeIn(x, ["UndecidedShape", "DoubleShape", "ArrayStorageShape", "SlowPutArrayStorageShape"])',
        )

    def test_indexing_type_with_its_array_bit(self):
        """
        The full indexing type, with the array bit and the shape, is named.
        """
        self.assertEqual(
            header_test(compare('!==', masked('_4', 15), 9), False).render(), '!$indexingTypeIs(x, "ArrayWithContiguous")',
        )

    def test_masked_word_is_a_conjunction_of_its_bytes(self):
        """
        A mask over the JSType and the flags is the conjunction of the two names.
        """
        predicate = header_test(compare('!==', masked('_4', 4259584), 4206592), False)
        self.assertEqual(predicate.render(), '!($hasJSType(x, "ArrayType") && $hasTypeInfoFlag(x, "IsPristine"))')


class RefusalTests(unittest.TestCase):
    """
    The tests that have no exact name, which must stay as they are.
    """

    def test_lock_bits_stay(self):
        """
        The lock bits of the indexing byte change under other threads, so a test on them is not named.
        """
        self.assertIsNone(header_test(compare('===', masked('_4', 0xC0), 0), False))

    def test_cell_state_stays(self):
        """
        The cell state is not a header test.
        """
        self.assertIsNone(header_test(masked('_4', 0x1000000), True))

    def test_partial_jstype_stays(self):
        """
        A JSType byte read in part names no type.
        """
        self.assertIsNone(header_test(masked('_5', 1), True))

    def test_plain_indexing_byte_stays(self):
        """
        A plain comparison of the indexing byte does not say how wide the read is, so it stays.
        """
        self.assertIsNone(header_test(compare('!==', Member(cell(), '_4'), 5), False))

    def test_impure_cell_is_not_repeated(self):
        """
        A predicate that names the cell several times needs a cell without effects, and a single name does not.
        """
        impure = Raw('f()')
        self.assertIsNone(header_test(compare('===', masked_of(impure, '_4', 65294), 12296), False))
        self.assertEqual(header_test(compare('===', Member(impure, '_5'), 2), False).render(), 'typeof f() === "string"')

    def test_value_context_stays(self):
        """
        A masked read whose value is used as a number is not a truth value.
        """
        self.assertIsNone(header_test(masked('_4', 2), False))

    def test_non_integer_constant_stays(self):
        """
        A comparison with something other than an integer is not named.
        """
        self.assertIsNone(header_test(Binary('!==', Member(cell(), '_6'), Name('rip')), False))


class HookTests(unittest.TestCase):
    """
    The header tests inside a lifted body, rewritten together with the other idioms.
    """

    def test_negated_flag_test_in_a_condition(self):
        """
        A negated flag test in an `if` becomes a negated helper call.
        """
        body = Block([If(Unary('!', masked('_6', 64)), Block([Do(Call(Name('f'), []))]))])
        rewrite(body)
        self.assertEqual(statement_text(body), 'if (!$hasTypeInfoFlag(x, "IsPristine")) {\n  f();\n}')

    def test_truth_test_in_a_condition(self):
        """
        A bare masked read in an `if` becomes the helper call that it tests.
        """
        body = Block([If(masked('_6', 64), Block([Do(Call(Name('f'), []))]))])
        rewrite(body)
        self.assertEqual(statement_text(body), 'if ($hasTypeInfoFlag(x, "IsPristine")) {\n  f();\n}')

    def test_value_of_a_masked_read_is_kept(self):
        """
        A masked read compared with a name, rather than a constant, keeps its bits.
        """
        body = Block([If(Binary('===', masked('_4', 2), Name('y')), Block([Do(Call(Name('f'), []))]))])
        rewrite(body)
        self.assertEqual(statement_text(body), 'if ((x._4 & 2) === y) {\n  f();\n}')


class EquivalenceTests(unittest.TestCase):
    """
    Each rewrite agrees with the masked comparison that it replaces, on the bytes that it reads.
    """

    def words_for(self, span, offset, seed):
        """
        Header words that cover every combination of interesting values of the bytes a mask reads.

        Args:
            span (int): Number of bytes the mask reads.
            offset (int): Index of the first byte the mask reads, 0 for the indexing byte.
            seed (int): Seed of the words that the other bytes take at random.

        Returns:
            list: Header words, with byte 0 at offset 4 of the cell.
        """
        generator = random.Random(seed)
        words = []
        for chosen in itertools.product(INTERESTING_BYTES, repeat=span):
            word = 0
            for index in range(3):
                position = index - offset
                value = chosen[position] if 0 <= position < span else generator.randrange(256)
                word |= value << (8 * index)
            words.append(word)
        for _ in range(256):
            words.append(generator.getrandbits(24))
        return words

    def check(self, field, mask, operator, value):
        """
        Compare a rewritten test with the raw one on header words that cover the bytes it reads.

        Args:
            field (str): Name of the field, such as `_4`.
            mask (int): The mask on the field.
            operator (str): `===` or `!==`, or None for a truth test.
            value (int): The value compared with, unused for a truth test.
        """
        offset = int(field[1:]) - 4
        field_node = masked(field, mask)
        if operator is None:
            predicate = header_test(field_node, True)
        else:
            predicate = header_test(compare(operator, field_node, value), False)
        if predicate is None:
            return
        span = max(1, (mask.bit_length() + 7) // 8)
        for word in self.words_for(span, offset, mask ^ value):
            raw = (word >> (8 * offset)) & mask
            if operator is None:
                expected = bool(raw)
            elif operator == '===':
                expected = raw == value
            else:
                expected = raw != value
            self.assertEqual(bool(evaluate(predicate, word)), expected, (field, hex(mask), operator, hex(value), hex(word)))

    def test_inline_flags(self):
        """
        Every single inline flag agrees with its bit.
        """
        for bit in range(8):
            self.check('_6', 1 << bit, None, 0)
            self.check('_6', 1 << bit, '===', 1 << bit)
            self.check('_6', 1 << bit, '!==', 0)

    def test_indexing_masks(self):
        """
        Indexing masks agree with the bits they test.
        """
        for mask in (0x02, 0x06, 0x0C, 0x0E, 0x0F, 0x03, 0x09, 0x3F):
            self.check('_4', mask, None, 0)
            for value in range(0x40):
                if value & ~mask:
                    continue
                self.check('_4', mask, '===', value)
                self.check('_4', mask, '!==', value)

    def test_pristine_array_mask(self):
        """
        The JSType and the pristine flag together agree with the masked word.
        """
        self.check('_4', 4259584, '!==', 4206592)
        self.check('_4', 4259584, '===', 4206592)

    def test_every_named_type(self):
        """
        Every JSType name agrees with its byte.
        """
        for value in range(len(JS_TYPE_NAMES)):
            self.check('_5', 0xFF, '===', value)
            self.check('_5', 0xFF, '!==', value)
