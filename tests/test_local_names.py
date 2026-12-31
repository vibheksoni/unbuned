"""
Tests for the readable names given to the generated locals of lifted functions.

Each test builds a small body, renames it and checks the names chosen and
that no statement was lost on the way.
"""

import unittest

from unbuned.bunaot.lift.ir import (
    ArrayLiteral, Assign, Binary, Block, Call, Declare, Do, If, Jump, Literal, Loop, Member, Name, ObjectLiteral, Raw,
    Return, Unary,
)
from unbuned.bunaot.lift.local_names import rename_locals


def render(statement):
    """
    Text of one statement.

    Args:
        statement (Statement): The statement.

    Returns:
        str: Its lines joined by newlines.
    """
    return '\n'.join(statement.lines(''))


def line_count(statement):
    """
    Number of printed lines of a statement.

    Args:
        statement (Statement): The statement.

    Returns:
        int: The number of lines.
    """
    return len(statement.lines(''))


class RenameTests(unittest.TestCase):
    """
    Names chosen for generated locals from the code around them.
    """

    def test_property_read_names_the_temporary(self):
        """
        A temporary initialized from a property read takes the property name.
        """
        body = Block([Declare('t1', Member(Name('x'), 'prop')), Do(Call(Name('f'), [Name('t1')]))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const prop = x.prop;\nf(prop);')

    def test_generic_or_generated_keys_name_nothing(self):
        """
        Generic keys and generated keys are not evidence for a name.
        """
        body = Block([Declare('t1', Member(Name('x'), '_28')), Declare('t2', Member(Name('x'), 'value')), Do(Call(Name('f'), [Name('t1'), Name('t2')]))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const t1 = x._28;\nconst t2 = x.value;\nf(t1, t2);')

    def test_constructions_name_their_values(self):
        """
        Map, Set, Promise, error types, list and object literals take their usual names.
        """
        body = Block([
            Declare('t1', Call(Name('Map'), [], construct=True)),
            Declare('t2', Call(Name('Set'), [], construct=True)),
            Declare('t3', Call(Name('Promise'), [], construct=True)),
            Declare('t4', Call(Name('TypeError'), [], construct=True)),
            Declare('t5', ArrayLiteral([])),
            Declare('t6', ObjectLiteral([])),
            Do(Call(Name('f'), [Name('t1'), Name('t2'), Name('t3'), Name('t4'), Name('t5'), Name('t6')])),
        ])
        rename_locals(body, [])
        self.assertEqual(
            render(body),
            'const map = new Map();\nconst set = new Set();\nconst promise = new Promise();\nconst error = new TypeError();\n'
            'const list = [];\nconst object = {};\nf(map, set, promise, error, list, object);',
        )

    def test_getter_call_names_its_result(self):
        """
        A call to a getter names the variable after what it gets.
        """
        body = Block([Declare('t1', Call(Member(Name('x'), 'getSomething'), [])), Do(Call(Name('f'), [Name('t1')]))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const something = x.getSomething();\nf(something);')

    def test_getter_with_single_letter_name_is_skipped(self):
        """
        A getter whose name would be one letter names nothing, so the pass terminates.
        """
        body = Block([Declare('t1', Call(Member(Name('x'), 'getF'), [])), Do(Call(Name('f'), [Name('t1')]))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const t1 = x.getF();\nf(t1);')

    def test_await_keeps_the_rule_of_the_awaited_value(self):
        """
        An awaited property read is named after the property.
        """
        body = Block([Declare('t1', Unary('await', Member(Name('x'), 'payload'))), Do(Call(Name('f'), [Name('t1')]))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const payload = await x.payload;\nf(payload);')

    def test_stored_variable_takes_the_key(self):
        """
        A variable stored under a key is named after the key.
        """
        body = Block([Declare('t1', Call(Name('f'), [])), Do(Assign(Member(Name('obj'), 'session'), Name('t1')))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const session = f();\nobj.session = session;')

    def test_generic_store_key_names_nothing(self):
        """
        A variable stored under a generic key such as key keeps its generated name.
        """
        body = Block([Declare('t1', Call(Name('f'), [])), Do(Assign(Member(Name('obj'), 'key'), Name('t1')))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const t1 = f();\nobj.key = t1;')

    def test_disagreeing_stores_name_nothing(self):
        """
        A variable stored under two different keys keeps its generated name.
        """
        body = Block([
            Declare('t1', Call(Name('f'), [])),
            Do(Assign(Member(Name('obj'), 'alpha'), Name('t1'))),
            Do(Assign(Member(Name('obj'), 'beta'), Name('t1'))),
        ])
        rename_locals(body, [])
        self.assertIn('const t1 = f();', render(body))

    def test_returned_join_variable_is_result(self):
        """
        A join variable that is only returned is named result and declared under that name.
        """
        body = Block([Declare('r_rax', None, 'let'), Do(Assign(Name('r_rax'), Name('a1'))), Return(Name('r_rax'))])
        parameters = rename_locals(body, ['a0', 'a1'])
        self.assertEqual(render(body), 'let result;\nresult = a1;\nreturn result;')
        self.assertEqual(parameters, ['a0', 'a1'])

    def test_parameter_read_as_raw_is_renamed(self):
        """
        A parameter that is returned is renamed in the parameter list and in its raw reads.
        """
        body = Block([Return(Raw('a0', pure=True))])
        parameters = rename_locals(body, ['a0'])
        self.assertEqual(parameters, ['result'])
        self.assertEqual(render(body), 'return result;')

    def test_loop_counter_is_named_by_nesting(self):
        """
        A join variable that only counts up and is compared by a loop's guard is named i.
        """
        body = Block([
            Declare('r_rsi', None, 'let'),
            Do(Assign(Name('r_rsi'), Literal(0))),
            Loop(Block([
                If(Binary('>=', Name('r_rsi'), Name('a0')), Block([Jump('break')])),
                Do(Assign(Name('r_rsi'), Binary('+', Name('r_rsi'), Literal(1)))),
            ])),
        ])
        rename_locals(body, ['a0'])
        self.assertEqual(
            render(body),
            'let i;\ni = 0;\nfor (;;) {\n  if (i >= a0) {\n    break;\n  }\n  i = i + 1;\n}',
        )

    def test_collisions_get_numeric_suffixes(self):
        """
        Names already used by the body, and names already given out, are never reused.
        """
        body = Block([
            Declare('t1', Call(Name('Map'), [], construct=True)),
            Declare('t2', Call(Name('Map'), [], construct=True)),
            Declare('t3', Call(Name('Map'), [], construct=True)),
            Do(Call(Name('map'), [Name('t1'), Name('t2'), Name('t3')])),
        ])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const map2 = new Map();\nconst map3 = new Map();\nconst map4 = new Map();\nmap(map2, map3, map4);')

    def test_renamed_names_keep_every_use(self):
        """
        Every declaration and read of a renamed variable gets the same new name.
        """
        body = Block([
            Declare('t1', Member(Name('x'), 'prop')),
            Block([Declare('t1', Member(Name('x'), 'prop'))]),
            Do(Call(Name('f'), [Name('t1')])),
        ])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const prop = x.prop;\nconst prop = x.prop;\nf(prop);')


class StatementPreservationTests(unittest.TestCase):
    """
    Renaming never drops or adds statements.
    """

    def test_every_statement_survives(self):
        """
        A body with branches, loops and copies keeps every printed line after renaming.
        """
        body = Block([
            Declare('r_rax', None, 'let'),
            Declare('t1', Member(Name('a0'), 'alpha')),
            If(Name('t1'), Block([
                Declare('t2', Call(Name('Map'), [], construct=True)),
                Do(Assign(Name('r_rax'), Name('t2'))),
            ]), Block([
                Declare('t3', ObjectLiteral([])),
                Do(Assign(Name('r_rax'), Name('t3'))),
            ])),
            Loop(Block([
                If(Binary('>=', Name('r_rax'), Name('a1')), Block([Jump('break')])),
                Do(Call(Raw('g', pure=True), [Raw('a0', pure=True)])),
            ])),
            Return(Name('r_rax')),
        ])
        before = line_count(body)
        statements = len(body.statements)
        rename_locals(body, ['a0', 'a1'])
        self.assertEqual(line_count(body), before)
        self.assertEqual(len(body.statements), statements)

    def test_used_variables_stay_used(self):
        """
        Renaming keeps every read attached to its declaration, so nothing becomes dead.
        """
        body = Block([Declare('t1', Member(Name('x'), 'prop')), Return(Name('t1'))])
        rename_locals(body, [])
        self.assertEqual(render(body), 'const prop = x.prop;\nreturn prop;')


if __name__ == '__main__':
    unittest.main()
