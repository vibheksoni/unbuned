"""
Generate the stub signature recipes of an engine build from its C++ source.

Each stub family of the engine has a `signatureOf<Family>` function in
`stubs/*.cpp` of oven-sh/WebKit's `Source/JavaScriptCore/aot`. The function
says which registers the stub takes its operands in, which register holds its
immediate, which register holds its result and whether it uses the calling
convention. Most of them only compose a few builders, such as
`callConventionSignature`, `StubSignature::withGPRResult`, a call to another
`signatureOf` function, or a call to a key builder like
`callMethodById(key.count())`. This tool evaluates that small language for
every family of one image format version and writes one recipe per family
to `unbuned/bunaot/lift/signatures_data_v<version>.py`. A family whose function uses
anything else gets no recipe, and the reason is written next to the others.
The source must be the engine commit that the engine tables of that version
were generated from.

Registers are not trusted from memory. Each named register the tool uses,
such as `thisGPR`, `calleeGPR` or `ownerOfHashTableGPR`, is looked up in the
source, and the tool refuses to run when its definition no longer matches.
The x86-64 numbers of the `StubRegister` values come from the
`stubRegistersOnX86_64` table, which the engine checks against its `gprOf`
switch. The four argument registers come from `GPRInfo::toArgumentRegister` on
System V, which is not part of the aot tree; they are confirmed on real call
sites by `tools/verify_stub_signatures.py` instead.

Usage:

    python tools/generate_stub_signatures.py --webkit <Source/JavaScriptCore/aot> --version 6
"""

import argparse
import collections
import os
import pprint
import re
import sys

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIRECTORY = os.path.join(REPOSITORY, 'unbuned', 'bunaot', 'lift')
MAX_DEPTH = 12
STUB_REGISTER_PREFIX = 'StubRegister::'
PREPROCESSOR = '\x23'
SIGNATURE_PREFIX = 'signatureOf'
NUMBER_OF_ARGUMENT_GPRS = 4

GPR_NAMES = (
    'rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi',
    'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15',
)
ARGUMENT_GPRS = ('rdi', 'rsi', 'rdx', 'rcx')

Operand = collections.namedtuple('Operand', ['role', 'register', 'condition'])
Recipe = collections.namedtuple(
    'Recipe',
    ['convention', 'operands', 'immediate', 'result', 'filled_front', 'moved_front', 'filled_body'],
)
Definition = collections.namedtuple('Definition', ['name', 'file', 'text', 'role', 'register'])
FIXED_DEFINITIONS = (
    Definition('thisGPR', 'stubs/AOTConvention.h', 'static constexpr GPRReg thisGPR = X86Registers::eax;', 'this', 'rax'),
    Definition('countGPR', 'stubs/AOTConvention.h', 'static constexpr GPRReg countGPR = X86Registers::r10;', 'count', 'r10'),
    Definition('calleeGPR', 'stubs/AOTConvention.h', 'static constexpr GPRReg calleeGPR = X86Registers::r8;', 'callee', 'r8'),
)
ALIAS_DEFINITIONS = (
    ('stubImmediateRegister', 'stubs/AOTStubRegisters.h', 'inline constexpr StubRegister stubImmediateRegister = StubRegister::T9;', 'immediate', 'T9'),
    ('slotNameRegister', 'stubs/AOTStubsPropertyProbes.h', 'inline constexpr StubRegister slotNameRegister = stubImmediateRegister;', 'immediate', 'stubImmediateRegister'),
    ('firstStubOperandRegister', 'stubs/AOTStubRegisters.h', 'inline constexpr StubRegister firstStubOperandRegister = StubRegister::R0;', 'firstStubOperand', 'R0'),
    ('receiverAtSiteRegister', 'stubs/AOTStubRegisters.h', 'inline constexpr StubRegister receiverAtSiteRegister = StubRegister::A2;', 'receiverAtSite', 'A2'),
)
OWNER_DEFINITION = (
    'ownerOfHashTableGPR',
    'stubs/AOTStubsHashTables.h',
    'inline constexpr GPRReg ownerOfHashTableGPR = hashTableRegisterPlan.owner ? gprOf(*hashTableRegisterPlan.owner) : thisGPR;',
)
ARGUMENT_DEFINITIONS = (
    'stubs/AOTConvention.h',
    'constexpr GPRReg argumentGPR(unsigned index) { return GPRInfo::toArgumentRegister(index); }',
    'static constexpr unsigned numberOfArgumentGPRs = 4;',
)
CONDITION_ALWAYS = 'isX86_64()'
CONDITION_TABLE_METHOD = re.compile(r'tableMethodOf\(key\)\s*==\s*TableMethod::(\w+)')
TABLE_METHOD_ORDER = (
    'MapDelete', 'MapGet', 'MapHas', 'MapSet', 'SetAdd', 'SetDelete', 'SetHas',
)


