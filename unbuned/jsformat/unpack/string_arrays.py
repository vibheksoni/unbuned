"""
Inline the string arrays of obfuscator.io (javascript-obfuscator), without running any code.

The obfuscator moves every string into one array, rotates the array at load
time, and replaces each string with a call to a decoder function, often
through aliases and wrapper functions that shift the index. This module finds
those pieces on the AST, reproduces the rotation and the decoding statically,
and replaces each call with the string it returns:

* the array is `var a = [...]` or a function that returns an array literal
  and replaces itself with a function returning the same array;
* the decoder subtracts or adds a constant to its first parameter and indexes
  the array, optionally decoding base64 in its own alphabet, then RC4 with the
  second argument as key;
* the old rotation calls a helper that rotates the array a fixed number of
  times; the new one rotates until a checksum of `parseInt` over decoded
  strings equals a constant, which is evaluated here for each rotation;
* aliases are names bound to the decoder, wrappers are functions that only
  return a call of the decoder, an alias or another wrapper, with arguments
  computed from their parameters, and argument tables are objects of
  constants the calls read their arguments from.

Only calls whose callee resolves through the scopes to one of those bindings
are replaced, and only when every argument has a static value. The array, the
decoder, the rotation and the helpers are removed once nothing refers to them
any more; anything still referenced, and everything else, stays.
"""

import sys

from ..nodes import child_fields
from .string_arrays_codecs import decode_base64, decode_rc4, to_number
from .string_arrays_scope import Analysis
from .string_arrays_values import UNDEFINED, Evaluator, Unknown

BASE64_CHARACTERS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=')
ALPHABET_LENGTH = 65
RC4_SIZE = 256
RESOLVE_DEPTH = 32
RECURSION_LIMIT = 100000
DECLARING_KINDS = frozenset(('var', 'let', 'const', 'using', 'await using'))
FUNCTION_TYPES = frozenset(('FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'))
FUNCTION_VALUES = frozenset(('FunctionExpression', 'ArrowFunctionExpression'))


def subtree(node):
    """
    Every node under a node, the node included.

    Args:
        node (dict): The root.

    Returns:
        list: The nodes.
    """
    found = []
    stack = [node]
    while stack:
        item = stack.pop()
        found.append(item)
        for field in child_fields(item):
            value = item[field]
            if value is None:
                continue
            if value.__class__ is list:
                stack.extend(child for child in value if child is not None)
            elif value.__class__ is dict:
                stack.append(value)
        if item['type'] in ('ClassDeclaration', 'ClassExpression'):
            stack.extend(item['body'])
    return found


def shifts_first_param(function):
    """
    Whether a function starts by adding to or subtracting from its first parameter.

    Args:
        function (dict): The function node.

    Returns:
        bool: True for a first statement such as `i = i - n` or `i -= n`.
    """
    params = function['params']
    body = function['body']
    if not params or params[0]['type'] != 'Identifier' or body['type'] != 'BlockStatement' or not body['body']:
        return False
    first = body['body'][0]
    if first['type'] != 'ExpressionStatement':
        return False
    expression = first['expression']
    if expression['type'] != 'AssignmentExpression' or expression['left']['type'] != 'Identifier' or \
            expression['left']['name'] != params[0]['name']:
        return False
    return expression['operator'] in ('-=', '+=') or (
        expression['operator'] == '=' and expression['right']['type'] == 'BinaryExpression' and
        expression['right']['operator'] in ('-', '+'))


