import collections
import unittest

from unbuned.bunaot.lift.facts import collect_facts
from unbuned.bunaot.lift.ir import Assign, Block, Call, Declare, Do, Function, Member, Name, ObjectLiteral, PLACEHOLDER, ReferenceStyle
from unbuned.bunaot.lift.layout import assign_modules, module_file
from unbuned.bunaot.lift.naming import choose_names, identifier
from unbuned.bunaot.lift.output import distinct_paths

FakeModule = collections.namedtuple('FakeModule', ['index', 'kind', 'path', 'raw'])
FakeInfo = collections.namedtuple('FakeInfo', ['name', 'trace', 'kind'])
FakeTrace = collections.namedtuple('FakeTrace', ['code_type'])
FakeKind = collections.namedtuple('FakeKind', ['is_commonjs_module'])
FakeClass = collections.namedtuple('FakeClass', ['constructor_function', 'members'])
FakeMember = collections.namedtuple('FakeMember', ['name', 'kind', 'function'])


class FakeFunctions(object):
    """
    Function tables with a few source functions and closures.
    """

    def __init__(self, records, sources, closure_first):
        """
        Hold the records.

        Args:
            records (dict): FunctionID to FakeInfo.
            sources (dict): Closure FunctionID to its source FunctionID.
            closure_first (int): First closure FunctionID.
        """
        self.records = records
        self.sources = sources
        self.closure_first = closure_first

    def function(self, function_id):
        """
        The record of a function.

        Args:
            function_id (int): FunctionID.

        Returns:
            FakeInfo: The record.
        """
        if function_id not in self.records:
            raise IndexError(function_id)
        return self.records[function_id]

    def source_function_of(self, function_id):
        """
        The source of a function.

        Args:
            function_id (int): FunctionID.

        Returns:
            int: The source FunctionID.
        """
        return self.sources.get(function_id, function_id)


class FakeObjects(object):
    """
    Object tables with classes.
    """

    def __init__(self, classes):
        """
        Hold the classes.

        Args:
            classes (list): FakeClass records.
        """
        self.classes = classes


class FakeContext(object):
    """
    Program tables for layout and naming.
    """

    def __init__(self, functions, modules, classes=()):
        """
        Hold the tables.

        Args:
            functions (FakeFunctions): Function tables.
            modules (list): FakeModule records.
            classes (iterable): FakeClass records.
        """
        self.functions = functions
        self.modules = modules
        self.objects = FakeObjects(list(classes))


def info(name=None, module_code=False):
    """
    A function record.

    Args:
        name (str): Recorded name.
        module_code (bool): Whether it holds a module's top-level code.

    Returns:
        FakeInfo: The record.
    """
    return FakeInfo(name, FakeTrace(3 if module_code else 0), FakeKind(False))


def build_context():
    """
    Two modules: a.js owns functions 0 to 2 and b.js owns 3 and 4; closure 10 runs function 4.

    Returns:
        FakeContext: The tables.
    """
    records = {0: info(module_code=True), 1: info('load'), 2: info(), 3: info(module_code=True), 4: info()}
    records[10] = info()
    functions = FakeFunctions(records, {10: 4}, 5)
    modules = [
        FakeModule(0, 'esm', 'B:\\~BUN\\root\\src\\a.js', {'flags': 0}),
        FakeModule(1, 'external', 'fs', {'flags': 0}),
        FakeModule(2, 'esm', 'B:\\~BUN\\root\\src\\b.js', {'flags': 0}),
    ]
    classes = [FakeClass(2, [FakeMember('render', 'Method', 4), FakeMember('size', 'Getter', 1)])]
    return FakeContext(functions, modules, classes)