class UnsupportedSignature(Exception):
    """
    Raised when a signature function uses a construct the tool does not evaluate.
    """

    def __init__(self, reason):
        """
        Keep the reason the function is left without a recipe.

        Args:
            reason (str): What the tool could not evaluate.
        """
        Exception.__init__(self, reason)
        self.reason = reason


class Signature(object):
    """
    The part of a `StubSignature` that a recipe records.
    """

    def __init__(self, convention=False, operands=(), immediate=None, result=None):
        """
        Start a signature with its operands and immediate.

        Args:
            convention (bool): Whether the stub uses the calling convention.
            operands (tuple): Operands as `Operand` tuples, in order.
            immediate (Operand|None): The register that holds the immediate.
            result (str|None): The result kind, such as `GPR`.
        """
        self.convention = convention
        self.operands = tuple(operands)
        self.immediate = immediate
        self.result = result
        self.filled_front = None
        self.moved_front = None
        self.filled_body = None

    def copy(self):
        """
        Copy the signature so that a combinator can change the copy.

        Returns:
            Signature: A new signature with the same fields.
        """
        clone = Signature(self.convention, self.operands, self.immediate, self.result)
        clone.filled_front = self.filled_front
        clone.moved_front = self.moved_front
        clone.filled_body = self.filled_body
        return clone

    def recipe(self):
        """
        Give the recipe that the data module stores for this signature.

        Returns:
            Recipe: The recipe, with the operands as tuples.
        """
        return Recipe(
            self.convention,
            tuple(operand_tuple(operand) for operand in self.operands),
            None if self.immediate is None else operand_tuple(self.immediate),
            self.result,
            None if self.filled_front is None else operand_tuple(self.filled_front),
            None if self.moved_front is None else operand_tuple(self.moved_front),
            None if self.filled_body is None else operand_tuple(self.filled_body),
        )


def operand_tuple(operand):
    """
    Render an operand with its condition as a tuple, as the data module stores it.

    Args:
        operand (Operand): The role, the register and the condition token, or None.

    Returns:
        tuple: `(role, register, condition)`, where the condition is None or `(kind, value)`.
    """
    condition = operand.condition
    if condition is not None:
        kind, value = condition.split(':', 1)
        condition = (kind, value)
    return (operand.role, operand.register, condition)


def read_text(path):
    """
    Read a source file as text.

    Args:
        path (str): Path of the file.

    Returns:
        str: The contents, with characters that are not UTF-8 replaced.
    """
    with open(path, 'r', encoding='utf-8', errors='replace') as handle:
        return handle.read()


def normalize(text):
    """
    Collapse the whitespace of a piece of source so that layout does not matter.

    Args:
        text (str): Source text.

    Returns:
        str: The text with every run of whitespace replaced by one space.
    """
    return ' '.join(text.split())


def source_files(webkit):
    """
    List the C++ and header files of the stub sources.

    Args:
        webkit (str): The `Source/JavaScriptCore/aot` directory.

    Returns:
        list: Paths of the `.cpp` and `.h` files under `stubs`, sorted.
    """
    stubs = os.path.join(webkit, 'stubs')
    names = sorted(os.listdir(stubs))
    return [os.path.join(stubs, name) for name in names if name.endswith(('.cpp', '.h'))]


