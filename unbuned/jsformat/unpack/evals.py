"""
Replace `eval` of constant code with the code itself.

`eval("...")`, `eval(unescape("..."))`, `eval(atob("..."))` and packed
`eval(function(p,a,c,k,e,d){...}(...))` used as statements are replaced by
the statements their argument decodes to, and `Function("...")()` and
`new Function("...")()` by a function expression called the same way. Short
Function payloads such as `return this` stay as they are: they read well as
strings, and in strict code an inlined function would change what `this` is.
Nothing runs: the argument has to be a constant the evaluator understands
and parse as JavaScript, or the call stays as it is.
"""

from ..errors import ParseError
from ..nodes import child_fields
from .packer import packed_source

MAX_DEPTH = 16
MIN_FUNCTION_PAYLOAD = 64
EVAL_NOTE = '/* unbuned: inlined from eval */'
FUNCTION_NOTE = '/* unbuned: inlined from Function */'


class EvalInliner(object):
    """
    Inlines constant eval payloads of one program.
    """

    def __init__(self, constants, bindings, parse, depth=0):
        """
        Set up an inliner.

        Args:
            constants (Constants): Constant evaluator.
            bindings (set): Every name a declaration in the program binds.
            parse (callable): Parser from source text to (Program, bindings).
            depth (int): Nesting of payloads already inlined.
        """
        self.constants = constants
        self.eval_free = 'eval' not in bindings
        self.function_free = 'Function' not in bindings
        self.parse = parse
        self.depth = depth
        self.changes = 0

    def run(self, node):
        """
        Inline payloads throughout a tree.

        Args:
            node (dict): The root node, changed in place.

        Returns:
            int: Number of payloads inlined.
        """
        if self.eval_free or self.function_free:
            self.visit(node)
        return self.changes

    def visit(self, node):
        """
        Inline payloads in a node's statement lists and below.

        Args:
            node (dict): The node.
        """
        for field in child_fields(node):
            value = node[field]
            if value is None:
                continue
            if value.__class__ is list:
                if value and value[0] is not None and value[0]['type'].endswith(('Statement', 'Declaration')):
                    node[field] = self.statements(value)
                else:
                    for item in value:
                        if item is not None:
                            self.visit(item)
            else:
                replacement = self.function_call(value)
                if replacement is not None:
                    node[field] = replacement
                    value = replacement
                self.visit(value)

    def statements(self, statements):
        """
        Inline the eval statements of a statement list.

        Args:
            statements (list): Statement nodes.

        Returns:
            list: The new list.
        """
        result = []
        for item in statements:
            inlined = self.eval_statement(item)
            if inlined is None:
                self.visit(item)
                result.append(item)
            else:
                result.extend(inlined)
        return result

    def payload(self, node):
        """
        Source code an eval or Function argument always holds.

        Args:
            node (dict): The argument.

        Returns:
            str: The source, or None.
        """
        text = self.constants.string(node)
        if text is not None:
            return text
        return packed_source(node, self.constants)

    def parse_payload(self, text):
        """
        Parse a payload and inline the payloads inside it.

        Args:
            text (str): The source.

        Returns:
            list: Its statements, or None when it does not parse or nests too deep.
        """
        if self.depth >= MAX_DEPTH:
            return None
        try:
            program, bindings = self.parse(text)
        except (ParseError, RecursionError):
            return None
        inner = EvalInliner(self.constants, bindings, self.parse, self.depth + 1)
        inner.run(program)
        self.changes += inner.changes
        return program['body']

    def eval_statement(self, node):
        """
        The statements an `eval(constant)` statement stands for.

        Args:
            node (dict): The statement.

        Returns:
            list: The statements, or None when it is not such a statement.
        """
        if not self.eval_free or node['type'] != 'ExpressionStatement':
            return None
        call = node['expression']
        if call['type'] != 'CallExpression' or call['optional'] or len(call['arguments']) != 1:
            return None
        callee = call['callee']
        if callee['type'] != 'Identifier' or callee['name'] != 'eval':
            return None
        text = self.payload(call['arguments'][0])
        if text is None:
            return None
        body = self.parse_payload(text)
        if body is None:
            return None
        self.changes += 1
        if not body:
            return [{'type': 'EmptyStatement', 'comments': (node.get('comments') or []) + [EVAL_NOTE]}]
        body[0]['comments'] = (node.get('comments') or []) + [EVAL_NOTE] + body[0].get('comments', [])
        return body

    def function_call(self, node):
        """
        The function expression call a `Function(constant)()` stands for.

        Args:
            node (dict): An expression.

        Returns:
            dict: The replacement CallExpression, or None.
        """
        if not self.function_free or node['type'] != 'CallExpression' or node['arguments']:
            return None
        maker = node['callee']
        if maker['type'] not in ('CallExpression', 'NewExpression') or len(maker['arguments']) != 1:
            return None
        if maker['callee']['type'] != 'Identifier' or maker['callee']['name'] != 'Function':
            return None
        text = self.payload(maker['arguments'][0])
        if text is None or len(text) < MIN_FUNCTION_PAYLOAD:
            return None
        body = self.parse_payload('(function () {\n' + text + '\n})')
        if body is None or len(body) != 1:
            return None
        self.changes += 1
        return {'type': 'CallExpression', 'callee': body[0]['expression'], 'arguments': [], 'optional': False,
                'comments': [FUNCTION_NOTE]}
