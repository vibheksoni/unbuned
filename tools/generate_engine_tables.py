"""
Generate the engine tables of one image format from the engine source.

A compiled image names its stubs and runtime operations only through the
engine that wrote it, and that engine names them only in its source. This
tool reads that source, a read-only checkout of `Source/JavaScriptCore/aot`
in oven-sh/WebKit, and writes the data module that `bunaot.engine` loads for
the format version. Nothing from the checkout is ever executed.

The data is read from these files, relative to the aot directory:

* `stubs/AOTStubFamilies.def` and the family files it includes, for the stub
  families and the front ends of the runtime table;
* `ir/AOTSchema.def` and the schema files it includes, for the order of the
  runtime operations, which `ir/generator/emit-cpp-runtime-operations.ts`
  emits in the order its `runtime` declarations are read;
* `runtime/AOTRuntimeTable.h`, for the entries after the runtime operations;
* `stubs/AOTStubKey.h`, for the limits of a stub key;
* `runtime/AOTInstance.h` and `object/AOTFunctionData.h`, for the members of
  the instance with fixed offsets and for the constants that size them;
* `runtime/AOTInstanceLayout.h`, whose constants are transcribed for the
  x86-64 branch without boxed calls outside the instance.

Usage:

    python tools/generate_engine_tables.py --webkit <Source/JavaScriptCore/aot> --version 6
"""

import argparse
import os
import re
import subprocess
import sys

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE_PACKAGE = os.path.join(REPOSITORY, 'unbuned', 'bunaot', 'engine')
SUPPORTED_VERSIONS = (6, 8)
LINE_WIDTH = 110
KB = 1024
MB = 1024 * KB
POINTER_SIZE = 8

FAMILY_WRAPPER = os.path.join('stubs', 'AOTStubFamilies.def')
SCHEMA_ROOT = os.path.join('ir', 'AOTSchema.def')
RUNTIME_TABLE_HEADER = os.path.join('runtime', 'AOTRuntimeTable.h')
INSTANCE_HEADER = os.path.join('runtime', 'AOTInstance.h')

BLOCK_COMMENT = re.compile(r'/\*.*?\*/', re.S)
LINE_COMMENT = re.compile(r'//[^\n]*')
DIRECTIVE = re.compile(r'^\s*#\s*(?P<name>\w+)(?P<rest>.*)$')
INCLUDE = re.compile(r'^\s*#\s*include\s+"(?P<path>[^"]+)"', re.M)
FAMILY_TOKEN = re.compile(r'[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*|0x[0-9A-Fa-f]+|-?\d+|[(),|+\-]')
X86_64_CONDITIONS = {
    '#if ENABLE(AOT)': True,
    '#if CPU(ARM64)': False,
    '#elif CPU(ARM64)': False,
    '#if CPU(X86_64)': True,
    '#elif CPU(X86_64)': True,
}
FRONT_END_NAME = 'AOT_STUB_FRONT_END'
ROW_NAME = 'v'

SCHEMA_TOKEN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*|0x[0-9a-fA-F]+|-?[0-9]+')
SCHEMA_PUNCTUATION = (
    '...', '..', '->', '=>', '(', ')', '{', '}', '[', ']', '<', '>', ':', ';', ',', '=', '|', '?', '/', '+', '*',
    '\\',
)
SCHEMA_OPENERS = {'(': ')', '[': ']', '{': '}', '<': '>'}
SCHEMA_CLOSERS = frozenset(SCHEMA_OPENERS.values())

CONSTANT_DEFINITION = re.compile(
    r'\bconstexpr\s+(?:unsigned|unsigned int|size_t|int|uint\d+_t|std::size_t)\s+(?P<name>\w+)\s*=\s*(?P<value>\d+)\s*;'
)
STRUCT_MEMBER = re.compile(
    r'^\s*(?P<type>(?:const\s+)?[A-Za-z_][\w:]*(?:<[^;>]*>)?)\s*(?P<pointers>\**)\s*(?P<name>[A-Za-z_]\w*)'
    r'\s*(?P<array>\[[^\]]+\])?\s*;\s*$'
)

SCALAR_SIZES = {
    'bool': 1,
    'char': 1,
    'int8_t': 1,
    'uint8_t': 1,
    'int16_t': 2,
    'uint16_t': 2,
    'float': 4,
    'int': 4,
    'int32_t': 4,
    'unsigned': 4,
    'uint32_t': 4,
    'double': 8,
    'int64_t': 8,
    'intptr_t': 8,
    'ptrdiff_t': 8,
    'size_t': 8,
    'uint64_t': 8,
    'uintptr_t': 8,
}
NAMED_SIZES = {
    'ZeroedStorage<StackManager::Mirror>': 32,
}
HARDENED_CONDITION = '#if defined(BUN_HARDENED)'


def read_text(path):
    """
    Read a source file as text.

    Args:
        path (str): Path of the file.

    Returns:
        str: The file's text, undecodable bytes replaced.
    """
    with open(path, 'r', encoding='utf-8', errors='replace') as handle:
        return handle.read()


def strip_comments(text):
    """
    Remove the comments of a C or C++ source.

    Args:
        text (str): Source text.

    Returns:
        str: The text with every comment removed and each block comment's newlines kept.
    """
    text = BLOCK_COMMENT.sub(lambda match: '\n' * match.group(0).count('\n'), text)
    return LINE_COMMENT.sub('', text)


