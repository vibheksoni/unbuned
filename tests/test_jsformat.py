import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unbuned.jsformat import ParseError, format_js
from unbuned.jsformat.parser import parse

TRICKY = [
    'var a=1,b=function(){return this}',
    'async (a,{b,c:[d=1]},...e)=>{await a;for await(const x of y);}',
    'class A extends B{static #x=1;get y(){return 1}static{a()}async*g(){yield*a}constructor(){super()}}',
    'a?.b?.[c]?.(d);(a?.b).c',
    'label:for(;;){break label}',
    'let {a,...b}=c;[a,b]=[b,a]',
    '`a${b}c${`d${e}`}`;tag`x${y}`',
    'x=/[/]+/g.test(y)/2',
    'export const __x={a:(function(e,t){})};export default function(){}',
    'import a,{b as c} from "d";import * as e from "f";export{a as b2,c as d2};export*from"x"',
    'switch(a){case 1:b();default:c()}',
    'try{}catch{}finally{}',
    'new a.b.c(d)(e);new new X()();new(a())();new(a.b())()',
    'for(const[a,b]of c);for(a in b);for(var i=0,j;i<n;i++);for(var x=("a"in b);;);',
    'do x();while(y)z()',
    '({a,b}=c);!function(){}();({}).x;1..toString()',
    '(-1)**2;a**-b;-(-a);+(+a);- --a;a??(b||c);(a??b)||c',
    'o={async x(){},get [k](){},set v(a){},*g(){},async*h(){},"s":1,2:3,[c]:4,get:5,set(){},async}',
    'x=()=>({}).a;y=()=>({a}=b);z=async x=>x',
    'a\n++b',
    'async function f(){using a=b();await using c=d;for(using x of y);using\nq;var using=1;using in o}',
    '"use strict";a="\\x41\\u0042\\n\\0\\u2028\\ud800";b=\'"\'',
]


def strip(node):
    """
    Drop the fields formatting is allowed to change.

    Args:
        node (object): A node, list or value.

    Returns:
        object: The comparable form.
    """
    if isinstance(node, dict):
        kept = {key: strip(value) for key, value in node.items()
                if key not in ('comments', 'inner', 'trailing', 'raw', 'directive', 'shorthand')}
        if node.get('type') == 'Literal' and node.get('kind') in ('regex', 'bigint'):
            kept['raw'] = node['raw']
        return kept
    if isinstance(node, (list, tuple)):
        return [strip(item) for item in node]
    return node


class RoundTripTests(unittest.TestCase):

    def test_layout_keeps_the_syntax_tree(self):
        """
        Layout keeps the syntax tree.
        """
        for source in TRICKY:
            printed = format_js(source, readable=False)
            self.assertEqual(strip(parse(source)[0]), strip(parse(printed)[0]), source)

    def test_layout_is_stable(self):
        """
        Layout is stable.
        """
        for source in TRICKY:
            printed = format_js(source)
            self.assertEqual(printed, format_js(printed), source)

    def test_invalid_source_raises(self):
        """
        Invalid source raises.
        """
        with self.assertRaises(ParseError):
            format_js('a = ;')


class LayoutTests(unittest.TestCase):

    def test_short_object_stays_on_one_line(self):
        """
        Short object stays on one line.
        """
        self.assertEqual(format_js('r.d(t,{e:()=>o})'), 'r.d(t, { e: () => o });')

    def test_function_body_breaks(self):
        """
        Function body breaks.
        """
        self.assertEqual(format_js('function f(a,b){return a+b}'), 'function f(a, b) {\n  return a + b;\n}')

    def test_long_call_breaks_arguments(self):
        """
        Long call breaks arguments.
        """
        printed = format_js('someFunction(argumentNumberOne, argumentNumberTwo, argumentNumberThree, argumentNumberFour, x)',
                            width=60)
        self.assertEqual(printed, 'someFunction(\n  argumentNumberOne,\n  argumentNumberTwo,\n  argumentNumberThree,\n'
                                  '  argumentNumberFour,\n  x,\n);')

    def test_last_function_argument_is_hugged(self):
        """
        Last function argument is hugged.
        """
        self.assertEqual(format_js('a.forEach(function(x){b(x)})'), 'a.forEach(function (x) {\n  b(x);\n});')

    def test_mixed_logical_operators_get_parentheses(self):
        """
        Mixed logical operators get parentheses.
        """
        self.assertEqual(format_js('x=a&&b||c'), 'x = (a && b) || c;')

    def test_strings_are_decoded_and_requoted(self):
        """
        Strings are decoded and requoted.
        """
        self.assertEqual(format_js("a='\\x41\\u00e9'"), 'a = "A\u00e9";')
        self.assertEqual(format_js("a='say \"hi\"'"), "a = 'say \"hi\"';")

    def test_invisible_characters_stay_escaped(self):
        """
        Invisible characters stay escaped.
        """
        self.assertEqual(format_js('a="\\u200b\\ud800"'), 'a = "\\u200b\\ud800";')

    def test_numbers_are_normalised(self):
        """
        Numbers are normalised.
        """
        self.assertEqual(format_js('a=[1e3,.5,5.,0XFF,1e-7]'), 'a = [1000, 0.5, 5, 0xff, 1e-7];')

    def test_comments_are_kept(self):
        """
        Comments are kept.
        """
        self.assertEqual(format_js('/* keep */\na();// end'), '/* keep */\na();\n// end')