def find_matching(text, index, opening, closing):
    """
    Find the bracket that closes the one at an index.

    Args:
        text (str): Text that holds the brackets.
        index (int): Position of the opening bracket.
        closing (str): The closing bracket character, such as `)` or `}`.
        opening (str): The opening bracket character, such as `(` or `{`.

    Returns:
        int: Position of the matching closing bracket.

    Raises:
        UnsupportedSignature: When the brackets do not balance.
    """
    depth = 0
    position = index
    while position < len(text):
        character = text[position]
        if character == opening:
            depth += 1
        elif character == closing:
            depth -= 1
            if depth == 0:
                return position
        position += 1
    raise UnsupportedSignature('unbalanced {} at {}'.format(opening, index))


def split_arguments(text):
    """
    Split the arguments of a call at its top-level commas.

    Args:
        text (str): The text between the parentheses of a call.

    Returns:
        list: The arguments, stripped, without empty ones.
    """
    arguments = []
    depth = 0
    current = ''
    for character in text:
        if character in '({[':
            depth += 1
        elif character in ')}]':
            depth -= 1
        if character == ',' and depth == 0:
            arguments.append(current.strip())
            current = ''
        else:
            current += character
    if current.strip():
        arguments.append(current.strip())
    return arguments


def split_statements(text):
    """
    Split a function body into statements, blocks and conditionals.

    Args:
        text (str): The text inside the braces of a function body.

    Returns:
        list: Tuples of `('statement', text)`, `('block', items)` or
        `('if', condition, then_items)`.

    Raises:
        UnsupportedSignature: For preprocessor lines, loops, else branches or unbalanced text.
    """
    items = []
    position = 0
    length = len(text)
    while position < length:
        while position < length and text[position].isspace():
            position += 1
        if position >= length:
            break
        if text[position] == PREPROCESSOR:
            raise UnsupportedSignature('preprocessor line in a body')
        if text[position] == '{':
            closing = find_matching(text, position, '{', '}')
            items.append(('block', split_statements(text[position + 1:closing])))
            position = closing + 1
            continue
        if re.match(r'if\s', text[position:]) or re.match(r'if\s*\(', text[position:]):
            match = re.match(r'if\s+(constexpr\s+)?\(', text[position:])
            if match is None:
                raise UnsupportedSignature('malformed if')
            open_at = position + match.end() - 1
            close_at = find_matching(text, open_at, '(', ')')
            condition = normalize(text[open_at + 1:close_at])
            position = close_at + 1
            while position < length and text[position].isspace():
                position += 1
            if position < length and text[position] == '{':
                closing = find_matching(text, position, '{', '}')
                body = split_statements(text[position + 1:closing])
                position = closing + 1
            else:
                end = text.index(';', position)
                body = split_statements(text[position:end + 1])
                position = end + 1
            following = re.match(r'\s*else\b', text[position:])
            if following is not None:
                raise UnsupportedSignature('else branch')
            items.append(('if', condition, body))
            continue
        if re.match(r'(for|while|switch)\b', text[position:]):
            raise UnsupportedSignature('loop or switch in a body')
        end = statement_end(text, position)
        items.append(('statement', normalize(text[position:end])))
        position = end + 1
    return items


def statement_end(text, position):
    """
    Find the semicolon that ends the statement at a position.

    Args:
        text (str): Text that holds the statement.
        position (int): Where the statement starts.

    Returns:
        int: Position of the semicolon that ends the statement.

    Raises:
        UnsupportedSignature: When no semicolon ends the statement.
    """
    depth = 0
    for index in range(position, len(text)):
        character = text[index]
        if character in '({[':
            depth += 1
        elif character in ')}]':
            depth -= 1
        elif character == ';' and depth == 0:
            return index
    raise UnsupportedSignature('statement without a semicolon')


def function_bodies(sources):
    """
    Collect the bodies of the `StubSignature` functions of the sources.

    Args:
        sources (dict): Map of file name to file text.

    Returns:
        dict: Map of function name to `(parameters, body text, file name)`.
    """
    head = re.compile(r'^(?:static\s+)?(?:inline\s+)?StubSignature\s+(\w+)\s*\(([^)]*)\)\s*(?:const\s*)?', re.M)
    bodies = {}
    for name, text in sources.items():
        for match in head.finditer(text):
            after = match.end()
            stripped = text[after:].lstrip()
            if not stripped.startswith('{'):
                continue
            opening = after + (len(text[after:]) - len(stripped))
            closing = find_matching(text, opening, '{', '}')
            bodies.setdefault(match.group(1), (match.group(2).strip(), text[opening + 1:closing], name))
    return bodies