def has_candidates(program):
    """
    Whether a function shaped like a decoder indexes with its first parameter and refers to a string-only
    array it does not declare itself, or to a function that declares one.

    Args:
        program (dict): The Program node.

    Returns:
        bool: True when the full analysis is worth running.
    """
    arrays = set()
    decoders = []
    stack = [program]
    while stack:
        item = stack.pop()
        kind = item['type']
        if kind == 'VariableDeclarator':
            if item['id']['type'] == 'Identifier' and string_elements(item['init']) is not None:
                arrays.add(item['id']['name'])
        elif kind in FUNCTION_TYPES:
            if shifts_first_param(item):
                decoders.append(item)
            statements = item['body'].get('body') if item['body']['type'] == 'BlockStatement' else None
            if kind == 'FunctionDeclaration' and item['id'] is not None and statements and \
                    statements[0]['type'] == 'VariableDeclaration' and \
                    any(string_elements(declarator['init']) is not None for declarator in statements[0]['declarations']):
                arrays.add(item['id']['name'])
        for field in child_fields(item):
            value = item[field]
            if value is None:
                continue
            if value.__class__ is list:
                stack.extend(child for child in value if child is not None)
            elif value.__class__ is dict:
                stack.append(value)
        if kind in ('ClassDeclaration', 'ClassExpression'):
            stack.extend(item['body'])
    if not arrays:
        return False
    for function in decoders:
        index = function['params'][0]['name']
        nodes = subtree(function)
        local = set(param['name'] for param in function['params'] if param['type'] == 'Identifier')
        for item in nodes:
            if item['type'] == 'VariableDeclarator' and item['id']['type'] == 'Identifier':
                local.add(item['id']['name'])
        named = False
        indexed = False
        for item in nodes:
            if item['type'] == 'Identifier' and item['name'] in arrays and item['name'] not in local:
                named = True
            elif item['type'] == 'MemberExpression' and item['computed'] and \
                    item['property']['type'] == 'Identifier' and item['property']['name'] == index:
                indexed = True
            if named and indexed:
                return True
    return False


def string_elements(node):
    """
    The strings of an array literal made only of string literals.

    Args:
        node (dict): The expression.

    Returns:
        list: The strings, or None when it is not such an array.
    """
    if node is None or node['type'] != 'ArrayExpression' or not node['elements']:
        return None
    values = []
    for element in node['elements']:
        if element is None or element['type'] != 'Literal' or element['kind'] != 'string':
            return None
        values.append(element['value'])
    return values


def function_of(binding):
    """
    The function a binding is declared as.

    Args:
        binding (Binding): The binding.

    Returns:
        dict: The function node, or None.
    """
    node = binding.node
    if binding.kind == 'function' and node['type'] == 'FunctionDeclaration':
        return node
    if binding.kind in DECLARING_KINDS and node['type'] == 'VariableDeclarator' and \
            node['id']['type'] == 'Identifier' and node['init'] is not None and \
            node['init']['type'] in FUNCTION_VALUES:
        return node['init']
    return None


def body_statements(function):
    """
    The statements of a function body.

    Args:
        function (dict): The function node.

    Returns:
        list: The statements; an arrow's expression body counts as one return.
    """
    body = function['body']
    if body['type'] == 'BlockStatement':
        return body['body']
    return [{'type': 'ReturnStatement', 'argument': body}]


class StringArray(object):
    """
    One string array and its current order.
    """

    def __init__(self, binding, values, node):
        """
        Hold an array.

        Args:
            binding (Binding): Name of the array or of the function returning it.
            values (list): The strings, in source order.
            node (dict): The declaring FunctionDeclaration or VariableDeclarator.
        """
        self.binding = binding
        self.values = values
        self.node = node


class Decoder(object):
    """
    One decoder function.
    """

    def __init__(self, binding, array, offset, variant, alphabet, node):
        """
        Hold a decoder.

        Args:
            binding (Binding): The decoder's name.
            array (StringArray): The array it reads.
            offset (float): What it adds to the index.
            variant (str): `plain`, `base64` or `rc4`.
            alphabet (str|None): Base64 alphabet for the encoded variants.
            node (dict): The declaring node.
        """
        self.binding = binding
        self.array = array
        self.offset = offset
        self.variant = variant
        self.alphabet = alphabet
        self.node = node

    def decode(self, values):
        """
        The string a call with given arguments returns.

        Args:
            values (list): Argument values.

        Returns:
            str: The string, or None when it cannot be known.
        """
        if not values:
            return None
        index = to_number(values[0]) + self.offset
        if index != index or not float(index).is_integer():
            return None
        index = int(index)
        strings = self.array.values
        if index < 0 or index >= len(strings):
            return None
        text = strings[index]
        if self.variant == 'plain':
            return text
        if self.variant == 'base64':
            return decode_base64(text, self.alphabet)
        if len(values) < 2 or values[1].__class__ is not str:
            return None
        return decode_rc4(text, values[1], self.alphabet)