def logical_lines(text):
    """
    Join the physical lines of a source that continue with a backslash.

    Args:
        text (str): Source text, comments included.

    Returns:
        list: The logical lines, without comments, in order.
    """
    lines = []
    pending = ''
    for line in strip_comments(text).split('\n'):
        line = line.rstrip('\r')
        if line.endswith('\\'):
            pending += line[:-1] + ' '
            continue
        lines.append(pending + line)
        pending = ''
    if pending:
        lines.append(pending)
    return lines


def tokenize_family(text):
    """
    Split one line of a family file into tokens.

    Args:
        text (str): One logical line of a family file.

    Returns:
        list: Token strings in order.

    Raises:
        ValueError: When a character belongs to no token.
    """
    tokens = []
    position = 0
    while position < len(text):
        if text[position].isspace():
            position += 1
            continue
        match = FAMILY_TOKEN.match(text, position)
        if match is None:
            raise ValueError('unexpected character {!r} in a family file'.format(text[position]))
        tokens.append(match.group(0))
        position = match.end()
    return tokens


def render_tokens(tokens):
    """
    Write tokens back as the text a reader of the family file would expect.

    Args:
        tokens (list): Token strings.

    Returns:
        str: The tokens joined with the spacing of the source, such as `reads(A, B) | writes(C)`.
    """
    text = ''
    for index, token in enumerate(tokens):
        if index and spaced_between(tokens[index - 1], token):
            text += ' '
        text += token
    return text


def spaced_between(previous, token):
    """
    Decide whether two adjacent tokens are separated by a space.

    Args:
        previous (str): The token before.
        token (str): The token after.

    Returns:
        bool: True when a space separates them.
    """
    if previous == '(' or token in (')', ','):
        return False
    if token == '(':
        return previous in ('|', ',')
    return True


def read_arguments(tokens, opening):
    """
    Read the top-level arguments of a call-like form in a token list.

    Args:
        tokens (list): Token strings of one segment of a family file.
        opening (int): Index of the opening parenthesis.

    Returns:
        tuple: (list of argument token lists, index just past the closing parenthesis)

    Raises:
        ValueError: When the parentheses do not close inside the segment.
    """
    arguments = [[]]
    depth = 0
    position = opening
    while position < len(tokens):
        token = tokens[position]
        position += 1
        if token == '(':
            depth += 1
            if depth > 1:
                arguments[-1].append(token)
        elif token == ')':
            depth -= 1
            if depth == 0:
                if len(arguments) == 1 and not arguments[0]:
                    arguments = []
                return arguments, position
            arguments[-1].append(token)
        elif token == ',' and depth == 1:
            arguments.append([])
        else:
            arguments[-1].append(token)
    raise ValueError('an argument list of a family file does not close')


def single_token(tokens, role):
    """
    Take the one token of an argument that must be a single name or number.

    Args:
        tokens (list): Token strings of the argument.
        role (str): What the argument is, for the error message.

    Returns:
        str: The token.

    Raises:
        ValueError: When the argument is not exactly one token.
    """
    if len(tokens) != 1:
        raise ValueError('the {} of a family row is not a single token: {}'.format(role, render_tokens(tokens)))
    return tokens[0]


def expand_forms(tokens, macros):
    """
    Read the forms of a family row, expanding the macro that names them when there is one.

    Args:
        tokens (list): Token strings of the forms argument.
        macros (dict): Object-like macros defined so far, by name.

    Returns:
        tuple: The form names in order.

    Raises:
        ValueError: When the forms are neither a parenthesized list nor a macro that expands to one.
    """
    if len(tokens) == 1 and tokens[0] in macros:
        tokens = tokenize_family(macros[tokens[0]])
    if not tokens or tokens[0] != '(' or tokens[-1] != ')':
        raise ValueError('the forms of a family row are not a list: {}'.format(render_tokens(tokens)))
    forms = []
    group = []
    for token in tokens[1:-1] + [',']:
        if token == ',':
            if group:
                forms.append(single_token(group, 'form'))
            group = []
        else:
            group.append(token)
    return tuple(forms)


def build_row(arguments, macros, resolve):
    """
    Turn the arguments of one `v(...)` row into a stub family record.

    Args:
        arguments (list): Top-level argument token lists of the row.
        macros (dict): Object-like macros defined so far, by name.
        resolve (callable): Function that gives the value of the tokens of a count.

    Returns:
        dict: The row's columns, under the names `StubFamily` uses.

    Raises:
        ValueError: When the row has fewer than seven columns.
    """
    if len(arguments) < 7:
        raise ValueError('a family row has {} columns, fewer than the seven that name its ISA'.format(len(arguments)))
    axes = []
    group = []
    for token in arguments[3] + ['|']:
        if token == '|':
            axes.append(single_token(group, 'axis'))
            group = []
        else:
            group.append(token)
    return {
        'name': single_token(arguments[0], 'name'),
        'kind': single_token(arguments[1], 'kind'),
        'forms': expand_forms(arguments[2], macros),
        'axes': tuple(axes),
        'min_count': resolve(arguments[4]),
        'max_count': resolve(arguments[5]),
        'isa': render_tokens(arguments[6]),
        'columns': tuple(render_tokens(column) for column in arguments[7:]),
    }