def key_builders(sources):
    """
    Collect the `StubKey` builders of the sources, such as `callValue(count)`.

    Args:
        sources (dict): Map of file name to file text.

    Returns:
        dict: Map of builder name to `(parameter names, family name, count expression)`.
    """
    pattern = re.compile(r'constexpr\s+StubKey\s+(\w+)\s*\(([^)]*)\)\s*\{\s*return\s+([^;]+);\s*\}')
    builders = {}
    for text in sources.values():
        for match in pattern.finditer(text):
            parameters = [part.split('=')[0].split()[-1] for part in split_arguments(match.group(2))]
            expression = match.group(3)
            if ' ? ' in expression:
                expression = expression.split(' : ', 1)[1]
            family = re.search(r'StubFamily::(\w+)', expression)
            if family is None:
                continue
            count = re.search(r'withCount\(\s*(\w+)\s*\)', expression)
            count_expression = None
            if count is not None:
                count_expression = 'key' if count.group(1) in parameters else int(count.group(1)) if count.group(1).isdigit() else None
            builders.setdefault(match.group(1), (parameters, family.group(1), count_expression))
    return builders


class Evaluator(object):
    """
    Evaluates signature functions of the engine source into recipes.
    """

    def __init__(self, functions, builders, registers):
        """
        Hold the parsed source that the evaluation reads.

        Args:
            functions (dict): Map of function name to `(parameters, body, file)`.
            builders (dict): Map of key builder name to `(parameters, family, count)`.
            registers (dict): Map of `StubRegister` name to x86-64 register name, or None.
        """
        self.functions = functions
        self.builders = builders
        self.registers = registers
        self.depth = 0

    def family_signature(self, family_name, count):
        """
        Evaluate the signature function of one family.

        Args:
            family_name (str): Family name, without the `signatureOf` prefix.
            count (str|int): The count of the key, `key` when it is the key being evaluated.

        Returns:
            Signature: The evaluated signature.

        Raises:
            UnsupportedSignature: When the family has no signature function or it is not evaluated.
        """
        return self.call_function(SIGNATURE_PREFIX + family_name, count)

    def call_function(self, name, count):
        """
        Evaluate a `StubSignature` function with a key of the given count.

        Args:
            name (str): Function name, such as `signatureOfCallValue`.
            count (str|int): The count of the key that the function receives.

        Returns:
            Signature: The evaluated signature.

        Raises:
            UnsupportedSignature: When the function is missing or uses an unsupported construct.
        """
        if name not in self.functions:
            raise UnsupportedSignature('no function {}'.format(name))
        if self.depth > MAX_DEPTH:
            raise UnsupportedSignature('signature delegation is too deep')
        self.depth += 1
        try:
            _, body, _ = self.functions[name]
            current, returned = self.run(split_statements(body), None, None)
        finally:
            self.depth -= 1
        if returned is None:
            raise UnsupportedSignature('{} returns no signature'.format(name))
        return returned

    def run(self, items, signature, condition):
        """
        Run the statements of a body, keeping the signature that they build.

        Args:
            items (list): Statements as `split_statements` returns them.
            signature (Signature|None): The signature so far, None before its declaration.
            condition (str|None): Condition under which the operands of these statements apply.

        Returns:
            tuple: The signature the body leaves in its variable, and the value of the first return, or None.

        Raises:
            UnsupportedSignature: When a statement has no evaluation.
        """
        current = signature
        for item in items:
            if item[0] == 'block':
                current, returned = self.run(item[1], current, condition)
            elif item[0] == 'if':
                nested = self.condition_of(item[1])
                current, returned = self.run(item[2], current, nested if nested is not None else condition)
            else:
                current, returned = self.statement(item[1], current, condition)
            if returned is not None:
                return current, returned
        return current, None

    def condition_of(self, text):
        """
        Read the condition of an `if` in a body.

        Args:
            text (str): The condition text, without the parentheses.

        Returns:
            str|None: A condition token such as `table_method:MapSet`, or None when the condition always holds.

        Raises:
            UnsupportedSignature: For conditions the tool does not evaluate.
        """
        if text == CONDITION_ALWAYS or text == 'constexpr ' + CONDITION_ALWAYS:
            return None
        match = CONDITION_TABLE_METHOD.fullmatch(text)
        if match is not None:
            return 'table_method:' + match.group(1)
        raise UnsupportedSignature('condition {}'.format(text))

    def statement(self, text, signature, condition):
        """
        Run one statement of a body.

        Args:
            text (str): The statement without its semicolon.
            signature (Signature|None): The signature so far.
            condition (str|None): Condition under which the operands apply.

        Returns:
            tuple: The signature after the statement and a value the body returns, or None.

        Raises:
            UnsupportedSignature: For statements the tool does not evaluate.
        """
        if text.startswith(('static_assert', 'RELEASE_ASSERT', 'ASSERT')):
            return signature, None
        match = re.fullmatch(r'return\s+(.+)', text)
        if match is not None:
            if match.group(1) == 'signature' and signature is not None:
                return signature, signature
            return signature, self.evaluate(match.group(1), condition)
        match = re.fullmatch(r'StubSignature\s+signature\s*(?:=\s*(.+))?', text)
        if match is not None:
            if match.group(1) is None:
                return Signature(), None
            return self.evaluate(match.group(1), condition), None
        match = re.fullmatch(r'signature\s*=\s*(.+)', text)
        if match is not None and signature is not None:
            return self.evaluate(match.group(1), condition), None
        if signature is None:
            raise UnsupportedSignature('statement before the signature is declared')
        match = re.fullmatch(r'signature\.addOperand\((.+)\)', text)
        if match is not None:
            operand = self.register(match.group(1), condition)
            signature.operands = signature.operands + (operand,)
            return signature, None
        match = re.fullmatch(r'signature\.(immediate|filledOutOfResultInFront|movedIntoResultInFront)\s*=\s*(.+)', text)
        if match is not None:
            value = self.register(match.group(2), None)
            field = {
                'immediate': 'immediate',
                'filledOutOfResultInFront': 'filled_front',
                'movedIntoResultInFront': 'moved_front',
            }[match.group(1)]
            setattr(signature, field, value)
            return signature, None
        match = re.fullmatch(r'signature\.result\s*=\s*StubResult::(\w+)', text)
        if match is not None:
            signature.result = match.group(1)
            return signature, None
        raise UnsupportedSignature('statement {}'.format(text[:80]))

    def evaluate(self, text, condition):
        """
        Evaluate an expression that yields a signature.

        Args:
            text (str): The expression.
            condition (str|None): Condition under which the operands of the result apply.

        Returns:
            Signature: The signature the expression denotes.

        Raises:
            UnsupportedSignature: When the expression is outside the evaluated forms.
        """
        text = normalize(text)
        match = re.fullmatch(r'(.+)\.(withoutHead|withItsHeadInFrontOfBody)\(\s*\)', text)
        if match is not None:
            inner = self.evaluate(match.group(1), condition).copy()
            if match.group(2) == 'withoutHead':
                inner.filled_front = None
                inner.moved_front = None
                inner.filled_body = None
            else:
                inner.filled_body = inner.filled_front
            return inner
        if text == 'callConventionSignatureWithCount()':
            return Signature(True, (Operand('count', 'r10', None),), None, 'GPR')
        match = re.fullmatch(r'callConventionSignature\(\s*\{(.*)\}\s*\)', text)
        if match is not None:
            operands = tuple(self.register(item, condition) for item in split_arguments(match.group(1)))
            return Signature(True, operands, None, 'GPR')
        match = re.fullmatch(r'StubSignature::withGPRResult\(\s*\{(.*)\}\s*\)', text)
        if match is not None:
            operands = tuple(self.register(item, condition) for item in split_arguments(match.group(1)))
            return Signature(False, operands, None, 'GPR')
        if text == 'StubSignature()':
            return Signature()
        match = re.fullmatch(r'signatureOf\((.+)\)', text)
        if match is not None:
            family_name, count = self.builder_call(match.group(1))
            return self.family_signature(family_name, count)
        match = re.fullmatch(r'(signatureOf\w+)\((.*)\)', text)
        if match is not None and match.group(1) in self.functions:
            arguments = split_arguments(match.group(2))
            if len(arguments) != 1 or arguments[0] != 'key':
                raise UnsupportedSignature('delegation with arguments {}'.format(match.group(2)))
            return self.call_function(match.group(1), 'key')
        raise UnsupportedSignature('expression {}'.format(text[:80]))

    def builder_call(self, text):
        """
        Evaluate a key builder call such as `callMethodById(key.count())`.

        Args:
            text (str): The call, with its arguments.

        Returns:
            tuple: The family name and the count of the key the call makes.

        Raises:
            UnsupportedSignature: When the call is not a known builder with a known count.
        """
        match = re.fullmatch(r'(\w+)\((.*)\)', normalize(text))
        if match is None or match.group(1) not in self.builders:
            raise UnsupportedSignature('builder {}'.format(text[:80]))
        parameters, family, count_expression = self.builders[match.group(1)]
        arguments = split_arguments(match.group(2))
        if count_expression is None:
            raise UnsupportedSignature('builder {} without a count'.format(match.group(1)))
        if count_expression == 'key':
            if not arguments:
                raise UnsupportedSignature('builder {} without arguments'.format(match.group(1)))
            count = self.count_argument(arguments[0])
        else:
            count = count_expression
        return family, count

    def count_argument(self, text):
        """
        Read the count argument of a builder call.

        Args:
            text (str): The argument, `key.count()` or a number.

        Returns:
            str|int: `key` for the count of the key being evaluated, or the number.

        Raises:
            UnsupportedSignature: For any other argument.
        """
        if text in ('key.count()', 'key.count'):
            return 'key'
        if text.isdigit():
            return int(text)
        raise UnsupportedSignature('count argument {}'.format(text))

    def register(self, text, condition):
        """
        Resolve a register expression, such as `gprOf(calleeGPR)` or `thisGPR`.

        Args:
            text (str): The expression.
            condition (str|None): Condition under which the operand applies.

        Returns:
            Operand: The role, the x86-64 register and the condition.

        Raises:
            UnsupportedSignature: When the expression does not name a known register.
        """
        text = normalize(text)
        match = re.fullmatch(r'gprOf\((.+)\)', text)
        if match is not None:
            text = match.group(1).strip()
        if text.startswith('*'):
            raise UnsupportedSignature('dereferenced register {}'.format(text))
        role, register = self.named(text)
        return Operand(role, register, condition)

    def named(self, text):
        """
        Look up the role and the register of a named register or a `StubRegister`.

        Args:
            text (str): A `StubRegister::X` value, a register constant or `argumentGPR(n)`.

        Returns:
            tuple: The role and the x86-64 register name.

        Raises:
            UnsupportedSignature: When the name is unknown or has no register.
        """
        if text.startswith(STUB_REGISTER_PREFIX):
            name = text[len(STUB_REGISTER_PREFIX):]
            return name, self.stub_register(name)
        match = re.fullmatch(r'argumentGPR\((\d+)\)', text)
        if match is not None:
            index = int(match.group(1))
            if index >= NUMBER_OF_ARGUMENT_GPRS:
                raise UnsupportedSignature('argument {} is on the stack'.format(index))
            return 'argument{}'.format(index), ARGUMENT_GPRS[index]
        if text in FIXED_NAMES:
            definition = FIXED_NAMES[text]
            return definition.role, definition.register
        if text == 'ownerOfHashTableGPR':
            return 'owner', self.registers['$owner']
        if text in ALIAS_NAMES:
            role, target = ALIAS_NAMES[text]
            if target[:1].isupper():
                return role, self.stub_register(target)
            return role, self.named(target)[1]
        raise UnsupportedSignature('register {}'.format(text))

    def stub_register(self, name):
        """
        Give the x86-64 register of a `StubRegister` value.

        Args:
            name (str): The value's name, such as `T9`.

        Returns:
            str: The register name.

        Raises:
            UnsupportedSignature: When the value has no x86-64 register.
        """
        register = self.registers.get(name)
        if register is None:
            raise UnsupportedSignature('StubRegister {} has no x86-64 register'.format(name))
        return register

    def evaluate_all(self, names):
        """
        Evaluate the signature function of every named family.

        Args:
            names (list): Family names.

        Returns:
            tuple: A dict of recipes by family name and a dict of reasons by family name.
        """
        recipes = {}
        reasons = {}
        for name in names:
            try:
                recipes[name] = self.family_signature(name, 'key').recipe()
            except UnsupportedSignature as failure:
                reasons[name] = failure.reason
        return recipes, reasons


