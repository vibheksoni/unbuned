"""
Signatures of the shared stubs that compiled code calls, so that a call can be lifted to JavaScript.

Compiled code calls a shared stub with its operands in registers. The
signature of a stub says where each operand is, which register carries the
immediate of the key, how the arguments are passed, what the stub leaves in
its result and what it clobbers. `signature_of` builds it from the key of the
stub: the family and form it names, its count, and the immediate it carries.

The recipes come from the engine source through `signatures_data_v<version>`,
one module per image format version, and the meanings from `signatures_specs`. Inputs are named by role, and the roles are
the names a template uses:

* `this` is the receiver, in rax;
* `callee` is the function or the method key, in r8;
* `owner` is the table of a table method, in r8;
* `immediate` is the site number or identifier, in r10;
* `count` is an argument count held in r10 by a family whose count varies;
* `array` is an array of arguments, in rdi.

`arguments` lists the registers of the JavaScript arguments in order. A
`stack` marker means the remaining arguments are on the stack, from the word
at the stack pointer. A count below five uses the first registers only.

A template is a string of placeholders. `{this}`, `{callee}`, `{owner}`,
`{array}` and `{arguments}` stand for the values of those inputs and the
arguments, joined with commas. `{name}` stands for the site name or identifier
the immediate names, `{method}` for the method the family or form names, and
`{builtin}` for the builtin the form names. `{family}` stands for the family
name of a family without a spec.
"""

import collections

from . import signatures_data_v6, signatures_data_v8
from .signatures_specs import SPECS, Spec

StubSignature = collections.namedtuple(
    'StubSignature',
    ['family', 'form', 'inputs', 'arguments', 'result', 'clobbers', 'template', 'details'],
)

RECEIVER_REGISTER = 'rax'
CALLEE_REGISTER = 'r8'
COUNT_REGISTER = 'r10'
IMMEDIATE_REGISTER = 'r10'
ARGUMENT_REGISTERS = ('rdi', 'rsi', 'rdx', 'rcx')
STACK_MARKER = 'stack'
DYNAMIC_ARGUMENTS = ARGUMENT_REGISTERS + (STACK_MARKER,)
RESULT_REGISTERS = {'GPR': 'rax', 'FPR': 'xmm0', 'Flags': 'flags'}
CLOBBERS_BY_COLUMN = {'ClobbersLikeCall': 'call', 'ClobbersOnlyScratch': 'scratch'}
TABLE_METHOD_NAMES = {
    'MapDelete': 'delete',
    'MapGet': 'get',
    'MapHas': 'has',
    'MapSet': 'set',
    'SetAdd': 'add',
    'SetDelete': 'delete',
    'SetHas': 'has',
}
KEY_COMPARISONS = 3
ARGUMENT_ROLE_PREFIX = 'argument'
GENERIC_TEMPLATE = '{family}({arguments})'
RECIPE_MODULES = {6: signatures_data_v6, 8: signatures_data_v8}


def recipes_for(format_version):
    """
    Give the recipe module of the engine that writes an image format version.

    Args:
        format_version (int): Image format version, such as 6.

    Returns:
        module: The generated module, with `RECIPES`, `UNRESOLVED` and `TABLE_METHODS`.

    Raises:
        KeyError: When no recipes exist for the format version.
    """
    if format_version not in RECIPE_MODULES:
        raise KeyError('no stub signature recipes exist for image format {}'.format(format_version))
    return RECIPE_MODULES[format_version]


def condition_holds(condition, key):
    """
    Tell whether an operand's condition holds for a key.

    Args:
        condition (tuple|None): None, or `(kind, value)` such as `('table_method', 'MapSet')`.
        key (StubKey): The key of the stub.

    Returns:
        bool: True when the operand applies to the key.
    """
    if condition is None:
        return True
    kind, value = condition
    if kind == 'table_method':
        return table_method_of(key) == value
    return False