def handle_directive(name, rest, macros):
    """
    Apply one preprocessor directive of a family file to the macros it defines.

    Args:
        name (str): Directive name, such as `define`.
        rest (str): Text after the directive name.
        macros (dict): Object-like macros defined so far, changed in place.

    Raises:
        ValueError: For a directive that the family files are not known to use.
    """
    if name == 'define':
        match = re.match(r'\s*(?P<macro>\w+)(?P<after>\(?)(?P<body>.*)$', rest)
        if match is None or match.group('after'):
            raise ValueError('only object-like macros are defined in the family files: {}'.format(rest.strip()))
        macros[match.group('macro')] = match.group('body').strip()
    elif name == 'undef':
        macros.pop(rest.strip(), None)
    else:
        raise ValueError('the family files use the directive #{}, which is not read'.format(name))


def parse_statements(tokens, macros, resolve, rows, front_ends):
    """
    Read the `v(...)` and `AOT_STUB_FRONT_END(...)` rows of a segment without directives.

    Args:
        tokens (list): Token strings of the segment.
        macros (dict): Object-like macros defined so far, by name.
        resolve (callable): Function that gives the value of a `Scope::name` count.
        rows (list): Stub family records, extended in order.
        front_ends (list): (operation, family) pairs, extended in order.

    Raises:
        ValueError: When the segment holds a token that starts no known row.
    """
    position = 0
    while position < len(tokens):
        name = tokens[position]
        if position + 1 >= len(tokens) or tokens[position + 1] != '(' or name not in (ROW_NAME, FRONT_END_NAME):
            raise ValueError('unexpected token {} in the family files'.format(name))
        arguments, position = read_arguments(tokens, position + 1)
        if name == ROW_NAME:
            rows.append(build_row(arguments, macros, resolve))
        else:
            if len(arguments) != 2:
                raise ValueError('AOT_STUB_FRONT_END takes two arguments')
            front_ends.append((single_token(arguments[0], 'operation'), single_token(arguments[1], 'family')))


def read_family_rows(stubs_directory, resolve):
    """
    Read every stub family row and front end row, in the order the wrapper includes them.

    Args:
        stubs_directory (str): The `stubs` directory of the engine source.
        resolve (callable): Function that gives the value of a `Scope::name` count.

    Returns:
        tuple: (list of stub family records, list of (operation, family) pairs)
    """
    wrapper = read_text(os.path.join(stubs_directory, os.path.basename(FAMILY_WRAPPER)))
    macros = {}
    rows = []
    front_ends = []
    for include in INCLUDE.finditer(wrapper):
        segment = []
        for line in logical_lines(read_text(os.path.join(stubs_directory, include.group('path')))):
            directive = DIRECTIVE.match(line)
            if directive is None:
                segment.extend(tokenize_family(line))
                continue
            parse_statements(segment, macros, resolve, rows, front_ends)
            segment = []
            handle_directive(directive.group('name'), directive.group('rest'), macros)
        parse_statements(segment, macros, resolve, rows, front_ends)
    return rows, front_ends


def scan_schema_line(line):
    """
    Split one line of a schema file into tokens, the way the schema generator does.

    Args:
        line (str): One physical line of a schema file.

    Returns:
        list: (kind, text) tuples, where kind is word, integer, text or punctuation.

    Raises:
        ValueError: When a character belongs to no token.
    """
    tokens = []
    index = 0
    while index < len(line):
        character = line[index]
        if character in ' \t\r':
            index += 1
            continue
        if character == '#':
            break
        if character == '"':
            end = line.find('"', index + 1)
            if end < 0:
                raise ValueError('an unterminated text in a schema file')
            tokens.append(('text', line[index + 1:end]))
            index = end + 1
            continue
        match = SCHEMA_TOKEN.match(line, index)
        if match is not None:
            text = match.group(0)
            kind = 'word' if text[0].isalpha() or text[0] == '_' else 'integer'
            tokens.append((kind, text))
            index = match.end()
            continue
        for punctuation in SCHEMA_PUNCTUATION:
            if line.startswith(punctuation, index):
                tokens.append(('punctuation', punctuation))
                index += len(punctuation)
                break
        else:
            raise ValueError('unexpected character {!r} in a schema file'.format(character))
    return tokens


def track_schema_bracket(token, openers):
    """
    Keep the stack of open brackets of a schema declaration in step with one token.

    Args:
        token (tuple): The (kind, text) token.
        openers (list): Opening brackets not yet closed, changed in place.

    Raises:
        ValueError: When a closing bracket does not match the last opening one.
    """
    if token[0] != 'punctuation':
        return
    if token[1] in SCHEMA_OPENERS:
        openers.append(token[1])
    elif token[1] in SCHEMA_CLOSERS:
        opener = openers.pop() if openers else None
        if opener is None or SCHEMA_OPENERS[opener] != token[1]:
            raise ValueError('an unexpected {!r} in a schema file'.format(token[1]))


