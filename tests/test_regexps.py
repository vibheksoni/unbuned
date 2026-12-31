import struct
import unittest

from unbuned.bunaot.lift.regexps import EntryShape, RegExpTable, escape_pattern, flag_letters


class FakeImage(object):
    def __init__(self, data):
        """
        Hold a RegExps section.

        Args:
            data (bytes): The section bytes.
        """
        self.data = data

    def section(self, name):
        """
        Return the section.

        Args:
            name (str): Section name.

        Returns:
            bytes: The bytes held.
        """
        return self.data


class FakeText(object):
    def __init__(self, strings):
        """
        Hold strings by number.

        Args:
            strings (dict): Number to string.
        """
        self.strings = strings

    def string(self, number):
        """
        Look a string up.

        Args:
            number (int): String number.

        Returns:
            str: The string, or None.
        """
        return self.strings.get(number)


def record(pattern, flags):
    """
    Pack one 32-byte record.

    Args:
        pattern (int): String number of the pattern.
        flags (int): Raw flags.

    Returns:
        bytes: The record.
    """
    return struct.pack('<IIIIIIIHBB', pattern, 0, 0, 0, 0, 0, 0, flags, 4, 0)


class FlagTests(unittest.TestCase):
    def test_letters_follow_javascript_order(self):
        """
        Raw flag bits print as the letters JavaScript uses, in its order.
        """
        self.assertEqual(flag_letters(0), '')
        self.assertEqual(flag_letters(4), 'i')
        self.assertEqual(flag_letters(2 | 4 | 32), 'giu')
        self.assertEqual(flag_letters(1 | 128), 'dy')


class EscapeTests(unittest.TestCase):
    def test_bare_slashes_and_line_breaks_are_escaped(self):
        """
        Slashes outside a class and line breaks are escaped; escapes stay.
        """
        self.assertEqual(escape_pattern('a/b'), 'a\\/b')
        self.assertEqual(escape_pattern('[/]'), '[/]')
        self.assertEqual(escape_pattern('a\\/b'), 'a\\/b')
        self.assertEqual(escape_pattern('a\nb'), 'a\\nb')
        self.assertEqual(escape_pattern(''), '(?:)')


class TableTests(unittest.TestCase):
    def test_literal_uses_stored_or_given_flags(self):
        """
        A record prints with its stored flags unless the code passes its own.
        """
        data = record(7, 0) + record(8, 4)
        table = RegExpTable(FakeImage(data), FakeText({7: '\\b(go on)\\b', 8: 'x/y'}))
        self.assertEqual(table.literal(0), '/\\b(go on)\\b/')
        self.assertEqual(table.literal(1), '/x\\/y/i')
        self.assertEqual(table.literal(0, 2), '/\\b(go on)\\b/g')

    def test_unknown_records_print_nothing(self):
        """
        Numbers outside the table, or values that are not constants, give None.
        """
        table = RegExpTable(FakeImage(record(7, 0)), FakeText({7: 'a'}))
        self.assertIsNone(table.literal(1))
        self.assertIsNone(table.literal(None))
        self.assertIsNone(table.literal(-1))


class ShapeTests(unittest.TestCase):
    def test_matcher_body_proves_the_record_and_the_subject(self):
        """
        A body that scales a copy of r10 by 32 indexes records, and its first
        string value load names the subject register through register copies.
        """
        body = [
            'mov rdx, rax',
            'mov r8, qword ptr [rdx + 8]',
            'mov r12d, r10d',
            'shl r12d, 5',
        ]
        shape = EntryShape({}, {'rdx': 'rax'}, body)
        self.assertTrue(shape.indexes_records())
        self.assertEqual(shape.subject_register(), 'rax')

    def test_body_without_record_scaling_is_not_a_matcher(self):
        """
        Without the scaled copy of r10 the record number is not proven.
        """
        shape = EntryShape({}, {}, ['mov r8, qword ptr [rsi + 8]', 'shl r12d, 5'])
        self.assertFalse(shape.indexes_records())
        self.assertEqual(shape.subject_register(), 'rsi')


if __name__ == '__main__':
    unittest.main()
