"""
Expressions and statements of lifted code, and how they print as JavaScript.

Every node renders itself; `render` takes the precedence of the surrounding
context and adds parentheses only when the node binds more loosely.
"""

import json
import math
import re

PLACEHOLDER = re.compile('\x00([0-9]+)\x00')
SURROGATE = re.compile('[\ud800-\udfff]')
IDENTIFIER = re.compile(r'^[A-Za-z_$][A-Za-z0-9_$]*$')
RESERVED_WORDS = frozenset((
    'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger', 'default', 'delete', 'do', 'else',
    'export', 'extends', 'false', 'finally', 'for', 'function', 'if', 'import', 'in', 'instanceof', 'new',
    'null', 'return', 'super', 'switch', 'this', 'throw', 'true', 'try', 'typeof', 'var', 'void', 'while',
    'with', 'yield', 'let', 'static', 'enum', 'await', 'implements', 'package', 'protected', 'interface',
    'private', 'public',
))

PRECEDENCE_SEQUENCE = 1
PRECEDENCE_ASSIGN = 2
PRECEDENCE_CONDITIONAL = 3
PRECEDENCE_BINARY = {
    '??': 4, '||': 4, '&&': 5, '|': 6, '^': 7, '&': 8,
    '==': 9, '!=': 9, '===': 9, '!==': 9,
    '<': 10, '>': 10, '<=': 10, '>=': 10, 'instanceof': 10, 'in': 10,
    '<<': 11, '>>': 11, '>>>': 11,
    '+': 12, '-': 12, '*': 13, '/': 13, '%': 13, '**': 14,
}
PRECEDENCE_UNARY = 15
PRECEDENCE_POSTFIX = 16
PRECEDENCE_CALL = 17
PRECEDENCE_PRIMARY = 18


def is_identifier(text):
    """
    Whether text can stand as an identifier or a dotted property name.

    Args:
        text (str): Candidate name.

    Returns:
        bool: True for a plain identifier.
    """
    return isinstance(text, str) and bool(IDENTIFIER.match(text))


def quote(text):
    """
    Quote a string as a JavaScript string literal.

    Lone surrogates, which JavaScript strings may hold but UTF-8 cannot,
    are written as `\\u` escapes.

    Args:
        text (str): The string.

    Returns:
        str: The literal, in double quotes.
    """
    return SURROGATE.sub(escape_surrogate, json.dumps(text, ensure_ascii=False))


def escape_surrogate(match):
    """
    The escape of one surrogate code unit.

    Args:
        match (Match): A match of one surrogate.

    Returns:
        str: Its `\\uXXXX` escape.
    """
    return '\\u{:04x}'.format(ord(match.group()))


def wrap(text, inner, outer):
    """
    Parenthesize a rendering when it binds more loosely than its context.

    Args:
        text (str): Rendered node.
        inner (int): Precedence of the node.
        outer (int): Precedence the context requires.

    Returns:
        str: The text, parenthesized when needed.
    """
    return '({})'.format(text) if inner < outer else text


class Node(object):
    """
    Base of all expression nodes.
    """

    precedence = PRECEDENCE_PRIMARY
    pure = True

    def render(self, outer=0):
        """
        Render the node as JavaScript.

        Args:
            outer (int): Precedence required by the context.

        Returns:
            str: JavaScript text.
        """
        return wrap(self.text(), self.precedence, outer)

    def text(self):
        """
        Render the node without regard to context.

        Returns:
            str: JavaScript text.
        """
        raise NotImplementedError

    def __repr__(self):
        """
        Show the node as its JavaScript.

        Returns:
            str: Debug text.
        """
        return '<{} {}>'.format(type(self).__name__, self.text())