def schema_declarations(text):
    """
    Group the tokens of a schema file into declarations, the way the schema generator does.

    Args:
        text (str): The schema file's text.

    Returns:
        list: Declarations, each a list of (kind, text) tokens.

    Raises:
        ValueError: When brackets do not balance or a backslash stands alone.
    """
    declarations = []
    openers = []
    current = []
    for line in text.split('\n'):
        tokens = scan_schema_line(line)
        continued = bool(tokens) and tokens[-1] == ('punctuation', '\\')
        if continued:
            tokens.pop()
        for token in tokens:
            if token == ('punctuation', '\\'):
                raise ValueError('a backslash stands outside a line continuation in a schema file')
            track_schema_bracket(token, openers)
            current.append(token)
        if current and not openers and not continued:
            declarations.append(current)
            current = []
    if openers:
        raise ValueError('an unclosed {!r} in a schema file'.format(openers[-1]))
    if current:
        declarations.append(current)
    return declarations


def runtime_names(declaration):
    """
    Read the operation names of one `runtime` declaration, in the order they are listed.

    Args:
        declaration (list): The declaration's (kind, text) tokens, starting with `runtime`.

    Returns:
        list: The names of the runtime operations that the declaration declares.

    Raises:
        ValueError: When the names are not a comma-separated list before the colon.
    """
    names = []
    index = 1
    while True:
        if index >= len(declaration) or declaration[index][0] != 'word':
            raise ValueError('a runtime declaration lists a name that is not a word')
        names.append(declaration[index][1])
        index += 1
        if index < len(declaration) and declaration[index] == ('punctuation', ','):
            index += 1
            continue
        break
    if index >= len(declaration) or declaration[index] != ('punctuation', ':'):
        raise ValueError('a runtime declaration has no colon after its names')
    return names


def read_runtime_operation_names(schema_directory):
    """
    Read the runtime operations in the order the schema generator numbers them.

    The schema generator walks the root file in order and visits each included
    file where its `include` stands, depth first, so the order of the `runtime`
    declarations it reads is the order of the operations in the generated macro.

    Args:
        schema_directory (str): The `ir` directory of the engine source.

    Returns:
        list: Runtime operation names, in order.
    """
    names = []
    visited = set()

    def visit(path):
        """
        Read the declarations of one schema file and of the files it includes.

        Args:
            path (str): Path of the file, relative to the `ir` directory.

        Raises:
            ValueError: When a file is included twice.
        """
        if path in visited:
            raise ValueError('the schema includes {} twice'.format(path))
        visited.add(path)
        for declaration in schema_declarations(read_text(os.path.join(schema_directory, path))):
            head = declaration[0]
            if head == ('word', 'include'):
                if len(declaration) < 2 or declaration[1][0] != 'text':
                    raise ValueError('an include in the schema has no path')
                visit(declaration[1][1])
            elif head == ('word', 'runtime'):
                names.extend(runtime_names(declaration))

    visit(os.path.basename(SCHEMA_ROOT))
    return names


def macro_body(text, name):
    """
    Read the body of one function-like macro of a header.

    Args:
        text (str): The header's text.
        name (str): The macro's name.

    Returns:
        str: The text after the macro's parameter list, continuation lines joined.

    Raises:
        ValueError: When the header does not define the macro.
    """
    pattern = re.compile(r'^\s*#\s*define\s+' + re.escape(name) + r'\([^)]*\)(?P<body>.*)$')
    for line in logical_lines(text):
        match = pattern.match(line)
        if match is not None:
            return match.group('body')
    raise ValueError('the runtime table header does not define {}'.format(name))


def read_header_entries(text):
    """
    Read the entries that the runtime table header lists outside the schema.

    Args:
        text (str): The text of `runtime/AOTRuntimeTable.h`.

    Returns:
        tuple: (outside-schema names, thunk names, pointer names), each in order.
    """
    outside_body = macro_body(text, 'FOR_EACH_AOT_OPERATION_OUTSIDE_SCHEMA')
    outside = [name for _, name in re.findall(r'\b(v|reserved)\((\w+)\)', outside_body)]
    thunks = [name for _, name in re.findall(r'\b(v)\((\w+)\)', macro_body(text, 'FOR_EACH_AOT_THUNK'))]
    pointers = [name for _, name in re.findall(r'\b(v)\((\w+)\)', macro_body(text, 'FOR_EACH_AOT_POINTER'))]
    return outside, thunks, pointers


def read_headers(aot_directory):
    """
    Read every header of the engine source.

    Args:
        aot_directory (str): The aot directory of the engine source.

    Returns:
        dict: Path relative to the aot directory to the header's text.
    """
    headers = {}
    for root, _, files in os.walk(aot_directory):
        for file_name in files:
            if file_name.endswith('.h'):
                path = os.path.join(root, file_name)
                headers[os.path.relpath(path, aot_directory)] = read_text(path)
    return headers


def index_engine_constants(headers):
    """
    Index the integer constants that the engine headers define with `constexpr`.

    Args:
        headers (dict): Header texts by path, as `read_headers` gives them.

    Returns:
        dict: Constant name to the set of values it is defined with.
    """
    found = {}
    for text in headers.values():
        for match in CONSTANT_DEFINITION.finditer(text):
            found.setdefault(match.group('name'), set()).add(int(match.group('value')))
    return found


