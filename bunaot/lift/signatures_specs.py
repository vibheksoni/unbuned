"""
Meanings of the stub families that compiled code calls, as the lifter reads them.

The recipes of `signatures_data_v<version>` say which registers an operand or
an immediate travels in, as the engine's `signatureOf` functions state. They
do not say which of the convention registers a family reads, how many
arguments it takes, or what JavaScript operation it performs. Each `Spec` here gives
those four things and a template, and `tools/verify_stub_signatures.py`
checks the register claims against the call sites of claude.exe.

The fields of a spec are:

* `template`: the JavaScript shape of the call, with the placeholders of
  `bunaot.lift.signatures`;
* `this`: whether the receiver travels in rax, the engine's `thisGPR`;
* `callee`: whether the function or the method key travels in r8, the
  engine's `calleeGPR`;
* `arguments`: how the arguments travel, one of `count` for the count of the
  key, `dynamic` for a count held in r10, `array` for one array operand in
  rdi, `explicit` for the operand list of the recipe and `unspecified` when the
  stub reads its operands without a declared list;
* `immediate`: `register` when the immediate travels in r10, `key` when the
  key itself carries it, and `none` when there is no immediate;
* `name`: where the name of the operation comes from, one of `site` for a
  site number, `identifier` for an identifier of the program, `form` for the
  form of the key, `table` for the table method of the form, or `none`.
"""

import collections

Spec = collections.namedtuple('Spec', ['template', 'this', 'callee', 'arguments', 'immediate', 'name'])

METHOD_AT_SITE = Spec('{this}.{name}({arguments})', True, False, 'count', 'register', 'site')
METHOD_BY_ID = Spec('{this}.{name}({arguments})', True, False, 'count', 'register', 'identifier')
BUILTIN_METHOD = Spec('{this}.{method}({arguments})', True, False, 'count', 'key', 'form')
BUILTIN_METHOD_AT_SITE = Spec('{this}.{name}({arguments})', True, False, 'count', 'register', 'site')
BUILTIN_BY_VALUE = Spec('{this}[{callee}]({arguments})', True, True, 'count', 'none', 'none')
CALL_VALUE = Spec('{callee}.call({this}, {arguments})', True, True, 'count', 'none', 'none')
CALL_VALUE_WITHOUT_THIS = Spec('{callee}({arguments})', False, True, 'count', 'none', 'none')
CALL_VALUE_DYNAMIC = Spec('{callee}.call({this}, {arguments})', True, True, 'dynamic', 'none', 'none')
CALL_LIST = Spec('{callee}.apply({this}, {array})', True, True, 'array', 'none', 'none')
CALL_WORDS_AND_ARRAY = Spec('{callee}.apply({this}, {arguments})', True, True, 'dynamic', 'none', 'none')
CALL_BUILTIN_FORM = Spec('{builtin}({arguments})', False, False, 'count', 'none', 'form')
CALL_COMPILED_METHOD = Spec('{this}.{method}({arguments})', True, False, 'count', 'register', 'form')
TABLE_METHOD = Spec('{owner}.{method}({arguments})', False, False, 'explicit', 'key', 'table')
ARRAY_OPERATION = Spec('{this}.{method}({arguments})', True, False, 'unspecified', 'register', 'form')

SPECS = {
    'CallMethodAtSite': METHOD_AT_SITE,
    'CallMethodAtSiteLending': METHOD_AT_SITE,
    'CallValue': CALL_VALUE,
    'CallValueWithoutThis': CALL_VALUE_WITHOUT_THIS,
    'CallValueCell': CALL_VALUE,
    'CallValueCellWithoutThis': CALL_VALUE_WITHOUT_THIS,
    'CallValueLending': CALL_VALUE,
    'CallValueWithCount': CALL_VALUE_DYNAMIC,
    'CallCellWithCount': CALL_VALUE_DYNAMIC,
    'CallInternalFunction': CALL_VALUE_WITHOUT_THIS,
    'CallHostFunctionCheckingResult': CALL_BUILTIN_FORM,
    'CallHostFunctionWithoutBoxedCall': CALL_VALUE,
    'CallHostGetter': Spec('{callee}.call({this})', True, True, 'count', 'none', 'none'),
    'CallBoxedBuiltin': Spec('{this}.{builtin}({arguments})', True, False, 'count', 'none', 'form'),
    'CallWithArray': CALL_LIST,
    'CallWithList': CALL_LIST,
    'CallWithWordsAndArray': CALL_WORDS_AND_ARRAY,
    'ConstructValue': Spec('new {callee}({arguments})', False, True, 'dynamic', 'none', 'none'),
    'CallMethodOfBuiltinClass': BUILTIN_METHOD,
    'CallMethodOfProvenBuiltinClass': BUILTIN_METHOD,
    'CallMethodOfBuiltinClassAtSite': BUILTIN_METHOD_AT_SITE,
    'CallMethodOfBuiltinClassAtSiteWithSharedPattern': BUILTIN_METHOD_AT_SITE,
    'CallMethodOfBuiltinClassWithSharedPattern': METHOD_BY_ID,
    'CallMethodOfBuiltinClassByValue': BUILTIN_BY_VALUE,
    'CallMethodOfProvenBuiltinClassByValue': BUILTIN_BY_VALUE,
    'CallMethodThatMayBeUnread': Spec('{this}.{method}({arguments})', True, True, 'count', 'none', 'form'),
    'CallMethodOfAnyReceiverThatMayBeUnread': Spec('{this}.{method}({arguments})', True, True, 'count', 'none', 'form'),
    'TryCallMethodOfBuiltinClass': BUILTIN_METHOD,
    'CallFunctionOfBuiltinAtSite': METHOD_AT_SITE,
    'CallToStringAtSite': Spec('{this}.{name}()', True, False, 'count', 'register', 'site'),
    'CallCompiledMethodOfArray': CALL_COMPILED_METHOD,
    'CallCompiledMethodOfArrayLending': CALL_COMPILED_METHOD,
    'CallMethodOfTable': TABLE_METHOD,
    'CallMethodOfProvenTable': TABLE_METHOD,
    'SearchArray': ARRAY_OPERATION,
    'FilterArray': ARRAY_OPERATION,
    'MapArrayToField': ARRAY_OPERATION,
    'MapArrayToNumber': ARRAY_OPERATION,
    'MapArrayToTest': ARRAY_OPERATION,
    'FoldArray': ARRAY_OPERATION,
    'FilterFieldPairs': ARRAY_OPERATION,
}