class Alias(object):
    """
    A name bound to a decoder, alias or wrapper.
    """

    def __init__(self, binding, target, node):
        """
        Hold an alias.

        Args:
            binding (Binding): The alias name.
            target (Binding): What it is bound to.
            node (dict): The VariableDeclarator.
        """
        self.binding = binding
        self.target = target
        self.node = node


class Wrapper(object):
    """
    A function that only returns a call of a decoder, alias or wrapper.
    """

    def __init__(self, binding, target, call, params, node):
        """
        Hold a wrapper.

        Args:
            binding (Binding): The wrapper name.
            target (Binding): The binding it calls.
            call (dict): The CallExpression it returns.
            params (list): Bindings of its parameters, in order.
            node (dict): The declaring node.
        """
        self.binding = binding
        self.target = target
        self.call = call
        self.params = params
        self.node = node


class Inliner(object):
    """
    Finds the string array machinery of one program and inlines its strings.
    """

    def __init__(self, program):
        """
        Analyse a program.

        Args:
            program (dict): The Program node.
        """
        self.program = program
        self.analysis = Analysis(program)
        self.arrays = {}
        self.decoders = {}
        self.targets = {}
        self.tables = {}
        self.table_nodes = {}
        self.rotations = {}
        self.blocked = set()
        self.declarator_binding = {}
        for binding in self.analysis.bindings:
            if binding.node.get('type') == 'VariableDeclarator' and binding.node['id']['type'] == 'Identifier':
                self.declarator_binding[id(binding.node)] = binding
        self.evaluator = Evaluator(self.analysis, self.tables, self.call_value)

    def binding_function_writes_inside(self, binding, function):
        """
        Whether every assignment to a binding happens inside a given function.

        Args:
            binding (Binding): The binding.
            function (dict): The function node.

        Returns:
            bool: True when it does.
        """
        if not binding.writes:
            return True
        inside = set(id(item) for item in subtree(function))
        return all(id(ref.node) in inside for ref in binding.writes)

    def find_arrays(self):
        """
        Find the string arrays.
        """
        for binding in self.analysis.bindings:
            if binding.declarations != 1:
                continue
            node = binding.node
            if binding.kind == 'function' and node['type'] == 'FunctionDeclaration':
                values = self.array_function(node)
                if values is not None and self.binding_function_writes_inside(binding, node):
                    self.arrays[binding] = StringArray(binding, values, node)
            elif binding.kind in DECLARING_KINDS and node['type'] == 'VariableDeclarator' and \
                    node['id']['type'] == 'Identifier' and not binding.writes:
                values = string_elements(node['init'])
                if values is not None:
                    self.arrays[binding] = StringArray(binding, values, node)

    def array_function(self, node):
        """
        The strings of a function that only returns an array literal it caches in itself.

        Args:
            node (dict): The FunctionDeclaration node.

        Returns:
            list: The strings, or None when the function is something else.
        """
        if node['params'] or node['async'] or node['generator']:
            return None
        statements = node['body']['body']
        if not statements or statements[0]['type'] != 'VariableDeclaration':
            return None
        declarations = statements[0]['declarations']
        if len(declarations) != 1 or declarations[0]['id']['type'] != 'Identifier':
            return None
        values = string_elements(declarations[0]['init'])
        if values is None:
            return None
        name = node['id']['name']
        local = declarations[0]['id']['name']
        for item in statements[1:]:
            if not self.array_function_step(item, name, local):
                return None
        return values

    def array_function_step(self, node, name, local):
        """
        Whether a statement of an array function only caches or returns the array.

        Args:
            node (dict): The statement.
            name (str): Name of the array function.
            local (str): Name of the local holding the array.

        Returns:
            bool: True for `name = function () { return local; }`, `return name();` and their sequence.
        """
        kind = node['type']
        if kind == 'ExpressionStatement':
            return self.array_function_expression(node['expression'], name, local)
        if kind == 'ReturnStatement' and node['argument'] is not None:
            return self.array_function_expression(node['argument'], name, local)
        return False

    def array_function_expression(self, node, name, local):
        """
        Whether an expression only caches the array function or calls it.

        Args:
            node (dict): The expression.
            name (str): Name of the array function.
            local (str): Name of the local holding the array.

        Returns:
            bool: True when it does nothing else.
        """
        kind = node['type']
        if kind == 'SequenceExpression':
            return all(self.array_function_expression(item, name, local) for item in node['expressions'])
        if kind == 'CallExpression':
            return node['callee']['type'] == 'Identifier' and node['callee']['name'] == name and not node['arguments']
        if kind == 'AssignmentExpression' and node['operator'] == '=' and node['left']['type'] == 'Identifier' and \
                node['left']['name'] == name and node['right']['type'] in FUNCTION_VALUES:
            statements = body_statements(node['right'])
            return len(statements) == 1 and statements[0]['type'] == 'ReturnStatement' and \
                statements[0]['argument'] is not None and statements[0]['argument']['type'] == 'Identifier' and \
                statements[0]['argument']['name'] == local
        return False

    def find_decoders(self):
        """
        Find the decoder functions of the arrays.
        """
        for binding in self.analysis.bindings:
            if binding.declarations != 1 or binding.writes or binding in self.arrays:
                continue
            function = function_of(binding)
            if function is None or not function['params'] or function['params'][0]['type'] != 'Identifier':
                continue
            decoder = self.decoder(binding, function)
            if decoder is not None:
                self.decoders[binding] = decoder
                self.targets[binding] = decoder

    def decoder(self, binding, function):
        """
        Read a decoder: its offset, its array and its variant.

        Args:
            binding (Binding): The function's name.
            function (dict): The function node.

        Returns:
            Decoder: The decoder, or None when the function is not one.
        """
        statements = body_statements(function)
        if not statements:
            return None
        param = self.analysis.scopes[id(function)].names.get(function['params'][0]['name'])
        offset = self.offset(statements[0], param)
        if offset is None:
            return None
        nodes = subtree(function)
        arrays = set()
        strings = []
        has_xor = False
        has_size = False
        for item in nodes:
            kind = item['type']
            if kind == 'Identifier':
                target = self.analysis.binding_of(item)
                if target in self.arrays:
                    arrays.add(target)
            elif kind == 'Literal':
                if item['kind'] == 'string':
                    strings.append(item['value'])
                elif item['kind'] == 'number' and item['value'] == RC4_SIZE:
                    has_size = True
            elif kind == 'BinaryExpression' and item['operator'] == '^':
                has_xor = True
        if len(arrays) != 1:
            return None
        alphabet = None
        for text in strings:
            if len(text) == ALPHABET_LENGTH and set(text) <= BASE64_CHARACTERS and len(set(text)) == ALPHABET_LENGTH:
                alphabet = text
        if alphabet is None:
            if any(text == 'decodeURIComponent' for text in strings) or has_xor:
                return None
            variant = 'plain'
        else:
            variant = 'rc4' if has_xor and has_size else 'base64'
        node = binding.node
        return Decoder(binding, self.arrays[arrays.pop()], offset, variant, alphabet, node)

    def offset(self, node, param):
        """
        The constant a decoder adds to its index in its first statement.

        Args:
            node (dict): The first statement.
            param (Binding): The index parameter.

        Returns:
            float: The offset, or None when the statement is not `i = i - n`, `i -= n` or the like.
        """
        if node['type'] != 'ExpressionStatement':
            return None
        expression = node['expression']
        if expression['type'] != 'AssignmentExpression' or expression['left']['type'] != 'Identifier' or \
                self.analysis.binding_of(expression['left']) is not param:
            return None
        operator = expression['operator']
        right = expression['right']
        try:
            if operator in ('-=', '+='):
                value = to_number(self.evaluator.value(right, {}))
                return -value if operator == '-=' else value
            if operator == '=' and right['type'] == 'BinaryExpression' and right['operator'] in ('-', '+') and \
                    right['left']['type'] == 'Identifier' and self.analysis.binding_of(right['left']) is param:
                value = to_number(self.evaluator.value(right['right'], {}))
                return -value if right['operator'] == '-' else value
        except Unknown:
            return None
        return None

    def find_helpers(self):
        """
        Find aliases and wrappers, repeating until wrappers of wrappers are found too.
        """
        changed = True
        while changed:
            changed = False
            for binding in self.analysis.bindings:
                if binding in self.targets or binding in self.arrays or binding.declarations != 1 or binding.writes:
                    continue
                helper = self.alias(binding) or self.wrapper(binding)
                if helper is not None:
                    self.targets[binding] = helper
                    changed = True

    def alias(self, binding):
        """
        Read an alias.

        Args:
            binding (Binding): The candidate.

        Returns:
            Alias: The alias, or None.
        """
        node = binding.node
        if binding.kind not in DECLARING_KINDS or node['type'] != 'VariableDeclarator' or \
                node['id']['type'] != 'Identifier' or node['init'] is None or node['init']['type'] != 'Identifier':
            return None
        target = self.analysis.binding_of(node['init'])
        if target not in self.targets:
            return None
        return Alias(binding, target, node)

    def wrapper(self, binding):
        """
        Read a wrapper function: a return of a call, after any argument tables it declares.

        Args:
            binding (Binding): The candidate.

        Returns:
            Wrapper: The wrapper, or None.
        """
        function = function_of(binding)
        if function is None or any(param['type'] != 'Identifier' for param in function['params']):
            return None
        statements = body_statements(function)
        if not statements or statements[-1]['type'] != 'ReturnStatement':
            return None
        for statement in statements[:-1]:
            if statement['type'] != 'VariableDeclaration' or not all(
                    self.declarator_binding.get(id(declarator)) in self.tables
                    for declarator in statement['declarations']):
                return None
        call = statements[-1]['argument']
        if call is None or call['type'] != 'CallExpression' or call['callee']['type'] != 'Identifier':
            return None
        if any(argument['type'] == 'SpreadElement' for argument in call['arguments']):
            return None
        target = self.analysis.binding_of(call['callee'])
        if target not in self.targets:
            return None
        scope = self.analysis.scopes[id(function)]
        params = [scope.names.get(param['name']) for param in function['params']]
        return Wrapper(binding, target, call, params, binding.node)

    def find_tables(self):
        """
        Find constant object tables that calls read their arguments from.
        """
        slots = self.analysis.slots
        for binding in self.analysis.bindings:
            node = binding.node
            if binding.kind not in DECLARING_KINDS or binding.declarations != 1 or binding.writes or \
                    node['type'] != 'VariableDeclarator' or node['id']['type'] != 'Identifier' or \
                    node['init'] is None or node['init']['type'] != 'ObjectExpression' or not binding.refs:
                continue
            table = {}
            for prop in node['init']['properties']:
                if prop['type'] != 'Property' or prop['computed'] or prop['kind'] != 'init' or prop['method']:
                    table = None
                    break
                key = prop['key']
                name = key['name'] if key['type'] == 'Identifier' else key.get('value')
                value = prop['value']
                constant = value['type'] == 'Literal' and value['kind'] in ('number', 'string')
                negative = value['type'] == 'UnaryExpression' and value['operator'] == '-' and \
                    value['argument']['type'] == 'Literal' and value['argument']['kind'] == 'number'
                if name.__class__ is not str or not (constant or negative):
                    table = None
                    break
                table[name] = value
            if not table:
                continue
            safe = True
            for ref in binding.refs:
                container, field = slots.get(id(ref.node), (None, None))
                if container.__class__ is not dict or container.get('type') != 'MemberExpression' or field != 'object':
                    safe = False
                    break
                outer, outer_field = slots.get(id(container), (None, None))
                if outer.__class__ is dict and (
                        (outer.get('type') == 'AssignmentExpression' and outer_field == 'left') or
                        outer.get('type') == 'UpdateExpression' or
                        (outer.get('type') == 'UnaryExpression' and outer.get('operator') == 'delete')):
                    safe = False
                    break
            if safe:
                self.tables[binding] = table
                self.table_nodes[binding] = node

    def find_rotations(self):
        """
        Find the rotation call of each array and rotate the array the way it would at load time.
        """
        found = {}
        for call in self.analysis.immediate:
            arguments = call['arguments']
            if len(arguments) != 2 or arguments[0]['type'] != 'Identifier':
                continue
            array_binding = self.analysis.binding_of(arguments[0])
            if array_binding not in self.arrays:
                continue
            found.setdefault(array_binding, []).append(call)
        for array_binding, calls in found.items():
            if len(calls) != 1:
                self.blocked.add(array_binding)
                continue
            self.rotations[array_binding] = calls[0]
        self.block_unknown_uses()
        for array_binding, call in list(self.rotations.items()):
            if array_binding in self.blocked or not self.rotate(self.arrays[array_binding], call):
                self.blocked.add(array_binding)
                del self.rotations[array_binding]

    def block_unknown_uses(self):
        """
        Block every array that code other than its decoders and its rotation refers to.

        Such code could reorder or change the array in ways the inliner does not model.
        """
        known = {}
        for binding, array in self.arrays.items():
            roots = [array.node]
            roots.extend(decoder.node for decoder in self.decoders.values() if decoder.array is array)
            if binding in self.rotations:
                roots.append(self.rotations[binding])
            inside = set()
            for root in roots:
                inside.update(id(item) for item in subtree(root))
            known[binding] = inside
        for binding, inside in known.items():
            if any(id(ref.node) not in inside for ref in binding.refs):
                self.blocked.add(binding)

    def rotate(self, array, call):
        """
        Apply one rotation call to an array.

        Args:
            array (StringArray): The array.
            call (dict): The rotation CallExpression.

        Returns:
            bool: True when the rotation was understood and applied.
        """
        function = call['callee']
        try:
            count = self.evaluator.value(call['arguments'][1], {})
        except Unknown:
            return False
        nodes = subtree(function)
        uses_parse_int = any(item['type'] == 'Identifier' and item['name'] == 'parseInt' for item in nodes)
        if not uses_parse_int:
            steps = self.old_rotation_steps(function, count)
            if steps is None:
                return False
            if array.values:
                steps %= len(array.values)
                array.values = array.values[steps:] + array.values[:steps]
            return True
        checksum = self.checksum(function)
        if checksum is None:
            return False
        target = to_number(count)
        for _ in range(len(array.values)):
            try:
                value = to_number(self.evaluator.value(checksum, {}))
            except Unknown:
                value = float('nan')
            if value == target:
                return True
            array.values = array.values[1:] + array.values[:1]
        return False

    def old_rotation_steps(self, function, count):
        """
        Number of left rotations an old-style rotation function performs.

        Args:
            function (dict): The rotation function.
            count (object): Value of its second argument.

        Returns:
            int: The rotations, or None when the shape is not recognised.
        """
        if len(function['params']) != 2 or function['params'][1]['type'] != 'Identifier':
            return None
        number = to_number(count)
        if number != number or not float(number).is_integer():
            return None
        name = function['params'][1]['name']
        update = None
        for item in subtree(function):
            if item['type'] == 'CallExpression' and len(item['arguments']) == 1:
                argument = item['arguments'][0]
                if argument['type'] == 'UpdateExpression' and argument['operator'] == '++' and argument['prefix'] and \
                        argument['argument']['type'] == 'Identifier' and argument['argument']['name'] == name:
                    update = 'prefix'
                elif argument['type'] == 'Identifier' and argument['name'] == name and update is None:
                    update = 'plain'
        source_props = set()
        for item in subtree(function):
            if item['type'] == 'MemberExpression':
                prop = item['property']
                if prop['type'] == 'Literal' and prop['kind'] == 'string':
                    source_props.add(prop['value'])
                elif prop['type'] == 'Identifier' and not item['computed']:
                    source_props.add(prop['name'])
        if not {'push', 'shift'} <= source_props or update is None:
            return None
        return int(number) if update == 'prefix' else int(number) - 1

    def checksum(self, function):
        """
        The checksum expression of a new-style rotation.

        Args:
            function (dict): The rotation function.

        Returns:
            dict: The expression compared with the target, or None.
        """
        if len(function['params']) != 2 or function['params'][1]['type'] != 'Identifier':
            return None
        target_name = function['params'][1]['name']
        for item in subtree(function):
            if item['type'] != 'TryStatement':
                continue
            statements = item['block']['body']
            candidates = {}
            for statement in statements:
                if statement['type'] == 'VariableDeclaration':
                    for declarator in statement['declarations']:
                        if declarator['id']['type'] == 'Identifier' and declarator['init'] is not None:
                            candidates[declarator['id']['name']] = declarator['init']
                elif statement['type'] == 'IfStatement':
                    test = statement['test']
                    if test['type'] == 'BinaryExpression' and test['operator'] in ('===', '==') and \
                            test['left']['type'] == 'Identifier' and test['right']['type'] == 'Identifier' and \
                            test['right']['name'] == target_name and test['left']['name'] in candidates:
                        return candidates[test['left']['name']]
        return None

    def call_value(self, call, env):
        """
        The string a call of the machinery returns, for the evaluator.

        Args:
            call (dict): The CallExpression node.
            env (dict): Values of wrapper parameters by binding.

        Returns:
            str: The string, or None.
        """
        if call['callee']['type'] != 'Identifier':
            return None
        target = self.analysis.binding_of(call['callee'])
        if target not in self.targets:
            return None
        values = self.argument_values(call['arguments'], env)
        if values is None:
            return None
        return self.resolve(target, values, 0)

    def argument_values(self, arguments, env):
        """
        Static values of call arguments.

        Args:
            arguments (list): Argument nodes.
            env (dict): Values of wrapper parameters by binding.

        Returns:
            list: The values, or None when one is unknown.
        """
        values = []
        for argument in arguments:
            if argument['type'] == 'SpreadElement':
                return None
            try:
                values.append(self.evaluator.value(argument, env))
            except Unknown:
                return None
        return values

    def resolve(self, binding, values, depth):
        """
        The string a call of a decoder, alias or wrapper returns.

        Args:
            binding (Binding): The callee.
            values (list): Argument values.
            depth (int): Wrappers followed so far.

        Returns:
            str: The string, or None.
        """
        if depth > RESOLVE_DEPTH:
            return None
        helper = self.targets.get(binding)
        if helper is None:
            return None
        if helper.__class__ is Decoder:
            if helper.array.binding in self.blocked:
                return None
            return helper.decode(values)
        if helper.__class__ is Alias:
            return self.resolve(helper.target, values, depth + 1)
        env = {}
        for index, param in enumerate(helper.params):
            env[param] = values[index] if index < len(values) else UNDEFINED
        inner = self.argument_values(helper.call['arguments'], env)
        if inner is None:
            return None
        return self.resolve(helper.target, inner, depth + 1)

    def machinery_nodes(self):
        """
        Ids of every node inside the machinery, where calls must not be replaced.

        Returns:
            set: The node ids.
        """
        inside = set()
        roots = [array.node for array in self.arrays.values()]
        roots.extend(helper.node for helper in self.targets.values() if helper.__class__ is not Alias)
        roots.extend(self.rotations.values())
        for root in roots:
            inside.update(id(item) for item in subtree(root))
        return inside

    def inline(self):
        """
        Replace every resolvable call with its string.

        Returns:
            int: Number of calls replaced.
        """
        inside = self.machinery_nodes()
        self.replaced = set()
        count = 0
        for call in self.analysis.calls:
            if id(call) in inside or id(call) in self.replaced:
                continue
            target = self.analysis.binding_of(call['callee'])
            if target not in self.targets:
                continue
            value = self.call_value(call, {})
            if value is None:
                continue
            container, key = self.analysis.slots[id(call)]
            if container is None:
                continue
            container[key] = {'type': 'Literal', 'kind': 'string', 'value': value, 'raw': None}
            self.replaced.update(id(item) for item in subtree(call))
            count += 1
        return count

    def remove_unused(self):
        """
        Remove the machinery nothing refers to any more.
        """
        owner = {}
        units = []
        for binding, helper in self.targets.items():
            if helper.__class__ is not Decoder:
                units.append(('helper', [binding], [helper.node]))
        for binding, node in self.table_nodes.items():
            units.append(('table', [binding], [node]))
        groups = {}
        for binding, decoder in self.decoders.items():
            groups.setdefault(decoder.array.binding, []).append(binding)
        for array_binding, array in self.arrays.items():
            if array_binding in self.blocked:
                continue
            members = [array_binding] + groups.get(array_binding, [])
            nodes = [array.node] + [self.decoders[member].node for member in members[1:]]
            if array_binding in self.rotations:
                nodes.append(self.rotations[array_binding])
            units.append(('core', members, nodes))
        for index, unit in enumerate(units):
            for node in unit[2]:
                for item in subtree(node):
                    owner[id(item)] = index
        removed = set()
        changed = True
        while changed:
            changed = False
            for index, unit in enumerate(units):
                if index in removed:
                    continue
                live = False
                for binding in unit[1]:
                    for ref in binding.refs:
                        node_id = id(ref.node)
                        if node_id in self.replaced:
                            continue
                        holder = owner.get(node_id)
                        if holder == index or holder in removed:
                            continue
                        live = True
                        break
                    if live:
                        break
                if not live:
                    removed.add(index)
                    changed = True
        for index in removed:
            for node in units[index][2]:
                self.remove(node)

    def remove(self, node):
        """
        Remove one declaration or rotation call from the program.

        Args:
            node (dict): A FunctionDeclaration, VariableDeclarator or rotation CallExpression.
        """
        slots = self.analysis.slots
        container, key = slots.get(id(node), (None, None))
        if container is None:
            return
        kind = node['type']
        if kind == 'VariableDeclarator':
            remove_identity(container, node)
            if not container:
                owner = self.analysis.lists.get(id(container))
                declaration = owner[0] if owner else self.declaration_of(container)
                if declaration is not None:
                    self.remove_statement(declaration)
            return
        if kind == 'FunctionDeclaration':
            self.remove_statement(node)
            return
        self.remove_expression(node)

    def declaration_of(self, declarations):
        """
        The VariableDeclaration that owns a declarator list.

        Args:
            declarations (list): The list.

        Returns:
            dict: The declaration, or None.
        """
        for item in subtree(self.program):
            if item['type'] == 'VariableDeclaration' and item['declarations'] is declarations:
                return item
        return None

    def remove_statement(self, node):
        """
        Remove a statement from the list holding it.

        Args:
            node (dict): The statement.
        """
        container, key = self.analysis.slots.get(id(node), (None, None))
        if container.__class__ is list:
            remove_identity(container, node)

    def remove_expression(self, node):
        """
        Remove a rotation call that is a statement or an item of a statement's sequence.

        Args:
            node (dict): The CallExpression.
        """
        slots = self.analysis.slots
        container, key = slots.get(id(node), (None, None))
        if container.__class__ is dict and container.get('type') == 'UnaryExpression' and \
                container['operator'] in ('!', 'void'):
            node = container
            container, key = slots.get(id(node), (None, None))
        if container.__class__ is dict and container.get('type') == 'ExpressionStatement':
            self.remove_statement(container)
            return
        if container.__class__ is list:
            owner = self.analysis.lists.get(id(container))
            if owner is None or owner[0]['type'] != 'SequenceExpression':
                return
            sequence = owner[0]
            outer, outer_key = slots.get(id(sequence), (None, None))
            if not (outer.__class__ is dict and outer.get('type') == 'ExpressionStatement'):
                return
            remove_identity(container, node)
            if len(container) == 1:
                outer['expression'] = container[0]

    def run(self):
        """
        Find the machinery, inline the strings and remove what became unused.

        Returns:
            int: Number of calls replaced.
        """
        self.find_arrays()
        if not self.arrays:
            return 0
        self.find_decoders()
        if not self.decoders:
            return 0
        self.find_tables()
        self.find_helpers()
        self.find_rotations()
        count = self.inline()
        if count:
            self.remove_unused()
        return count


def remove_identity(items, node):
    """
    Remove a node from a list by identity.

    Args:
        items (list): The list.
        node (dict): The node.
    """
    for index, item in enumerate(items):
        if item is node:
            del items[index]
            return


def inline_string_arrays(program):
    """
    Replace obfuscator.io string array calls with their strings.

    Args:
        program (dict): Program node from `jsformat.parser.parse`, changed in place.

    Returns:
        int: Number of call sites replaced with string literals.
    """
    if not has_candidates(program):
        return 0
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(max(limit, RECURSION_LIMIT))
    try:
        return Inliner(program).run()
    finally:
        sys.setrecursionlimit(limit)