def definition_values(lines, name):
    """
    Collect the right-hand sides of the `constexpr` definitions of one name in some lines.

    Args:
        lines (list): Physical lines that are read.
        name (str): The defined name.

    Returns:
        set: The right-hand sides, as written, without the semicolon.
    """
    pattern = re.compile(r'\bconstexpr\s+[^;=(]*?\b' + re.escape(name) + r'\s*=\s*([^;]+?)\s*;')
    values = set()
    for line in lines:
        match = pattern.search(line)
        if match is not None:
            values.add(match.group(1))
    return values


def find_definition(headers, scope, name):
    """
    Find the one right-hand side that the engine gives a constant, in its scope or at file level.

    Conditions are read for x86-64 without ARM64, so `#if CPU(ARM64)` takes its `#else` or `#elif` branch.

    Args:
        headers (dict): Header texts by path, as `read_headers` gives them.
        scope (str): Name of the class or struct, or None for a name at file level.
        name (str): Name of the constant.

    Returns:
        str: The right-hand side as written.

    Raises:
        ValueError: When the constant is not defined exactly once.
    """
    found = set()
    for text in headers.values():
        if scope is None:
            if re.search(r'\b' + re.escape(name) + r'\s*=', text) is None:
                continue
            lines = active_lines(text.split('\n'), X86_64_CONDITIONS)
        else:
            if re.search(r'^(?:struct|class)\s+' + re.escape(scope) + r'\b[^;]*\{', text, re.M) is None:
                continue
            lines = active_lines(struct_body(text, scope), X86_64_CONDITIONS)
        found |= definition_values(lines, name)
    if len(found) != 1:
        label = name if scope is None else '{}::{}'.format(scope, name)
        raise ValueError('the constant {} has {} definitions'.format(label, len(found)))
    return next(iter(found))


def evaluate_term(term, headers):
    """
    Give the value of one term of a count: a literal, a name, or a scoped name.

    Args:
        term (str): The term as written.
        headers (dict): Header texts by path, as `read_headers` gives them.

    Returns:
        int: The value.

    Raises:
        ValueError: When the term is neither a literal nor a name the engine defines once.
    """
    if re.fullmatch(r'0x[0-9A-Fa-f]+|\d+', term):
        return int(term, 0)
    if '::' in term:
        scope, name = term.split('::')
        return evaluate_term(find_definition(headers, scope, name), headers)
    if re.fullmatch(r'[A-Za-z_]\w*', term):
        return evaluate_term(find_definition(headers, None, term), headers)
    raise ValueError('the count term {} is not a literal or a name'.format(term))


def make_count_resolver(headers):
    """
    Build the function that gives the value of a count of a family row, caching each answer.

    Args:
        headers (dict): Header texts by path, as `read_headers` gives them.

    Returns:
        callable: Function from the tokens of a count to its value.
    """
    cache = {}

    def resolve(tokens):
        """
        Give the value of the tokens of a count, which is a sum or difference of terms.

        Args:
            tokens (list): Token strings of the count, terms separated by `+` or `-`.

        Returns:
            int: The sum of the terms.
        """
        key = ' '.join(tokens)
        if key not in cache:
            total = 0
            operator = '+'
            for position, term in enumerate(tokens):
                if position % 2:
                    if term not in ('+', '-'):
                        raise ValueError('the count {} has the operator {}'.format(key, term))
                    operator = term
                else:
                    value = evaluate_term(term, headers)
                    total = total + value if operator == '+' else total - value
            cache[key] = total
        return cache[key]

    return resolve


def resolve_engine_constant(index, name):
    """
    Look up one engine constant that must have exactly one definition.

    Args:
        index (dict): Constant name to the set of values it is defined with.
        name (str): The constant's name.

    Returns:
        int: The constant's value.

    Raises:
        ValueError: When the constant has no definition or several.
    """
    values = index.get(name, set())
    if len(values) != 1:
        raise ValueError('the engine constant {} has {} definitions'.format(name, len(values)))
    return next(iter(values))


def struct_body(text, name):
    """
    Read the physical lines between the braces of a class or struct definition.

    Args:
        text (str): The header's text.
        name (str): The class or struct's name.

    Returns:
        list: The physical lines between the braces.

    Raises:
        ValueError: When the header does not define the class or struct.
    """
    match = re.search(r'^(?:struct|class)\s+' + re.escape(name) + r'\s*(?::[^{;]*)?\{[ \t]*$', text, re.M)
    if match is None:
        raise ValueError('the header does not define {}'.format(name))
    end = text.index('\n};', match.end())
    return text[match.end():end].split('\n')[1:]


def active_lines(lines, conditions):
    """
    Keep the lines that the preprocessor conditions of a body let through.

    Args:
        lines (list): Physical lines of a body, with `#if`, `#elif`, `#else` and `#endif` lines in it.
        conditions (dict): Exact `#if` or `#elif` line to the truth value that its branch is read with.

    Returns:
        list: The lines of the branches that are read, the directive lines left out.

    Raises:
        ValueError: When the body holds an `#if` or `#elif` that is not in `conditions`.
    """
    stack = []
    active = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('#if'):
            if stripped not in conditions:
                raise ValueError('the condition {} is not read'.format(stripped))
            value = conditions[stripped]
            stack.append({'taken': value, 'current': value})
        elif stripped.startswith('#elif') and stack:
            if stripped not in conditions:
                raise ValueError('the condition {} is not read'.format(stripped))
            branch = stack[-1]
            branch['current'] = not branch['taken'] and conditions[stripped]
            branch['taken'] = branch['taken'] or branch['current']
        elif stripped == '#else' and stack:
            branch = stack[-1]
            branch['current'] = not branch['taken']
            branch['taken'] = True
        elif stripped == '#endif' and stack:
            stack.pop()
        elif all(branch['current'] for branch in stack):
            active.append(line)
    return active


