import itertools
import mmap
import os
import struct
import unittest

from unbuned import bunaot
from unbuned import cli as unbuned
from unbuned.bunaot.errors import ImageError
from unbuned.bunaot.prefix_code import read_codes
from unbuned.bunaot.side_tables import FaultSites, SideTables, UnitSideTable, flag_names
from unbuned.bunaot.side_tables_calls import CallSite, Handler, InlineFrame
from unbuned.bunaot.side_tables_faults import LaterWords, decode_throw
from unbuned.bunaot.side_tables_stream import CodedStream, SideTableKind, plain_varint, zigzag_decode
from unbuned.bunaot.sites import ARM64_LINUX_LAYOUT, X86_64_LAYOUT, InstanceLayout, InstanceSizes, SiteNames
from unbuned.bunaot.text import IdentifierEntry

CLAUDE_PATH = 'C:/Users/win/.local/bin/claude.exe'
KIB = 1024
SITES_TEST_IDENTIFIERS = 70200


def identity_codes(number_of_codes):
    """
    Build a block of prefix codes in which every symbol is its own byte value.

    Args:
        number_of_codes (int): Number of codes in the block.

    Returns:
        bytes: The block, places and tables, as a section opens with it.
    """
    table_size = 256 * 2 + 4 + 15
    tables_at = 4 * (number_of_codes + 1)
    places = [((tables_at + index * table_size) << 6) | 56 for index in range(number_of_codes)]
    places.append((tables_at + number_of_codes * table_size) << 6)
    short_words = struct.pack('<256H', *[0x800 | symbol for symbol in range(256)])
    table = short_words + struct.pack('<HH', 0, 0) + bytes(15)
    return struct.pack('<{}I'.format(len(places)), *places) + table * number_of_codes


class FakeText(object):
    """
    Stands in for `ImageText` with names that carry their numbers.
    """

    def identifier_entries(self):
        """
        Every identifier, as a list.

        Returns:
            list: IdentifierEntry per identifier number.
        """
        return list(self.identifiers())

    def identifiers(self):
        """
        Yield identifiers named after their numbers.

        Returns:
            generator: IdentifierEntry per identifier number.
        """
        for number in range(SITES_TEST_IDENTIFIERS):
            yield IdentifierEntry(number, 'Text', None, 'name{}'.format(number))

    def string(self, number):
        """
        Name a string number.

        Args:
            number (int): String number.

        Returns:
            str: Text that carries the number.
        """
        return 'string{}'.format(number)