FIXED_NAMES = dict((definition.name, definition) for definition in FIXED_DEFINITIONS)
ALIAS_NAMES = dict((name, (role, target)) for name, _, _, role, target in ALIAS_DEFINITIONS)


def check_definitions(webkit, sources):
    """
    Check that every register definition the tool relies on is in the source.

    Args:
        webkit (str): The `Source/JavaScriptCore/aot` directory.
        sources (dict): Map of file name to file text, keyed by the path relative to `webkit`.

    Raises:
        SystemExit: When a definition is missing, so the generation stops.
    """
    expected = [(definition.file, definition.text) for definition in FIXED_DEFINITIONS]
    expected += [(file, text) for _, file, text, _, _ in ALIAS_DEFINITIONS]
    expected.append((OWNER_DEFINITION[1], OWNER_DEFINITION[2]))
    expected += [(ARGUMENT_DEFINITIONS[0], ARGUMENT_DEFINITIONS[1]), (ARGUMENT_DEFINITIONS[0], ARGUMENT_DEFINITIONS[2])]
    for file, text in expected:
        body = normalize(sources.get(file, ''))
        if normalize(text) not in body:
            sys.exit('definition not found in {}: {}'.format(file, text))


def stub_register_map(sources):
    """
    Map each `StubRegister` value to its x86-64 register, from the engine's table.

    Args:
        sources (dict): Map of file name to file text.

    Returns:
        dict: Map of value name to register name, or None for a value without a register.
    """
    text = sources['stubs/AOTStubRegisters.h']
    names_match = re.search(r'enum class StubRegister : uint8_t \{([^}]*)\}', text)
    table_match = re.search(r'stubRegistersOnX86_64\s*\{([^}]*)\}', text)
    names = [name.strip() for name in names_match.group(1).split(',') if name.strip()]
    numbers = [item.strip() for item in table_match.group(1).split(',') if item.strip()]
    if len(names) != len(numbers):
        sys.exit('StubRegister and its x86-64 table differ in length')
    mapping = {}
    for name, number in zip(names, numbers):
        mapping[name] = GPR_NAMES[int(number)] if number.isdigit() else None
    return mapping