def struct_members(lines, index, hardened):
    """
    Collect the data members of a struct that are active for one build.

    Args:
        lines (list): Physical lines of the struct body.
        index (dict): Constant name to the set of values it is defined with.
        hardened (bool): Whether `BUN_HARDENED` is defined.

    Returns:
        list: (name, size, alignment, element count) tuples in declaration order.

    Raises:
        ValueError: When a member has a type with no known size.
    """
    members = []
    for line in active_lines(lines, {HARDENED_CONDITION: hardened}):
        stripped = line.strip()
        if not stripped or stripped.startswith(('static', 'using', '#')) or '=' in stripped or '(' in stripped:
            continue
        match = STRUCT_MEMBER.match(line)
        if match is not None:
            members.append(member_layout(match, index))
    return members


def member_layout(match, index):
    """
    Give one struct member its size, alignment and element count.

    Args:
        match (re.Match): The member's match of `STRUCT_MEMBER`.
        index (dict): Constant name to the set of values it is defined with.

    Returns:
        tuple: (name, size, alignment, element count), where size is the size of one element.

    Raises:
        ValueError: When the member's type has no known size.
    """
    name = match.group('name')
    type_name = re.sub(r'^const\s+', '', match.group('type')).strip()
    if match.group('pointers'):
        size = POINTER_SIZE
    elif type_name in NAMED_SIZES:
        size = NAMED_SIZES[type_name]
    elif type_name in SCALAR_SIZES:
        size = SCALAR_SIZES[type_name]
    else:
        raise ValueError('the size of the type {} of {} is not known'.format(type_name, name))
    alignment = POINTER_SIZE if size >= POINTER_SIZE else size
    count = 1
    if match.group('array'):
        count = resolve_array_count(match.group('array')[1:-1].strip(), index)
    return name, size, alignment, count


def resolve_array_count(text, index):
    """
    Turn the bound of an array member into a number.

    Args:
        text (str): The bound as written, a literal or the name of an engine constant.
        index (dict): Constant name to the set of values it is defined with.

    Returns:
        int: The number of elements.
    """
    if text.isdigit():
        return int(text)
    return resolve_engine_constant(index, text)


def lay_out_struct(members):
    """
    Place the members of a struct the way the x86-64 ABI does.

    Args:
        members (list): (name, size, alignment, element count) tuples in declaration order.

    Returns:
        tuple: (dict of member name to offset, size of the struct)
    """
    offsets = {}
    offset = 0
    alignment = 1
    for name, size, member_alignment, count in members:
        offset = round_up(offset, member_alignment)
        offsets[name] = offset
        offset += size * count
        alignment = max(alignment, member_alignment)
    return offsets, round_up(offset, alignment)


def round_up(value, multiple):
    """
    Round a non-negative number up to a multiple.

    Args:
        value (int): The number to round.
        multiple (int): The multiple to round to.

    Returns:
        int: The smallest multiple of `multiple` that is at least `value`.
    """
    return (value + multiple - 1) // multiple * multiple


def read_instance_members(instance_text, index):
    """
    Compute the offsets of the instance members that the struct definitions fix.

    The instance prefix sits in front of the instance pointer, so each of its
    members is placed at its offset in the prefix minus the size of the prefix,
    as `AOT_INSTANCE_PREFIX_OFFSET` places it. The header members start at the
    instance pointer. Both are laid out for the build without `BUN_HARDENED`.

    Args:
        instance_text (str): The text of `runtime/AOTInstance.h`.
        index (dict): Constant name to the set of values it is defined with.

    Returns:
        dict: Member name to offset, in bytes from the instance pointer.

    Raises:
        ValueError: When two members share a name.
    """
    prefix_offsets, prefix_size = lay_out_struct(
        struct_members(struct_body(instance_text, 'InstancePrefix'), index, False)
    )
    header_offsets, _ = lay_out_struct(
        struct_members(struct_body(instance_text, 'InstanceHeader'), index, False)
    )
    members = dict(header_offsets)
    for name, offset in prefix_offsets.items():
        if name in members:
            raise ValueError('the instance member {} is named twice'.format(name))
        members[name] = offset - prefix_size
    return members