def table_method_of(key):
    """
    Name the table method that a key of a table call names.

    Args:
        key (StubKey): A key of the family `CallMethodOfTable` or `CallMethodOfProvenTable`.

    Returns:
        str: The name of the method, such as `MapSet`.
    """
    return recipes_for(key.tables.format_version).TABLE_METHODS[key.form // KEY_COMPARISONS]


def argument_registers_of(recipe, key):
    """
    List the argument registers that a recipe names for the operands of a key.

    Args:
        recipe (tuple): The recipe of the family.
        key (StubKey): The key of the stub.

    Returns:
        tuple: The registers of the operands named `argument<n>`, in order.
    """
    operands = recipe[1]
    named = [
        (role, register)
        for role, register, condition in operands
        if role.startswith(ARGUMENT_ROLE_PREFIX) and condition_holds(condition, key)
    ]
    return tuple(register for _, register in sorted(named, key=lambda item: item[0]))


def arguments_of(rule, recipe, key):
    """
    Work out the argument registers of a call from its rule and its key.

    Args:
        rule (str): One of `count`, `dynamic`, `array`, `explicit` or `unspecified`.
        recipe (tuple): The recipe of the family.
        key (StubKey): The key of the stub.

    Returns:
        tuple: The registers of the arguments in order, with `stack` marking the spill.
    """
    if rule == 'count':
        count = key.count
        if count <= len(ARGUMENT_REGISTERS):
            return ARGUMENT_REGISTERS[:count]
        return ARGUMENT_REGISTERS + (STACK_MARKER,)
    if rule == 'dynamic':
        return DYNAMIC_ARGUMENTS
    if rule == 'explicit':
        return argument_registers_of(recipe, key)
    return ()


def inputs_of(spec, recipe, key):
    """
    Name the registers that carry the operands of a call, by role.

    Args:
        spec (Spec): The meaning of the family.
        recipe (tuple): The recipe of the family.
        key (StubKey): The key of the stub.

    Returns:
        dict: Role to register, for the receiver, the callee, the table, the array, the count and the immediate.
    """
    inputs = {}
    if spec.this:
        inputs['this'] = RECEIVER_REGISTER
    if spec.callee:
        inputs['callee'] = CALLEE_REGISTER
    for role, register, condition in recipe[1]:
        if not condition_holds(condition, key) or role.startswith(ARGUMENT_ROLE_PREFIX):
            continue
        if role == 'owner':
            inputs['owner'] = register
        elif role == 'count':
            inputs['count'] = register
        elif spec.arguments == 'array':
            inputs['array'] = register
    if spec.immediate == 'register' and recipe[2] is not None:
        inputs['immediate'] = IMMEDIATE_REGISTER
    return inputs


def result_of(recipe):
    """
    Name the register that carries the result of a stub.

    Args:
        recipe (tuple): The recipe of the family.

    Returns:
        str|None: The register, `xmm0` for a double, `flags` for a condition, or None.
    """
    return RESULT_REGISTERS.get(recipe[3])


def clobbers_of(family):
    """
    Name what a stub clobbers, from its family's clobber column.

    Args:
        family (StubFamily): The family of the stub.

    Returns:
        str|None: `call` for a stub that clobbers like a call, `scratch` for one that clobbers only scratch registers.
    """
    for column in family.columns:
        if column in CLOBBERS_BY_COLUMN:
            return CLOBBERS_BY_COLUMN[column]
    return None


def method_of(spec, key):
    """
    Name the method that a key calls when its family names one.

    Args:
        spec (Spec): The meaning of the family.
        key (StubKey): The key of the stub.

    Returns:
        str|None: The JavaScript method name, or None when the family names none.
    """
    if spec.name == 'table':
        return TABLE_METHOD_NAMES[table_method_of(key)]
    if spec.name == 'form':
        return key.form_name
    return None


def immediate_meaning_of(spec):
    """
    Say what the immediate of a family stands for, as far as the source shows it.

    Args:
        spec (Spec): The meaning of the family.

    Returns:
        str|None: `site` or `identifier` for a register immediate of a site or name, `identifier` for the key of a builtin method, `unknown` for other immediates, or None when there is none.
    """
    if spec.immediate == 'none':
        return None
    if spec.immediate == 'key':
        return 'identifier' if spec.name == 'form' else 'unknown'
    if spec.name in ('site', 'identifier'):
        return spec.name
    return 'unknown'


def details_of(spec, recipe, key, family_name):
    """
    Collect the details of a signature that the lifter may need beyond its template.

    Args:
        spec (Spec): The meaning of the family.
        recipe (tuple): The recipe of the family.
        key (StubKey): The key of the stub.
        family_name (str): Name of the family.

    Returns:
        dict: The details, with the recipe's extra roles, the immediate's meaning and the source of the recipe.
    """
    _, _, immediate, _, filled_front, moved_front, filled_body = recipe
    return {
        'source': 'signatureOf' + family_name,
        'convention': recipe[0],
        'arguments_rule': spec.arguments,
        'immediate_meaning': immediate_meaning_of(spec),
        'immediate_value': key.immediate if spec.immediate == 'key' else None,
        'name_source': spec.name,
        'method': method_of(spec, key),
        'builtin': key.form_name if spec.name == 'form' else None,
        'count_register': COUNT_REGISTER if spec.arguments == 'dynamic' else None,
        'filled_front': filled_front[:2] if filled_front else None,
        'moved_front': moved_front[:2] if moved_front else None,
        'filled_body': filled_body[:2] if filled_body else None,
        'receiver_alternative': moved_front[1] if moved_front else None,
    }


def generic_spec(recipe):
    """
    Give a family without a spec the meaning that its recipe alone allows.

    Args:
        recipe (tuple): The recipe of the family.

    Returns:
        Spec: A spec whose template names the family and whose immediate is in r10 when the recipe has one.
    """
    immediate = 'register' if recipe[2] is not None else 'none'
    return Spec(GENERIC_TEMPLATE, False, False, 'count', immediate, 'none')


def signature_of(stub_key):
    """
    Describe how compiled code calls the stub of a key.

    Args:
        stub_key (StubKey): The key of the stub, decoded against the engine tables of its image.

    Returns:
        StubSignature|None: The signature, or None when the key has no family or the family has no recipe.
    """
    family = stub_key.family
    if family is None:
        return None
    recipe = recipes_for(stub_key.tables.format_version).RECIPES.get(family.name)
    if recipe is None:
        return None
    spec = SPECS.get(family.name)
    if spec is None:
        spec = generic_spec(recipe)
    details = details_of(spec, recipe, stub_key, family.name)
    details['spec'] = 'specified' if family.name in SPECS else 'generic'
    return StubSignature(
        family.name,
        stub_key.form_name,
        inputs_of(spec, recipe, stub_key),
        arguments_of(spec.arguments, recipe, stub_key),
        result_of(recipe),
        clobbers_of(family),
        spec.template,
        details,
    )