class Literal(Node):
    """
    A JavaScript literal: null, undefined, a boolean, a number or a string.
    """

    UNDEFINED = object()

    def __init__(self, value):
        """
        Hold a literal value.

        Args:
            value (object): None for null, `Literal.UNDEFINED`, bool, int, float or str.
        """
        self.value = value

    def text(self):
        """
        Render the literal.

        Returns:
            str: JavaScript text.
        """
        value = self.value
        if value is None:
            return 'null'
        if value is Literal.UNDEFINED:
            return 'undefined'
        if value is True:
            return 'true'
        if value is False:
            return 'false'
        if isinstance(value, str):
            return quote(value)
        if isinstance(value, float):
            if math.isnan(value):
                return 'NaN'
            if math.isinf(value):
                return 'Infinity' if value > 0 else '-Infinity'
            if value == int(value) and abs(value) < 1e21:
                return str(int(value)) if value or math.copysign(1, value) > 0 else '-0'
            return repr(value)
        return str(value)

    def render(self, outer=0):
        """
        Render the literal, parenthesizing negative numbers where needed.

        Args:
            outer (int): Precedence required by the context.

        Returns:
            str: JavaScript text.
        """
        text = self.text()
        if text.startswith('-') and outer >= PRECEDENCE_UNARY:
            return '({})'.format(text)
        return text


class Name(Node):
    """
    A variable, parameter or other bare name.
    """

    def __init__(self, name):
        """
        Hold a name.

        Args:
            name (str): The identifier.
        """
        self.name = name

    def text(self):
        """
        Render the name.

        Returns:
            str: The identifier.
        """
        return self.name


class Raw(Node):
    """
    Text that is not modeled, kept as an opaque primary expression.
    """

    pure = False

    def __init__(self, text_value, pure=False):
        """
        Hold opaque text.

        Args:
            text_value (str): JavaScript-like text.
            pure (bool): Whether evaluating it has no effect.
        """
        self.value = text_value
        self.pure = pure

    def text(self):
        """
        Render the text.

        Returns:
            str: The text as given.
        """
        return self.value


class Member(Node):
    """
    A property read `object.name` or `object[key]`.

    `size` is the width in bytes of the machine load the read stands for,
    or None when the read is not a load or its width is unknown.
    """

    precedence = PRECEDENCE_CALL
    pure = False
    size = None

    def __init__(self, target, key, optional=False):
        """
        Hold a property read.

        Args:
            target (Node): Object read from.
            key (Node or str): Property name or key expression.
            optional (bool): Whether the read is `?.`.
        """
        self.target = target
        self.key = key
        self.optional = optional

    def text(self):
        """
        Render the read.

        Returns:
            str: JavaScript text.
        """
        target = self.target.render(PRECEDENCE_CALL)
        if isinstance(self.target, Literal) and isinstance(self.target.value, (int, float)) and not isinstance(self.target.value, bool):
            target = '({})'.format(target)
        key = self.key
        if isinstance(key, str):
            if is_identifier(key):
                return '{}{}{}'.format(target, '?.' if self.optional else '.', key)
            key = Literal(key)
        if isinstance(key, Literal) and isinstance(key.value, str) and is_identifier(key.value):
            return '{}{}{}'.format(target, '?.' if self.optional else '.', key.value)
        return '{}{}[{}]'.format(target, '?.' if self.optional else '', key.render(0))


class Call(Node):
    """
    A call `callee(arguments)`, a construction `new callee(arguments)` or an optional call.
    """

    precedence = PRECEDENCE_CALL
    pure = False

    def __init__(self, callee, arguments, construct=False, optional=False):
        """
        Hold a call.

        Args:
            callee (Node): What is called.
            arguments (list): Argument nodes.
            construct (bool): Whether this is `new`.
            optional (bool): Whether this is `?.()`.
        """
        self.callee = callee
        self.arguments = list(arguments)
        self.construct = construct
        self.optional = optional

    def text(self):
        """
        Render the call.

        Returns:
            str: JavaScript text.
        """
        arguments = ', '.join(argument.render(PRECEDENCE_ASSIGN) for argument in self.arguments)
        callee = self.callee.render(PRECEDENCE_CALL)
        if self.construct:
            return 'new {}({})'.format(callee, arguments)
        return '{}{}({})'.format(callee, '?.' if self.optional else '', arguments)