def instance_layout_constants():
    """
    Derive the constants of `InstanceLayout` for x86-64 with 16 KB pages.

    The values follow `runtime/AOTInstanceLayout.h` in the branch that is not
    ARM64 on Linux and does not put boxed calls outside the instance.

    Returns:
        dict: Constant name to value, named as the engine names them.
    """
    largest_page_size = 16 * KB
    distance_to_page_edge = 0
    shift_above_loop_poll_page = largest_page_size - 16 * KB
    bytes_reserved_for_prefix_and_poll_page = 1 * MB + (
        largest_page_size - distance_to_page_edge if distance_to_page_edge else 0
    )
    bytes_reserved_for_site_answers = 8 << (8 * 2)
    offset_of_keyed_value_places = -80 * KB
    offset_of_site_answers = offset_of_keyed_value_places - bytes_reserved_for_site_answers
    offset_of_misses_of_places = offset_of_site_answers - (1 << 16)
    offset_of_prototype_chain_filters = offset_of_misses_of_places - 16 * KB
    return {
        'largestPageSize': largest_page_size,
        'distanceToPageEdge': distance_to_page_edge,
        'bytesReservedForPrefixAndPollPage': bytes_reserved_for_prefix_and_poll_page,
        'granuleBelowInstance': 64 * KB,
        'granuleAboveInstance': 16 * KB,
        'cardShift': 8,
        'sizeOfStringCell': 4,
        'sizeOfGlobalBinding': 24,
        'sizeOfSiteCache': 16,
        'sizeOfIndexOfSiteAnswers': 2,
        'offsetOfStringCells': 384 * KB + shift_above_loop_poll_page,
        'offsetOfKeyedValuePlaces': offset_of_keyed_value_places,
        'offsetOfSiteAnswers': offset_of_site_answers,
        'offsetOfMissesOfPlaces': offset_of_misses_of_places,
        'offsetOfPrototypeChainFilters': offset_of_prototype_chain_filters,
        'offsetOfCopiesWithoutFrame': -48 * KB,
        'offsetOfTablesAboveInstance': 32 * KB + shift_above_loop_poll_page,
        'offsetOfBuiltinCells': 128 * KB + shift_above_loop_poll_page,
        'offsetOfBuiltinValues': 256 * KB + shift_above_loop_poll_page,
        'offsetOfLoopPollPage': -bytes_reserved_for_prefix_and_poll_page,
    }


def collect_entries(schema_names, outside, thunks, pointers, front_ends):
    """
    Assemble the runtime table entries in the order of `enum class Entry`.

    Args:
        schema_names (list): Runtime operation names, from the schema.
        outside (list): Names listed outside the schema, in order.
        thunks (list): Names of the thunks, in order.
        pointers (list): Names of the pointers, in order.
        front_ends (list): (operation, family) pairs of the front end rows.

    Returns:
        tuple: Entry names, index is the entry number.

    Raises:
        ValueError: When two entries share a name.
    """
    entries = (
        ['operationAOT' + name for name in schema_names]
        + outside
        + thunks
        + pointers
        + ['Raw' + operation for operation, _ in front_ends]
    )
    if len(set(entries)) != len(entries):
        raise ValueError('two runtime table entries share a name')
    return tuple(entries)


