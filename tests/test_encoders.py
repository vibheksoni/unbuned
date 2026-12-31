import base64
import json
import os
import sys
import time
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unbuned.jsformat.unpack.encoders import decode_encoded, join_surrogates
from unbuned.jsformat.unpack.encoders_aaencode import decode_aaencode
from unbuned.jsformat.unpack.encoders_jjencode import decode_jjencode
from unbuned.jsformat.unpack.encoders_jsfuck import decode_jsfuck
from unbuned.jsformat.unpack.encoders_values import (
    cook_literal, date_text, function_text, js_escape, js_unescape, native, number_text, radix_text, regexp_source,
    string_number,
)

FIXTURES = (
    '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'
    'AJh9u4Wk6XAWRs/WlcWqCQlAAqyaAAbA7OiqmX7jlmKhQyKCXbDLYgdgAMweLXapFY9bi0AuyGWpAzAAZm+XuoI7MGpLvPyFyVWVS87G5D6t'
    '6tuU9C8NYIWFMCAMVlgAA2D2aIXNacsRPBq34LPcan2gBWiBp2vzgh6ewI2cgYahYeQMgAEwvKAHCQEUkRC8oAd5gDyAYqFY5AGAATC8oGf/'
    'X9BT7kUa6ebHwocE2UK2CEB8SIhEaBgaRiQiEgEMIhEfElAEikgIfEjIAygWikUeIA8ADPIAH9IofEjFN03jyYHyoDxkGJ4cpBo0DA0j1ZBq'
    'AAaphicHKAJFJASeHOQBFAvFIg+QBwAGeYAnZwSeHG1nw0Aw0D4wUL5iOo00mgaYoA7U7Trqku88KxQ4ASdMe5j2MO1BsVAspj0AA2Aw7WHa'
    'a2XaS0fmfYOwICzItgHAAJg92TYUdww6s0csljEqgkSQiFERoyJGRSgWikUdABgAg1ERo2I7o+KI4Vrn3OLKrHHuMfNOem9PZFrTw6kxWU5/'
    'Jn7+iwPTemYfHh2fzJ6/OD17+ctXr88v5r9a/Po3v/2jP/6TP/2zP/+Lv/yrv/6bv/27v/+Hf/ynf/6Xf/23f/+P//yv/3aWy9Ub+bvLt1fv'
    'rm+++/72/Q93P967H/7n46fPDz/975ff/9/jH56+Lj9PV4fO9P2nm4erH45+vLy9P7r+6fLu6PLT1e2tV4FMp6u6Ma84lXHqkrAy8fa4snlb'
    '9JRWq2kFNUT3b7X7Ny1G44Whl9aUPaeil95u3L16Su48UusIKda1zVyDHTXZqvpGF3XSILJ+dlQl6JCqa9Je0veXSf2cmo5m8yFtN64dBrfr'
    'CNcY5sRdW0VwTr6TrRJqaVOb4ig6qqLr9U7rCtStYP29XLOtX92O7Doje5mb/c3S/mhpCJbqh7Ryc7tGlDr51C6wWfVatKhtT3Tqxk4DMakz'
    'FJN6gzGpPxyThgMyaTMkNbg/1s+W0ymrOtWpXKGVEevn2bAKbardur3dequHDu9l4JqNXtMhbDOOrQez24j2MKx9jW3/A5wb5TJRVpVF67Lr'
    'Pdm1jpu0c+GduzLbn/UNvk6TfWy31GUm5a7Z6oax//y7jE8LaqujI5tZx5wO8qTc3tQ194Eq3U/e3ceu1VLVPyR7WNK6CLNexO9A2dbf6lRs'
    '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'
)
JJENCODE_HELLO = (
    '$=~[];$={___:++$,$$$$:(![]+"")[$],__$:++$,$_$_:(![]+"")[$],_$_:++$,$_$$:({}+"")[$],$$_$:($[$]+"")[$],_$$'
    ':++$,$$$_:(!""+"")[$],$__:++$,$_$:++$,$$__:({}+"")[$],$$_:++$,$$$:++$,$___:++$,$__$:++$};$.$_=($.$_=$+""'
    ')[$.$_$]+($._$=$.$_[$.__$])+($.$$=($.$+"")[$.__$])+((!$)+"")[$._$$]+($.__=$.$_[$.$$_])+($.$=(!""+"")[$._'
    '_$])+($._=(!""+"")[$._$_])+$.$_[$.$_$]+$.__+$._$+$.$;$.$$=$.$+(!""+"")[$._$$]+$.__+$._+$.$+$.$$;$.$=($._'
    '__)[$.$_][$.$_];$.$($.$($.$$+"\\""+$.$$__+$._$+"\\\\"+$.__$+$.$_$+$.$$_+"\\\\"+$.__$+$.$$_+$._$$+$._$+(![]+""'
    ')[$._$_]+$.$$$_+"."+(![]+"")[$._$_]+$._$+"\\\\"+$.__$+$.$__+$.$$$+"(\\\\\\"\\\\"+$.__$+$.$_$+$.___+"\\\\"+$.__$+$'
    '.$_$+$.__$+"\\\\\\")"+"\\"")())();'
)