class Unary(Node):
    """
    A prefix operator: `!x`, `-x`, `typeof x`, `void x`, `await x`, `delete x`, spread.
    """

    precedence = PRECEDENCE_UNARY

    def __init__(self, operator, operand):
        """
        Hold a prefix operation.

        Args:
            operator (str): The operator text.
            operand (Node): The operand.
        """
        self.operator = operator
        self.operand = operand
        self.pure = operator not in ('await', 'delete', 'yield', 'yield*') and operand.pure

    def text(self):
        """
        Render the operation.

        Returns:
            str: JavaScript text.
        """
        operator = self.operator
        separator = ' ' if operator[-1].isalpha() or operator.endswith('*') else ''
        return '{}{}{}'.format(operator, separator, self.operand.render(PRECEDENCE_UNARY))


class Binary(Node):
    """
    An infix operator.
    """

    def __init__(self, operator, left, right):
        """
        Hold an infix operation.

        Args:
            operator (str): The operator text.
            left (Node): Left operand.
            right (Node): Right operand.
        """
        self.operator = operator
        self.left = left
        self.right = right
        self.precedence = PRECEDENCE_BINARY.get(operator, PRECEDENCE_BINARY['+'])
        self.pure = left.pure and right.pure and operator not in ('in', 'instanceof')

    def text(self):
        """
        Render the operation.

        Returns:
            str: JavaScript text.
        """
        right_assoc = self.operator == '**'
        left = self.left.render(self.precedence + (1 if right_assoc else 0))
        right = self.right.render(self.precedence + (0 if right_assoc else 1))
        return '{} {} {}'.format(left, self.operator, right)


class Conditional(Node):
    """
    A conditional expression `test ? yes : no`.
    """

    precedence = PRECEDENCE_CONDITIONAL

    def __init__(self, test, yes, no):
        """
        Hold a conditional expression.

        Args:
            test (Node): The condition.
            yes (Node): Value when true.
            no (Node): Value when false.
        """
        self.test = test
        self.yes = yes
        self.no = no
        self.pure = test.pure and yes.pure and no.pure

    def text(self):
        """
        Render the expression.

        Returns:
            str: JavaScript text.
        """
        return '{} ? {} : {}'.format(self.test.render(PRECEDENCE_CONDITIONAL + 1), self.yes.render(PRECEDENCE_ASSIGN), self.no.render(PRECEDENCE_ASSIGN))


class ArrayLiteral(Node):
    """
    An array literal.
    """

    pure = False

    def __init__(self, elements):
        """
        Hold the elements.

        Args:
            elements (list): Element nodes; None for a hole.
        """
        self.elements = list(elements)
        self.pure = all(element is None or element.pure for element in self.elements)

    def text(self):
        """
        Render the literal.

        Returns:
            str: JavaScript text.
        """
        return '[{}]'.format(', '.join('' if element is None else element.render(PRECEDENCE_ASSIGN) for element in self.elements))


class ObjectLiteral(Node):
    """
    An object literal.
    """

    pure = False

    def __init__(self, entries):
        """
        Hold the entries.

        Args:
            entries (list): (key, value) pairs; key is a str or a Node, value a Node or None when unknown.
        """
        self.entries = list(entries)
        self.pure = all(value is None or value.pure for _, value in self.entries)

    def text(self):
        """
        Render the literal.

        Returns:
            str: JavaScript text.
        """
        if not self.entries:
            return '{}'
        parts = []
        for key, value in self.entries:
            if isinstance(key, str):
                key_text = key if is_identifier(key) else quote(key)
            else:
                key_text = '[{}]'.format(key.render(0))
            if value is None:
                parts.append(key_text)
            elif isinstance(value, Name) and value.name == key_text:
                parts.append(key_text)
            else:
                parts.append('{}: {}'.format(key_text, value.render(PRECEDENCE_ASSIGN)))
        return '{{ {} }}'.format(', '.join(parts))


class ReferenceStyle(object):
    """
    How function references print: by name, or as placeholders for names chosen later.

    A whole-program run prints every reference as a placeholder holding the
    FunctionID, so names can be chosen once all functions are lifted. A NUL
    character cannot occur elsewhere in printed code, since string literals
    escape control characters.
    """

    placeholders = False