def find_git_commit(webkit_directory):
    """
    Ask git which commit the engine checkout is at, without changing anything.

    Args:
        webkit_directory (str): The aot directory of the engine source.

    Returns:
        str|None: The full commit hash, or None when the directory is no git checkout.
    """
    try:
        completed = subprocess.run(
            ['git', '-C', webkit_directory, 'rev-parse', 'HEAD'],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    commit = completed.stdout.strip()
    return commit if completed.returncode == 0 and re.fullmatch(r'[0-9a-f]{40}', commit) else None


def format_literal(value, indent):
    """
    Write a Python literal of nested tuples of strings and integers across lines of bounded width.

    Args:
        value (tuple): The tuple to write.
        indent (int): Column of the line that the value starts on.

    Returns:
        str: The literal, without a trailing newline.
    """
    single = format_single(value)
    if indent + len(single) <= LINE_WIDTH:
        return single
    pad = ' ' * (indent + 4)
    if all(isinstance(item, str) for item in value):
        lines = wrap_strings(value, indent + 4)
        return '(\n' + ''.join(pad + line + '\n' for line in lines) + ' ' * indent + ')'
    lines = [pad + format_literal(item, indent + 4) + ',' for item in value]
    return '(\n' + '\n'.join(lines) + '\n' + ' ' * indent + ')'


def format_single(value):
    """
    Write a literal of nested tuples, strings and integers on one line.

    Args:
        value (object): The value to write.

    Returns:
        str: The literal text.
    """
    if isinstance(value, tuple):
        inner = ', '.join(format_single(item) for item in value)
        return '(' + inner + (',)' if len(value) == 1 else ')')
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return repr(value)


def format_offsets(mapping):
    """
    Write a dict of member offsets, one member per line, with offsets in hexadecimal.

    Args:
        mapping (dict): Member name to offset in bytes.

    Returns:
        str: The dict literal, without a trailing newline.
    """
    lines = ['    {}: {},'.format(repr(key), hex(value)) for key, value in mapping.items()]
    return '{\n' + '\n'.join(lines) + '\n}'


def wrap_strings(values, indent):
    """
    Pack string items onto lines no wider than the line width.

    Args:
        values (tuple): The strings to pack.
        indent (int): Column the lines start at.

    Returns:
        list: The lines, each holding comma-separated items with a trailing comma.
    """
    lines = []
    current = ''
    for value in values:
        item = repr(value) + ','
        if current and indent + len(current) + 1 + len(item) > LINE_WIDTH:
            lines.append(current)
            current = ''
        current = (current + ' ' + item) if current else item
    if current:
        lines.append(current)
    return lines


def format_family(record):
    """
    Write one stub family record as a tuple in the order of `StubFamily`.

    Args:
        record (dict): The family's columns.

    Returns:
        tuple: (name, kind, forms, axes, min_count, max_count, isa, columns)
    """
    return (
        record['name'],
        record['kind'],
        record['forms'],
        record['axes'],
        record['min_count'],
        record['max_count'],
        record['isa'],
        record['columns'],
    )


def render_module(commit, families, front_ends, entries, members, constants):
    """
    Write the text of the generated data module.

    Args:
        commit (str): Engine commit the data was read from.
        families (list): Stub family tuples in enum order.
        front_ends (list): (operation, family) pairs in order.
        entries (tuple): Runtime table entry names in order.
        members (dict): Fixed instance member offsets.
        constants (dict): Layout constants of the instance.

    Returns:
        str: The module's text.
    """
    return (
        '"""\n'
        'Engine tables of image format 6, generated by tools/generate_engine_tables.py.\n'
        '\n'
        'Generated from the engine source at oven-sh/WebKit commit {commit}\n'
        '(Source/JavaScriptCore/aot). Do not edit this file by hand: run the generator\n'
        'again to change it.\n'
        '"""\n'
        '\n'
        'ENGINE_COMMIT = {commit!r}\n'
        '\n'
        'STUB_FAMILIES = {families}\n'
        '\n'
        'FRONT_END_ROWS = {front_ends}\n'
        '\n'
        'RUNTIME_ENTRIES = {entries}\n'
        '\n'
        'INSTANCE_MEMBERS = {members}\n'
        '\n'
        'INSTANCE_CONSTANTS = {constants}\n'
    ).format(
        commit=commit,
        families=format_literal(tuple(families), 0),
        front_ends=format_literal(tuple(front_ends), 0),
        entries=format_literal(entries, 0),
        members=format_offsets(members),
        constants=format_offsets(constants),
    )


def generate(webkit_directory, version, commit):
    """
    Read the engine source and write the module of one format version.

    Args:
        webkit_directory (str): The aot directory of the engine source.
        version (int): Image format version, one of the supported versions.
        commit (str|None): Engine commit to record, None to ask git.

    Returns:
        str: The module's text.

    Raises:
        ValueError: When the version is not supported or the source does not parse.
    """
    if version not in SUPPORTED_VERSIONS:
        raise ValueError('format version {} is not supported by the generator'.format(version))
    if commit is None:
        commit = find_git_commit(webkit_directory)
    if commit is None:
        raise ValueError('no engine commit is known, pass --commit')
    headers = read_headers(webkit_directory)
    index = index_engine_constants(headers)
    families, front_ends = read_family_rows(
        os.path.join(webkit_directory, 'stubs'),
        make_count_resolver(headers),
    )
    schema_names = read_runtime_operation_names(os.path.join(webkit_directory, 'ir'))
    outside, thunks, pointers = read_header_entries(read_text(os.path.join(webkit_directory, RUNTIME_TABLE_HEADER)))
    entries = collect_entries(schema_names, outside, thunks, pointers, front_ends)
    instance_offsets = read_instance_members(read_text(os.path.join(webkit_directory, INSTANCE_HEADER)), index)
    members = sorted(instance_offsets.items(), key=lambda item: (item[1], item[0]))
    constants = sorted(instance_layout_constants().items())
    summarize(families, front_ends, entries, members)
    return render_module(
        commit,
        [format_family(record) for record in families],
        front_ends,
        entries,
        dict(members),
        dict(constants),
    )


def summarize(families, front_ends, entries, members):
    """
    Print the counts the generator read, for the person running it.

    Args:
        families (list): Stub family records.
        front_ends (list): (operation, family) pairs.
        entries (tuple): Runtime table entry names.
        members (list): (name, offset) pairs of the instance.
    """
    forms = sum(len(record['forms']) for record in families)
    sys.stdout.write('stub families: {}\n'.format(len(families)))
    sys.stdout.write('forms: {}\n'.format(forms))
    sys.stdout.write('front ends: {}\n'.format(len(front_ends)))
    sys.stdout.write('runtime table entries: {}\n'.format(len(entries)))
    sys.stdout.write('instance members: {}\n'.format(len(members)))


def parse_arguments(argv):
    """
    Read the command line of the generator.

    Args:
        argv (list): Arguments after the program name.

    Returns:
        argparse.Namespace: The parsed options.
    """
    parser = argparse.ArgumentParser(description='Generate the engine tables of one image format.')
    parser.add_argument('--webkit', required=True, help='the Source/JavaScriptCore/aot directory of the engine')
    parser.add_argument('--version', type=int, required=True, help='the image format version')
    parser.add_argument('--commit', default=None, help='the engine commit, read from git when omitted')
    parser.add_argument('--output', default=None, help='the module to write, unbuned/bunaot/engine/v<version>.py by default')
    return parser.parse_args(argv)


def main(argv):
    """
    Generate the module of one format version and write it.

    Args:
        argv (list): Arguments after the program name.

    Returns:
        int: Exit status, zero on success.
    """
    options = parse_arguments(argv)
    output = options.output or os.path.join(ENGINE_PACKAGE, 'v{}.py'.format(options.version))
    text = generate(os.path.abspath(options.webkit), options.version, options.commit)
    with open(output, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)
    sys.stdout.write('wrote {}\n'.format(output))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