def side_table_offsets(image):
    """
    Read the side-table offset of every function, from the `Functions` section.

    Args:
        image (Image): The image whose `Functions` section to read.

    Returns:
        list: The offset of each function's side table in `SideTables`.
    """
    data = image.section('Functions')
    count = image.function_count
    words = struct.unpack('<{}I'.format(len(data) // 4), data)
    if words[0] == 0xFFFFFFFF:
        return [words[3 + index] for index in range(count)]
    listed_at = 3 + (count + 1) // 2 + (count + 31) // 32 * 3
    group_at = 3 + (count + 1) // 2
    steps = struct.unpack_from('<{}H'.format(count), data, 12)
    offsets = []
    for index in range(count):
        step = steps[index]
        if step & 0x8000:
            offsets.append(words[listed_at + (step & ~0x8000)])
        else:
            offsets.append(words[group_at + index // 32 * 3 + 2] + step)
    return offsets


def unit_section(unit_bytes):
    """
    Place one unit's side table behind a block of identity codes and the section's padding.

    Args:
        unit_bytes (bytes): The unit's coded bytes.

    Returns:
        tuple: (section bytes, offset of the unit).
    """
    codes = identity_codes(SideTableKind.COUNT)
    return codes + bytes(unit_bytes) + b'\xff' * 8, len(codes)


class SideTableStreamTests(unittest.TestCase):
    def test_plain_varints_follow_leb128(self):
        self.assertEqual(plain_varint(b'\xe5\x8e\x26', 0), (624485, 3))
        self.assertEqual(plain_varint(b'\x00\x7f', 1), (127, 2))

    def test_zigzag_decodes_signed_numbers(self):
        self.assertEqual([zigzag_decode(value) for value in (0, 1, 2, 3, 4)], [0, -1, 1, -2, 2])

    def test_a_coded_varint_spans_its_continuation_bytes(self):
        data = bytes([0x80, 0x01, 0x05])
        codes = read_codes(identity_codes(SideTableKind.COUNT), SideTableKind.COUNT)
        stream = CodedStream(codes, data, 0)
        self.assertEqual(stream.varint(SideTableKind.DISTANCE, SideTableKind.DISTANCE_CONTINUATION), 128)
        self.assertEqual(stream.varint(SideTableKind.DISTANCE, SideTableKind.DISTANCE_CONTINUATION), 5)

    def test_align_drops_the_bits_before_the_next_byte(self):
        data = bytes(range(10))
        codes = read_codes(identity_codes(SideTableKind.COUNT), SideTableKind.COUNT)
        stream = CodedStream(codes, data, 0)
        self.assertEqual(stream.symbol(SideTableKind.FLAGS), 0)
        self.assertEqual(stream.align(), 1)
        self.assertEqual(stream.symbol(SideTableKind.FLAGS), 1)

    def test_a_varint_past_64_bits_is_refused(self):
        data = bytes([0x80] * 12)
        codes = read_codes(identity_codes(SideTableKind.COUNT), SideTableKind.COUNT)
        stream = CodedStream(codes, data, 0)
        with self.assertRaises(ImageError):
            stream.varint(SideTableKind.DISTANCE, SideTableKind.DISTANCE_CONTINUATION)


class SideTableUnitTests(unittest.TestCase):
    def test_handlers_and_call_sites_decode_together(self):
        unit = bytes([
            0x0A, 0x00,
            0x0C, 0x00,
            0x05, 0x01, 0x01, 0x01, 0x80, 0x01,
            0x00, 0x10, 0x10, 0x10,
        ])
        section, offset = unit_section(unit)
        side = SideTables.from_bytes(section)
        table = side.at(offset)
        self.assertEqual(table.handlers, (Handler(1, 3, 16, 'Catch'),))
        self.assertEqual(
            table.call_sites,
            (
                CallSite(1, 16, 'Plain', 0, None, None, None),
                CallSite(2, 32, 'Plain', 0, None, None, None),
                CallSite(3, 48, 'Plain', 0, None, None, None),
            ),
        )
        self.assertEqual(table.flags, 0x0A)

    def test_a_detailed_site_takes_its_kind_and_the_plain_sites_their_offsets(self):
        unit = bytes([0x08, 0x00, 0x08, 0x00, 0x01, 0x01, 0x01, 0x08, 0x10])
        section, offset = unit_section(unit)
        table = SideTables.from_bytes(section).at(offset)
        self.assertEqual(
            table.call_sites,
            (
                CallSite(1, 8, 'Plain', 0, None, None, None),
                CallSite(2, 24, 'Construct', 0, None, None, None),
            ),
        )

    def test_inline_frames_number_the_sites_behind_the_suspensions(self):
        unit = bytes([0x09, 0x00, 0x05, 0x01, 0x01, 0x01, 0x02, 0x01, 0x07, 0x00, 0x20])
        section, offset = unit_section(unit)
        table = SideTables.from_bytes(section).at(offset)
        self.assertEqual(table.inline_frames, (InlineFrame(1, 1, 0, 7, False, True),))
        self.assertEqual(table.call_sites, (CallSite(2, 32, 'Plain', 0, None, None, None),))
        self.assertEqual(table.sites_without_code, 1)

    def test_frame_changes_and_the_frame_number_decode(self):
        unit = bytes([0x00, 0x02, 0x04, 0x03, 0x05])
        section, offset = unit_section(unit)
        table = SideTables.from_bytes(section).at(offset)
        self.assertEqual(table.frame_changes, (4, 7))
        self.assertEqual(table.frame, 5)
        self.assertEqual(table.call_sites, ())
        self.assertEqual(table.handlers, ())

    def test_frame_maps_and_constructed_callees_decode(self):
        unit = bytes([0x84, 0x00, 0x0A, 0x03, 0x05, 0x03, 0x09, 0x02, 0xC8, 0x01])
        section, offset = unit_section(unit)
        table = SideTables.from_bytes(section).at(offset)
        self.assertEqual(table.frame_maps, (10, 3))
        self.assertEqual(table.constructed_callees, ((3, 9), (5, 200)))

    def test_a_flag_the_loader_rejects_is_refused(self):
        section, offset = unit_section(bytes([0x40, 0x00]))
        with self.assertRaises(ImageError):
            SideTables.from_bytes(section).at(offset)

    def test_an_offset_past_the_section_is_refused(self):
        section, _ = unit_section(bytes([0x00, 0x00]))
        with self.assertRaises(ImageError):
            SideTables.from_bytes(section).at(len(section))

    def two_blocks_unit(self, checkpoint):
        """
        Build a unit of 65 plain call sites, which spans two blocks behind one checkpoint.

        Args:
            checkpoint (tuple): (offset, position, frame) that the checkpoint stores.

        Returns:
            bytes: The unit's coded bytes.
        """
        return bytes(
            [0x08, 0x00, 0x84, 0x02, 0x00]
            + list(struct.pack('<3I', *checkpoint))
            + [0x00] + [0x01] * 64
            + [0x00, 0x01]
        )

    def test_a_unit_of_two_blocks_decodes_when_the_checkpoint_agrees(self):
        section, offset = unit_section(self.two_blocks_unit((64, 65, 0)))
        table = SideTables.from_bytes(section).at(offset)
        self.assertEqual(len(table.call_sites), 65)
        self.assertEqual(table.call_sites[-1], CallSite(65, 65, 'Plain', 0, None, None, None))

    def test_a_checkpoint_that_disagrees_is_refused(self):
        section, offset = unit_section(self.two_blocks_unit((63, 65, 0)))
        with self.assertRaises(ImageError):
            SideTables.from_bytes(section).at(offset)

    def test_flag_names_are_listed_in_bit_order(self):
        self.assertEqual(flag_names(0x0A), ('HasHandlers', 'HasCallSites'))
        self.assertEqual(flag_names(0x80 | 0x01), ('HasInlineFrames', 'HasConstructedCallees'))
        self.assertEqual(flag_names(0x40), ('RejectedByLoader',))


class SiteLayoutTests(unittest.TestCase):
    def test_the_x86_layout_places_the_indices_after_the_site_caches(self):
        sizes = InstanceSizes(0, 0, 3, 0)
        self.assertEqual(X86_64_LAYOUT.offset_of_indices_of_site_answers(sizes), 400 * KIB)

    def test_the_arm64_layout_keeps_its_gap_to_the_page_edge(self):
        sizes = InstanceSizes(0, 0, 1, 0)
        self.assertEqual(ARM64_LINUX_LAYOUT.offset_of_indices_of_site_answers(sizes), 528 * KIB)

    def test_the_layout_counts_method_table_and_global_bindings(self):
        layout = InstanceLayout(16 * KIB, 0)
        plain = layout.offset_of_indices_of_site_answers(InstanceSizes(0, 0, 1, 0))
        with_table = layout.offset_of_indices_of_site_answers(InstanceSizes(0, 0, 1, 20 * KIB))
        self.assertEqual(with_table - plain, 32 * KIB)


class SiteNamesTests(unittest.TestCase):
    def names(self, words):
        """
        Build the names of a list of `NamesOfSites` words.

        Args:
            words (tuple): The `u16` elements.

        Returns:
            SiteNames: The names, with the x86-64 layout.
        """
        sizes = InstanceSizes(0, 0, len(words), 0)
        return SiteNames.from_words(words, sizes, FakeText())

    def test_a_marker_takes_three_numbers_and_the_low_half_comes_first(self):
        names = self.names((5, 0xFFFF, 0x1234, 0x0001, 0, 7))
        self.assertEqual(names.count, 6)
        self.assertEqual(names.identifier_number(1), 70196)
        self.assertIsNone(names.identifier_number(2))
        self.assertIsNone(names.identifier_number(3))
        self.assertEqual(names.identifier_number(4), 0)
        self.assertEqual(names.name_of(0), 'name5')
        self.assertEqual(names.name_of(1), 'name70196')
        self.assertIsNone(names.name_of(4))
        self.assertEqual(names.name_of(5), 'name7')

    def test_named_sites_skip_the_numbers_behind_markers(self):
        names = self.names((5, 0xFFFF, 0x1234, 0x0001, 0, 7))
        self.assertEqual([number for number, _ in names.named_sites()], [0, 1, 5])

    def test_a_distance_maps_to_its_site_number_and_back(self):
        names = self.names((0, 0, 0, 0, 0, 0))
        base = X86_64_LAYOUT.offset_of_indices_of_site_answers(InstanceSizes(0, 0, 6, 0))
        self.assertEqual(names.base, base)
        self.assertEqual(names.distance_of_site(4), base + 8)
        self.assertEqual(names.site_number_of_distance(base + 8), 4)
        self.assertIsNone(names.site_number_of_distance(base + 9))
        self.assertIsNone(names.site_number_of_distance(base - 2))
        self.assertIsNone(names.site_number_of_distance(base + 12))

    def test_a_word_count_that_disagrees_with_the_site_caches_is_refused(self):
        with self.assertRaises(ImageError):
            SiteNames.from_words((0, 0), InstanceSizes(0, 0, 3, 0), FakeText())


class FaultSiteTests(unittest.TestCase):
    def fault_section(self):
        """
        Build a fault-site section with a null access and a loop poll.

        Returns:
            bytes: The section.
        """
        codes = identity_codes(8)
        checkpoints = struct.pack('<2I', 0, 0)
        first_words = struct.pack('<I', 0x28800)
        steps = bytes([0x80, 0x08, 0x00, 0x82, 0x01])
        header = struct.pack('<4I', 2, 1, 0, len(codes))
        return header + checkpoints + first_words + codes + steps

    def test_a_null_access_names_what_it_reads(self):
        faults = FaultSites.from_bytes(self.fault_section(), FakeText())
        site = faults.at(256)
        self.assertEqual(site.kind, 'NullCheck')
        self.assertTrue(site.has_frame)
        self.assertEqual(site.throw.kind, 'NullishRead')
        self.assertEqual(site.throw.representation, 'Cell')
        self.assertEqual(site.throw.argument, 5)
        self.assertEqual(site.throw.text, 'string5')

    def test_a_loop_poll_is_found_by_its_offset(self):
        faults = FaultSites.from_bytes(self.fault_section(), FakeText())
        site = faults.at(288)
        self.assertEqual(site.kind, 'LoopPoll')
        self.assertIsNone(site.throw)

    def test_an_offset_between_sites_has_no_site(self):
        faults = FaultSites.from_bytes(self.fault_section(), FakeText())
        self.assertIsNone(faults.at(260))
        self.assertIsNone(faults.at(0))
        self.assertIsNone(faults.at(4096))

    def test_an_offset_past_the_functions_has_no_site(self):
        faults = FaultSites.from_bytes(self.fault_section(), FakeText(), functions_end=200)
        self.assertIsNone(faults.at(256))

    def test_every_site_decodes_in_order(self):
        faults = FaultSites.from_bytes(self.fault_section(), FakeText())
        self.assertEqual([site.offset for site in faults.all()], [256, 288])

    def test_later_words_repeat_short_and_wide_words(self):
        codes = identity_codes(8)
        data = codes + bytes([64, 0x34, 0x12, 1, 62, 0x80, 0x01, 2, 0, 63, 0x05, 0x96, 0x01])
        codes_list = read_codes(codes, 8)
        stream = CodedStream(codes_list, data, len(codes))
        later = LaterWords(default_word=99)
        self.assertEqual(later.read(stream), (0x1234, 0))
        self.assertEqual(later.read(stream), (0x1234, 0))
        self.assertEqual(later.read(stream), (128, 0))
        self.assertEqual(later.read(stream), (128, 0))
        self.assertEqual(later.read(stream), (99, 0))
        self.assertEqual(later.read(stream), (5, 150))

    def test_a_throw_word_names_its_kind_and_error(self):
        first = (6 << 5) | (10 << 8) | 1 | (9 << 15)
        site = decode_throw((first, 0, 0), FakeText())
        self.assertEqual(site.kind, 'ErrorWithMessage')
        self.assertEqual(site.representation, 'JSValue')
        self.assertEqual(site.error, 'EvalError')
        self.assertEqual(site.text, 'string9')
        self.assertFalse(site.false_proof)

    def test_a_runtime_error_word_names_the_runtime_kind(self):
        first = (6 << 5) | (11 << 8) | 0 | (7 << 15)
        site = decode_throw((first, 0, 0), FakeText())
        self.assertEqual(site.runtime_error, 'UninitializedBinding')
        self.assertEqual(site.text, 'string7')
        self.assertIsNone(site.error)

    def test_a_false_proof_carries_no_message(self):
        site = decode_throw(((6 << 5) | (1 << 14), 0, 0), FakeText())
        self.assertTrue(site.false_proof)
        self.assertIsNone(site.text)

    def test_a_wide_argument_is_the_second_word(self):
        site = decode_throw(((1 << 12) | (8 << 8), 77, 0), FakeText())
        self.assertEqual(site.kind, 'NullishRead')
        self.assertEqual(site.argument, 77)
        self.assertEqual(site.text, 'string77')

    def test_an_uninitialized_binding_holds_its_name_in_the_register_number(self):
        first = (4 << 5) | (1 << 14) | 3 | (5 << 15)
        site = decode_throw((first, 0, 0), FakeText())
        self.assertEqual(site.kind, 'UninitializedBinding')
        self.assertEqual(site.argument, (3 << 17) | 5)


class RealBinaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """
        Open the image of the real binary, if it is there.
        """
        cls.image = None
        if not os.path.exists(CLAUDE_PATH):
            return
        handle = open(CLAUDE_PATH, 'rb')
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        section, _, _ = unbuned.find_bun_section_any(data)
        location = bunaot.find_image(data, section.file_offset, section.file_offset + section.size)
        cls.image = bunaot.Image(data, location.offset)
        cls.text = bunaot.ImageText(cls.image)

    @unittest.skipUnless(os.path.exists(CLAUDE_PATH), 'claude.exe is not installed')
    def test_the_first_site_names_are_property_names(self):
        names = SiteNames(self.image, self.text)
        sample = [entry.text for _, entry in itertools.islice(names.named_sites(), 30)]
        self.assertEqual(len(sample), 30)
        for name in sample:
            self.assertTrue(name)
            self.assertTrue(all(character.isprintable() for character in name))

    @unittest.skipUnless(os.path.exists(CLAUDE_PATH), 'claude.exe is not installed')
    def test_a_sample_of_side_tables_decodes(self):
        offsets = side_table_offsets(self.image)
        side = SideTables(self.image)
        decoded = 0
        call_sites = 0
        for offset in offsets[:2000]:
            table = side.at(offset)
            self.assertIsInstance(table, UnitSideTable)
            decoded += 1
            call_sites += len(table.call_sites)
        self.assertEqual(decoded, 2000)
        self.assertGreater(call_sites, 0)

    @unittest.skipUnless(os.path.exists(CLAUDE_PATH), 'claude.exe is not installed')
    def test_a_sample_of_fault_sites_decodes(self):
        faults = FaultSites(self.image, self.text)
        sites = []
        for site in faults.all():
            sites.append(site)
            if len(sites) == 5000:
                break
        self.assertEqual(len(sites), 5000)
        self.assertTrue(all(site.offset < self.image.header.code.functions_end for site in sites))


if __name__ == '__main__':
    unittest.main()