def placeholder_of(function_id):
    """
    The placeholder printed for a function reference.

    Args:
        function_id (int): FunctionID.

    Returns:
        str: The placeholder.
    """
    return '\x00{}\x00'.format(function_id)


class Function(Node):
    """
    A reference to a compiled function, printed by name or as a closure.
    """

    pure = True

    def __init__(self, function_id, name=None, arrow=False):
        """
        Hold a function reference.

        Args:
            function_id (int): FunctionID.
            name (str): Name to print, when known.
            arrow (bool): Whether it is an arrow function.
        """
        self.function_id = function_id
        self.name = name
        self.arrow = arrow

    def text(self):
        """
        Render the reference.

        Returns:
            str: The function's printed name.
        """
        if ReferenceStyle.placeholders:
            return placeholder_of(self.function_id)
        return self.name or 'f{}'.format(self.function_id)


class Assign(Node):
    """
    An assignment expression `target = value` or a compound assignment.
    """

    precedence = PRECEDENCE_ASSIGN
    pure = False

    def __init__(self, target, value, operator='='):
        """
        Hold an assignment.

        Args:
            target (Node): Assigned place.
            value (Node): Assigned value.
            operator (str): `=` or a compound operator such as `+=`.
        """
        self.target = target
        self.value = value
        self.operator = operator

    def text(self):
        """
        Render the assignment.

        Returns:
            str: JavaScript text.
        """
        return '{} {} {}'.format(self.target.render(PRECEDENCE_CALL), self.operator, self.value.render(PRECEDENCE_ASSIGN))


class Statement(object):
    """
    Base of all statements.
    """

    def lines(self, indent):
        """
        Render the statement as indented lines.

        Args:
            indent (str): Indentation of this statement.

        Returns:
            list: Lines of JavaScript.
        """
        raise NotImplementedError


class Declare(Statement):
    """
    `const name = value;` or `let name = value;`.
    """

    def __init__(self, name, value, keyword='const'):
        """
        Hold a declaration.

        Args:
            name (str): Declared name.
            value (Node): Initial value, or None.
            keyword (str): `const`, `let` or `var`.
        """
        self.name = name
        self.value = value
        self.keyword = keyword

    def lines(self, indent):
        """
        Render the declaration.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        if self.value is None:
            return ['{}{} {};'.format(indent, self.keyword, self.name)]
        return ['{}{} {} = {};'.format(indent, self.keyword, self.name, self.value.render(PRECEDENCE_ASSIGN))]


class Do(Statement):
    """
    An expression statement.
    """

    def __init__(self, expression):
        """
        Hold the expression.

        Args:
            expression (Node): Evaluated for its effect.
        """
        self.expression = expression

    def lines(self, indent):
        """
        Render the statement.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        text = self.expression.render(0)
        if text.startswith('{') or text.startswith('function'):
            text = '({})'.format(text)
        return ['{}{};'.format(indent, text)]


class Return(Statement):
    """
    `return value;`.
    """

    def __init__(self, value=None):
        """
        Hold the returned value.

        Args:
            value (Node): Returned value, or None for a bare return.
        """
        self.value = value

    def lines(self, indent):
        """
        Render the statement.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        if self.value is None or (isinstance(self.value, Literal) and self.value.value is Literal.UNDEFINED):
            return ['{}return;'.format(indent)]
        return ['{}return {};'.format(indent, self.value.render(0))]


class Throw(Statement):
    """
    `throw value;`.
    """

    def __init__(self, value):
        """
        Hold the thrown value.

        Args:
            value (Node): Thrown value.
        """
        self.value = value

    def lines(self, indent):
        """
        Render the statement.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        return ['{}throw {};'.format(indent, self.value.render(0))]


class Note(Statement):
    """
    A block comment in the output, for facts that have no JavaScript form.
    """

    def __init__(self, text_value):
        """
        Hold the note.

        Args:
            text_value (str): Text of the note.
        """
        self.value = text_value

    def lines(self, indent):
        """
        Render the note.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        return ['{}/* {} */'.format(indent, self.value.replace('*/', '* /'))]


class Block(Statement):
    """
    A sequence of statements.
    """

    def __init__(self, statements=None):
        """
        Hold the statements.

        Args:
            statements (list): Statements in order.
        """
        self.statements = list(statements or [])

    def lines(self, indent):
        """
        Render every statement.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        out = []
        for statement in self.statements:
            out.extend(statement.lines(indent))
        return out