def owner_register(sources, registers):
    """
    Resolve the register of the hash table owner from the x86-64 hash table plan.

    Args:
        sources (dict): Map of file name to file text.
        registers (dict): Map of `StubRegister` names to x86-64 registers.

    Returns:
        str: The owner's register name.

    Raises:
        SystemExit: When the plan does not name an owner.
    """
    match = re.search(r'\x23if CPU\(X86_64\)\s*\{([^}]*)\}', sources['stubs/AOTStubsHashTables.h'])
    if match is None:
        sys.exit('no x86-64 hash table plan')
    fields = [item.strip() for item in match.group(1).split(',')]
    if len(fields) < 7 or not fields[6].startswith(STUB_REGISTER_PREFIX):
        sys.exit('hash table plan has no owner')
    return registers[fields[6][len(STUB_REGISTER_PREFIX):]]


def load_sources(webkit):
    """
    Read every stub source file, keyed by its path relative to the aot directory.

    Args:
        webkit (str): The `Source/JavaScriptCore/aot` directory.

    Returns:
        dict: Map of relative path to text.
    """
    sources = {}
    for path in source_files(webkit):
        relative = os.path.relpath(path, webkit).replace(os.sep, '/')
        sources[relative] = read_text(path)
    return sources


def engine_tables(version):
    """
    Give the engine tables of one format version, which name its families and its engine commit.

    Args:
        version (int): Image format version.

    Returns:
        EngineTables: The tables of the version.
    """
    sys.path.insert(0, REPOSITORY)
    from unbuned.bunaot.engine import tables_for

    return tables_for(version)