class LayoutTests(unittest.TestCase):

    def test_module_paths_drop_the_bun_root(self):
        """
        Module paths lose the root of the bundled file system and stay inside the output directory.
        """
        self.assertEqual(module_file(FakeModule(0, 'esm', 'B:\\~BUN\\root\\src\\a.js', {})), 'modules/src/a.js')
        self.assertEqual(module_file(FakeModule(7, 'esm', '#7', {})), 'modules/module-7.js')
        self.assertEqual(module_file(FakeModule(1, 'esm', '/$bunfs/root/src/../x', {})), 'modules/src/x.js')

    def test_functions_belong_to_the_range_of_their_body(self):
        """
        Source functions belong to the module whose body is the last one below them, closures to their source.
        """
        placed = assign_modules(build_context(), {0: [], 1: [], 2: [], 3: [], 10: []})
        self.assertEqual(placed[1], 'modules/src/a.js')
        self.assertEqual(placed[2], 'modules/src/a.js')
        self.assertEqual(placed[3], 'modules/src/b.js')
        self.assertEqual(placed[4], 'modules/src/b.js')

    def test_paths_stay_distinct_without_case(self):
        """
        Paths that differ only in case get distinct names.
        """
        chosen = distinct_paths(['m/A.js', 'm/a.js'])
        self.assertEqual(len({path.lower() for path in chosen.values()}), 2)


class NamingTests(unittest.TestCase):

    def test_names_come_from_records_members_and_stores(self):
        """
        Recorded names win over member names, which win over the most common store name; parts take their source name.
        """
        context = build_context()
        names = choose_names(context, [1, 2, 3, 4, 10], [(3, 'start'), (3, 'start'), (3, 'other')])
        self.assertEqual(names[1], 'load')
        self.assertEqual(names[4], 'render')
        self.assertEqual(names[3], 'start')
        self.assertEqual(names[2], 'f2')
        self.assertEqual(names[10], 'render_part')

    def test_sources_take_the_name_of_their_closure(self):
        """
        A source function without a name takes the name its closure is stored under, and the closure becomes its part.
        """
        context = build_context()
        context.functions.sources[11] = 2
        context.functions.records[11] = info()
        names = choose_names(context, [2, 11], [(11, 'handler')])
        self.assertEqual((names[2], names[11]), ('handler', 'handler_part'))

    def test_shared_names_keep_the_function_number(self):
        """
        A name several functions share keeps each FunctionID.
        """
        context = build_context()
        names = choose_names(context, [2, 3], [(2, 'run'), (3, 'run')])
        self.assertEqual((names[2], names[3]), ('run_2', 'run_3'))

    def test_identifiers_are_valid(self):
        """
        Names become valid identifiers that are not reserved words.
        """
        self.assertEqual(identifier('get thing'), 'get_thing')
        self.assertEqual(identifier('class'), 'class_')
        self.assertEqual(identifier('9lives'), '_9lives')
        self.assertIsNone(identifier('***'))


class FactsTests(unittest.TestCase):

    def test_creates_calls_and_hints(self):
        """
        Closures used as values are created, direct callees are called, and named stores give hints.
        """
        body = Block([
            Do(Assign(Member(Name('exports'), 'parse'), Function(7))),
            Do(Assign(Name('t1'), ObjectLiteral([('render', Function(8))]))),
            Do(Call(Function(9), [Function(11)])),
        ])
        facts = collect_facts(body)
        self.assertEqual(facts['creates'], [7, 8, 11])
        self.assertEqual(facts['calls'], [9])
        self.assertEqual(sorted(facts['hints']), [(7, 'parse'), (8, 'render')])

    def test_local_names_give_no_hints(self):
        """
        A closure stored in a local the lifter named does not name the closure; a module variable does.
        """
        body = Block([
            Declare('result', None, 'let'),
            Do(Assign(Name('result'), Function(5))),
            Do(Assign(Name('handler'), Function(6))),
        ])
        self.assertEqual(collect_facts(body)['hints'], [(6, 'handler')])

    def test_placeholders_round_trip(self):
        """
        References print as placeholders that the writer replaces.
        """
        previous = ReferenceStyle.placeholders
        ReferenceStyle.placeholders = True
        try:
            text = Call(Function(42), []).render(0)
        finally:
            ReferenceStyle.placeholders = previous
        self.assertEqual(PLACEHOLDER.sub(lambda match: 'name' + match.group(1), text), 'name42()')


if __name__ == '__main__':
    unittest.main()