class DeminifyTests(unittest.TestCase):

    def test_sequence_statements_are_split(self):
        """
        Sequence statements are split.
        """
        self.assertEqual(format_js('a(),b(),c()'), 'a();\nb();\nc();')

    def test_logical_statements_become_if(self):
        """
        Logical statements become if.
        """
        self.assertEqual(format_js('a&&b()'), 'if (a) {\n  b();\n}')
        self.assertEqual(format_js('a||b()'), 'if (!a) {\n  b();\n}')

    def test_conditional_statement_becomes_if_else(self):
        """
        Conditional statement becomes if else.
        """
        self.assertEqual(format_js('a?b():c?d():e()'),
                         'if (a) {\n  b();\n} else if (c) {\n  d();\n} else {\n  e();\n}')

    def test_return_sequence_is_split(self):
        """
        Return sequence is split.
        """
        self.assertEqual(format_js('function f(){return a(),b}'), 'function f() {\n  a();\n  return b;\n}')

    def test_literal_idioms(self):
        """
        Literal idioms.
        """
        self.assertEqual(format_js('x=[!0,!1,void 0,1/0,typeof y>"u"]'),
                         'x = [true, false, undefined, Infinity, typeof y === "undefined"];')

    def test_undefined_is_kept_when_rebound(self):
        """
        Undefined is kept when rebound.
        """
        self.assertEqual(format_js('var undefined=1;x=void 0'), 'var undefined = 1;\nx = void 0;')

    def test_yoda_and_negation(self):
        """
        Yoda and negation.
        """
        self.assertEqual(format_js('x="a"===y;z=!(a===b)'), 'x = y === "a";\nz = a !== b;')

    def test_bracket_access_becomes_dot(self):
        """
        Bracket access becomes dot.
        """
        self.assertEqual(format_js('a["b"]["c-d"]'), 'a.b["c-d"];')

    def test_declarations_are_split(self):
        """
        Declarations are split.
        """
        self.assertEqual(format_js('var a=1,b=2'), 'var a = 1;\nvar b = 2;')

    def test_negated_iife_loses_the_operator(self):
        """
        Negated iife loses the operator.
        """
        self.assertEqual(format_js('!function(){a()}()'), '(function () {\n  a();\n})();')

    def test_bodies_get_braces(self):
        """
        Bodies get braces.
        """
        self.assertEqual(format_js('if(a)b();else c()'), 'if (a) {\n  b();\n} else {\n  c();\n}')

    def test_comma_call_keeps_this_free_call(self):
        """
        Comma call keeps this free call.
        """
        self.assertEqual(format_js('(0,a.b)(c)'), '(0, a.b)(c);')


class RenameTests(unittest.TestCase):

    NAMES = [('module',), ('exports',), ('require', '__webpack_require__')]

    def test_wrapper_parameters_are_renamed(self):
        """
        Wrapper parameters are renamed.
        """
        printed = format_js('function m(e,t,r){r.d(t,{x:()=>o});function o(t){return t+e.id}}', parameter_names=self.NAMES)
        self.assertEqual(printed, 'function m(module, exports, require) {\n  require.d(exports, { x: () => o });\n\n'
                                  '  function o(t) {\n    return t + module.id;\n  }\n}')

    def test_shadowing_bindings_are_left_alone(self):
        """
        Shadowing bindings are left alone.
        """
        printed = format_js('function m(e){try{}catch(e){e()}for(let e of x)e;{let e=1;e}return e}',
                            parameter_names=self.NAMES)
        self.assertIn('catch (e) {\n    e();', printed)
        self.assertIn('for (let e of x) {\n    e;', printed)
        self.assertIn('return module;', printed)

    def test_name_already_used_falls_back(self):
        """
        Name already used falls back.
        """
        printed = format_js('function m(e,t,r){return require(r)}', parameter_names=self.NAMES)
        self.assertIn('function m(module, exports, __webpack_require__)', printed)
        self.assertIn('return require(__webpack_require__);', printed)


class UnpackTests(unittest.TestCase):

    def test_eval_of_constant_string_is_inlined(self):
        """
        Eval of constant string is inlined.
        """
        self.assertEqual(format_js('eval("a("+"1)")'), '/* unbuned: inlined from eval */\na(1);')

    def test_eval_of_unknown_value_is_kept(self):
        """
        Eval of unknown value is kept.
        """
        self.assertEqual(format_js('eval(x)'), 'eval(x);')

    def test_packer_is_unpacked(self):
        """
        Packer is unpacked.
        """
        packed = ("eval(function(p,a,c,k,e,d){return p}('0 1(){2 3}',62,4,'function|f|return|x'.split('|'),0,{}))")
        self.assertEqual(format_js(packed), '/* unbuned: inlined from eval */\nfunction f() {\n  return x;\n}')

    def test_url_encoded_input_is_decoded(self):
        """
        Url encoded input is decoded.
        """
        self.assertEqual(format_js('%61%28%31%29%3b'), 'a(1);')

    def test_constant_strings_fold(self):
        """
        Constant strings fold.
        """
        self.assertEqual(format_js('a=String.fromCharCode(104,105)+"!";b="cba".split("").reverse().join("")'),
                         'a = "hi!";\nb = "abc";')


if __name__ == '__main__':
    unittest.main()