def family_names(version):
    """
    List the stub family names of the engine tables of one format version.

    Args:
        version (int): Image format version.

    Returns:
        list: Family names in the engine's enum order.
    """
    return [family.name for family in engine_tables(version).stub_families]


def engine_commit(version):
    """
    Read the engine commit that the family tables of one format version were generated from.

    Args:
        version (int): Image format version.

    Returns:
        str: The commit.
    """
    return engine_tables(version).commit


def build_module(recipes, reasons, commit, webkit_path, version):
    """
    Render the data module that `bunaot.lift.signatures` loads for one format version.

    Args:
        recipes (dict): Recipes by family name.
        reasons (dict): Reasons for the families without a recipe.
        commit (str): Engine commit the source is pinned to.
        webkit_path (str): Path of the source directory, recorded in the header.
        version (int): Image format version the recipes belong to.

    Returns:
        str: The module text.
    """
    lines = [
        '"""',
        'Stub signature recipes of image format {}, generated by tools/generate_stub_signatures.py.'.format(version),
        '',
        'Do not edit this file by hand: run the generator again to change it. The recipes come',
        'from the `signatureOf` functions of oven-sh/WebKit at commit {}.'.format(commit),
        'The source read was {}.'.format(webkit_path),
        '',
        'A recipe is a tuple of convention, operands, immediate, result, filled_front, moved_front',
        'and filled_body. An operand is (role, register, condition), where the condition is None',
        'or a tuple such as ("table_method", "MapSet") that holds for some keys only.',
        '"""',
        '',
        'ENGINE_COMMIT = {!r}'.format(commit),
        'TABLE_METHODS = {!r}'.format(TABLE_METHOD_ORDER),
        '',
        'UNRESOLVED = {',
    ]
    for name in sorted(reasons):
        lines.append('    {!r}: {!r},'.format(name, reasons[name]))
    lines.append('}')
    lines.append('')
    lines.append('RECIPES = {')
    for name in sorted(recipes):
        rendered = pprint.pformat(tuple(recipes[name]), width=100, indent=4, compact=False)
        lines.append('    {!r}: {},'.format(name, rendered.replace('\n', '\n    ')))
    lines.append('}')
    return '\n'.join(lines) + '\n'