def load_fixtures():
    """
    Unpack the encoded samples made with the reference encoders.

    Returns:
        list: [name, encoded text, expected source] triples.
    """
    return json.loads(zlib.decompress(base64.b64decode(''.join(FIXTURES))).decode('ascii'))


class EncodedFixtureTests(unittest.TestCase):
    """
    Decode output of JSFuck 0.4.0, current JSFuck, AAEncode and JJEncode.
    """

    @classmethod
    def setUpClass(cls):
        """
        Unpack the fixtures once.
        """
        cls.fixtures = load_fixtures()

    def test_fixtures(self):
        """
        Every encoded sample decodes to the source its encoder was given.
        """
        for name, encoded, expected in self.fixtures:
            with self.subTest(name=name):
                self.assertEqual(decode_encoded(encoded), expected)

    def test_surrounding_space_and_semicolon(self):
        """
        White space around the script and a trailing semicolon are ignored.
        """
        for name, encoded, expected in self.fixtures[:4]:
            with self.subTest(name=name):
                self.assertEqual(decode_encoded('\n  ' + encoded + ' ;\n'), expected)

    def test_jjencode_inline(self):
        """
        A compact JJEncode sample decodes, also through its own decoder.
        """
        self.assertEqual(decode_encoded(JJENCODE_HELLO), 'console.log("hi")')
        self.assertEqual(decode_jjencode(JJENCODE_HELLO), 'console.log("hi")')

    def test_truncated(self):
        """
        Cut-off encodings are rejected rather than half decoded.
        """
        for name, encoded, expected in self.fixtures:
            with self.subTest(name=name):
                self.assertIsNone(decode_encoded(encoded[:len(encoded) // 3]))


class JSFuckTests(unittest.TestCase):
    """
    Small JSFuck expressions with known values.
    """

    def test_primitives(self):
        """
        Coercions give the strings JavaScript gives.
        """
        self.assertEqual(decode_jsfuck('![]+[]'), 'false')
        self.assertEqual(decode_jsfuck('(![]+[])[+[]]'), 'f')
        self.assertEqual(decode_jsfuck('([][[]]+[])[+!+[]]'), 'n')
        self.assertEqual(decode_jsfuck('(+[![]]+[])[+[]]'), 'N')
        self.assertEqual(decode_jsfuck('[+!+[]]+[+[]]'), '10')
        self.assertEqual(decode_jsfuck('(+(+!+[]+(!+[]+[])[!+[]+!+[]+!+[]]+[+!+[]]+[+[]]+[+[]]+[+[]])+[])'),
                         'Infinity')

    def test_non_string_results(self):
        """
        Expressions that build no string give None.
        """
        self.assertIsNone(decode_jsfuck('+[]'))
        self.assertIsNone(decode_jsfuck('[]'))
        self.assertIsNone(decode_jsfuck('![]'))

    def test_malformed(self):
        """
        Unbalanced or unsupported input gives None.
        """
        self.assertIsNone(decode_jsfuck('[[]'))
        self.assertIsNone(decode_jsfuck('[]]'))
        self.assertIsNone(decode_jsfuck('[]()'))
        self.assertIsNone(decode_jsfuck('(' * 5000 + '[]' + ')' * 5000))
        self.assertIsNone(decode_jsfuck('![];![]'))


class RejectionTests(unittest.TestCase):
    """
    Text that is not wholly encoded.
    """

    def test_plain_code(self):
        """
        Ordinary scripts, empty text and look-alikes give None.
        """
        for text in ('', '   ', 'console.log(1)', '[1, 2, 3]', '[] + []; foo()', '$ = ~[]; $.x = 1;',
                     'var a = "(\uff9f\u0414\uff9f)";', '<html></html>'):
            with self.subTest(text=text):
                self.assertIsNone(decode_encoded(text))

    def test_large_input_is_cheap(self):
        """
        A large ordinary bundle is turned away without scanning it.
        """
        text = 'var a = 1;\n' * 2000000
        start = time.perf_counter()
        self.assertIsNone(decode_encoded(text))
        self.assertLess(time.perf_counter() - start, 0.05)

    def test_corrupt_aaencode(self):
        """
        An AAEncode script with a foreign digit expression is rejected.
        """
        name, encoded, expected = next(item for item in load_fixtures() if item[0] == 'aaencode-ascii')
        self.assertEqual(decode_aaencode(encoded), expected)
        self.assertIsNone(decode_aaencode(encoded.replace('(c^_^o)', '(x^_^o)', 3)))


class ValueTests(unittest.TestCase):
    """
    The JavaScript conversions the evaluator relies on.
    """

    def test_number_text(self):
        """
        Number::toString picks plain or exponent form as JavaScript does.
        """
        cases = {
            0.0: '0', -0.0: '0', 1.0: '1', -1.5: '-1.5', 123.456: '123.456', 1e21: '1e+21', 1.1e21: '1.1e+21',
            1e20: '100000000000000000000', 1e-6: '0.000001', 1e-7: '1e-7', 1e-10: '1e-10', 1e100: '1e+100',
            0.1 + 0.2: '0.30000000000000004', float('nan'): 'NaN', float('inf'): 'Infinity',
            float('-inf'): '-Infinity',
        }
        for value, text in cases.items():
            with self.subTest(value=value):
                self.assertEqual(number_text(value), text)

    def test_radix_text(self):
        """
        Number.prototype.toString with a radix.
        """
        self.assertEqual(radix_text(35.0, 36), 'z')
        self.assertEqual(radix_text(255.0, 16), 'ff')
        self.assertEqual(radix_text(-5.0, 2), '-101')
        self.assertEqual(radix_text(0.0, 20), '0')

    def test_string_number(self):
        """
        StringToNumber accepts JavaScript numeric text only.
        """
        self.assertEqual(string_number(' 12 '), 12.0)
        self.assertEqual(string_number(''), 0.0)
        self.assertEqual(string_number('0x1f'), 31.0)
        self.assertEqual(string_number('-Infinity'), float('-inf'))
        self.assertNotEqual(string_number('1a'), string_number('1a'))
        self.assertNotEqual(string_number('inf'), string_number('inf'))

    def test_text_forms(self):
        """
        Dates, native functions and regular expression sources print like V8.
        """
        self.assertEqual(date_text(0), 'Thu Jan 01 1970 00:00:00 GMT+0000 (Coordinated Universal Time)')
        self.assertEqual(date_text(200000000)[:10], 'Sat Jan 03')
        self.assertEqual(function_text(native('flat')), 'function flat() { [native code] }')
        self.assertEqual(regexp_source('/'), '\\/')
        self.assertEqual(regexp_source('[/]\\/'), '[/]\\/')

    def test_escapes(self):
        """
        escape, unescape and string literal escapes round as JavaScript does.
        """
        self.assertEqual(js_escape('a b<\u00e9\u4e16'), 'a%20b%3C%E9%u4E16')
        self.assertEqual(js_unescape('a%20b%3C%E9%u4E16%zz'), 'a b<\u00e9\u4e16%zz')
        self.assertEqual(cook_literal('\\x41\\u0042\\103\\n\\"\\u{1F600}\\q'), 'ABC\n"\U0001f600q')
        self.assertEqual(cook_literal('\\ue9!'), '\u00e9!')

    def test_join_surrogates(self):
        """
        Surrogate pairs join and lone surrogates stay.
        """
        self.assertEqual(join_surrogates('a\ud83d\ude00b\ud800'), 'a\U0001f600b\ud800')
        self.assertEqual(join_surrogates('plain'), 'plain')
        self.assertIsNone(join_surrogates(None))


if __name__ == '__main__':
    unittest.main()