class If(Statement):
    """
    `if (test) { ... } else { ... }`.
    """

    def __init__(self, test, then, otherwise=None):
        """
        Hold the branches.

        Args:
            test (Node): Condition.
            then (Block): Statements when true.
            otherwise (Block): Statements when false, or None.
        """
        self.test = test
        self.then = then
        self.otherwise = otherwise

    def lines(self, indent):
        """
        Render the statement.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        inner = indent + '  '
        out = ['{}if ({}) {{'.format(indent, self.test.render(0))]
        out.extend(self.then.lines(inner))
        otherwise = self.otherwise
        while otherwise is not None and otherwise.statements:
            if len(otherwise.statements) == 1 and isinstance(otherwise.statements[0], If):
                nested = otherwise.statements[0]
                out.append('{}}} else if ({}) {{'.format(indent, nested.test.render(0)))
                out.extend(nested.then.lines(inner))
                otherwise = nested.otherwise
                continue
            out.append('{}}} else {{'.format(indent))
            out.extend(otherwise.lines(inner))
            break
        out.append('{}}}'.format(indent))
        return out


class Loop(Statement):
    """
    `while (test) { ... }`, or `for (;;) { ... }` without a test.
    """

    def __init__(self, body, test=None, label=None):
        """
        Hold the loop.

        Args:
            body (Block): Loop body.
            test (Node): Condition checked before each pass, or None.
            label (str): Label for breaks and continues from nested loops, or None.
        """
        self.body = body
        self.test = test
        self.label = label

    def lines(self, indent):
        """
        Render the loop.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        head = 'while ({})'.format(self.test.render(0)) if self.test is not None else 'for (;;)'
        if self.label:
            head = '{}: {}'.format(self.label, head)
        out = ['{}{} {{'.format(indent, head)]
        out.extend(self.body.lines(indent + '  '))
        out.append('{}}}'.format(indent))
        return out


class Jump(Statement):
    """
    `break`, `continue`, or a jump to a label that could not be structured.
    """

    def __init__(self, kind, label=None):
        """
        Hold the jump.

        Args:
            kind (str): `break`, `continue` or `goto`.
            label (str): Target label, or None.
        """
        self.kind = kind
        self.label = label

    def lines(self, indent):
        """
        Render the jump.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        if self.kind == 'goto':
            return ['{}/* goto {} */'.format(indent, self.label)]
        if self.label:
            return ['{}{} {};'.format(indent, self.kind, self.label)]
        return ['{}{};'.format(indent, self.kind)]


class Labeled(Statement):
    """
    A label marking a place that unstructured jumps reach.
    """

    def __init__(self, label):
        """
        Hold the label.

        Args:
            label (str): Label name.
        """
        self.label = label

    def lines(self, indent):
        """
        Render the label as a comment, since JavaScript cannot jump to it.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        return ['{}/* {}: */'.format(indent[:-2] if len(indent) >= 2 else indent, self.label)]


class TryCatch(Statement):
    """
    `try { ... } catch (name) { ... }`.
    """

    def __init__(self, body, handler, name='error'):
        """
        Hold the statement.

        Args:
            body (Block): Protected statements.
            handler (Block): Handler statements.
            name (str): Name bound to the caught value.
        """
        self.body = body
        self.handler = handler
        self.name = name

    def lines(self, indent):
        """
        Render the statement.

        Args:
            indent (str): Indentation.

        Returns:
            list: Lines of JavaScript.
        """
        inner = indent + '  '
        out = ['{}try {{'.format(indent)]
        out.extend(self.body.lines(inner))
        out.append('{}}} catch ({}) {{'.format(indent, self.name))
        out.extend(self.handler.lines(inner))
        out.append('{}}}'.format(indent))
        return out