def parse_arguments(argv):
    """
    Read the command line.

    Args:
        argv (list): Arguments after the program name.

    Returns:
        argparse.Namespace: The options, with `webkit`, `version` and `output`.
    """
    parser = argparse.ArgumentParser(description='Generate the stub signature recipes from the engine source.')
    parser.add_argument('--webkit', required=True, help='Source/JavaScriptCore/aot of oven-sh/WebKit')
    parser.add_argument('--version', type=int, required=True, help='the image format version')
    parser.add_argument('--output', default=None, help='module to write, bunaot/lift/signatures_data_v<version>.py by default')
    parser.add_argument('--stdout', action='store_true', help='print the module instead of writing it')
    return parser.parse_args(argv)


def main(argv):
    """
    Read the engine source, evaluate every family and write the recipe module.

    Args:
        argv (list): Arguments after the program name.

    Returns:
        int: Zero when the module was written.
    """
    options = parse_arguments(argv)
    webkit = os.path.abspath(options.webkit)
    sources = load_sources(webkit)
    check_definitions(webkit, sources)
    registers = stub_register_map(sources)
    registers['$owner'] = owner_register(sources, registers)
    functions = function_bodies(sources_by_name(sources))
    builders = key_builders(sources_by_name(sources))
    evaluator = Evaluator(functions, builders, registers)
    names = family_names(options.version)
    recipes, reasons = evaluator.evaluate_all(names)
    commit = engine_commit(options.version)
    module = build_module(recipes, reasons, commit, 'Source/JavaScriptCore/aot/stubs', options.version)
    if options.stdout:
        sys.stdout.write(module)
        return 0
    output = options.output or os.path.join(OUTPUT_DIRECTORY, 'signatures_data_v{}.py'.format(options.version))
    with open(output, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(module)
    sys.stdout.write('recipes {} unresolved {}\n'.format(len(recipes), len(reasons)))
    return 0


def sources_by_name(sources):
    """
    Re-key the source texts by their bare file names, as the function index expects.

    Args:
        sources (dict): Map of relative path to text.

    Returns:
        dict: Map of bare file name to text.
    """
    return dict((os.path.basename(path), text) for path, text in sources.items())


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
