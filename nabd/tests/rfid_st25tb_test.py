import struct
from unittest import TestCase

from nabd import rfid_st25tb
from nabd.rfid import TagFlags

UNLOCKED = 0xFFFF7FFF
BLOCK7_LOCKED = 0xFF7F7FFF


def blocks(*user_blocks, system=UNLOCKED):
    """Blocks 7-15 (the missing ones blank) and 255, as the readers read
    them: least significant byte first."""
    values = list(user_blocks) + [0xFFFFFFFF] * (9 - len(user_blocks))
    return b"".join(struct.pack("<I", v) for v in values + [system])


class TestDecodeKarotz(TestCase):
    def test_flatnanoz(self):
        self.assertEqual(
            rfid_st25tb.decode_karotz(0x0000100B),
            {"app": 0, "type": "flat", "pict": 0, "color": "dark_red"},
        )

    def test_app(self):
        self.assertEqual(
            rfid_st25tb.decode_karotz(0x00021003),
            {"app": 2, "type": "flat", "pict": 0, "color": "green"},
        )

    def test_bookz_pict(self):
        self.assertEqual(
            rfid_st25tb.decode_karotz(0x0000514A),
            {"app": 0, "type": "bookz", "pict": 10, "color": "white"},
        )
        self.assertEqual(
            rfid_st25tb.decode_karotz(0x00005130)["color"], "brown"
        )

    def test_nanoztag_and_ztamps(self):
        self.assertEqual(
            rfid_st25tb.decode_karotz(0x0000200A)["type"], "nanoztag"
        )
        self.assertEqual(
            rfid_st25tb.decode_karotz(0x0000300E)["type"], "ztamps"
        )

    def test_not_karotz(self):
        # Blank (Violet tags), pynab header, no type, unknown color.
        for value in (0xFFFFFFFF, 0x4E621801, 0x00000000, 0x0000100F):
            self.assertIsNone(rfid_st25tb.decode_karotz(value), hex(value))


class TestDecodeBlocks(TestCase):
    def test_blank_violet_tag(self):
        content = rfid_st25tb.decode_blocks(blocks())
        self.assertEqual(content.flags, TagFlags.CLEAR)
        self.assertEqual(content.header_block, 7)
        self.assertIsNone(content.karotz)
        self.assertIsNone(content.picture)

    def test_pynab_tag(self):
        content = rfid_st25tb.decode_blocks(blocks(0x4E621A07, 0xFFFF0003))
        self.assertEqual(content.flags, TagFlags.FORMATTED)
        self.assertEqual(content.header_block, 7)
        self.assertEqual((content.picture, content.app), (26, 7))
        self.assertEqual(len(content.app_data), 32)
        self.assertEqual(content.app_data[0:4], b"\x03\x00\xFF\xFF")

    def test_karotz_tag(self):
        content = rfid_st25tb.decode_blocks(blocks(0x0000100B))
        self.assertEqual(content.flags, TagFlags.CLEAR)
        self.assertEqual(content.header_block, 8)
        self.assertEqual(content.karotz["color"], "dark_red")

    def test_karotz_tag_with_pynab_data(self):
        content = rfid_st25tb.decode_blocks(
            blocks(0x0000100B, 0x4E621A07, 0xFFFF0003)
        )
        self.assertEqual(content.flags, TagFlags.FORMATTED)
        self.assertEqual(content.header_block, 8)
        self.assertEqual((content.picture, content.app), (26, 7))
        self.assertEqual(len(content.app_data), 28)
        self.assertEqual(content.app_data[0:4], b"\x03\x00\xFF\xFF")
        self.assertEqual(content.karotz["type"], "flat")

    def test_karotz_tag_with_foreign_data(self):
        content = rfid_st25tb.decode_blocks(blocks(0x00001004, 0xFFFF0003))
        self.assertEqual(content.flags, TagFlags.FOREIGN_DATA)
        self.assertEqual(content.header_block, 8)

    def test_locked_block7_is_not_read_only(self):
        # Four Karotz flatnanoz have their block 7 locked: blocks 8-15 can
        # still take pynab's data.
        content = rfid_st25tb.decode_blocks(
            blocks(0x00011004, system=BLOCK7_LOCKED)
        )
        self.assertEqual(content.flags, TagFlags.CLEAR)
        self.assertEqual(content.header_block, 8)
        self.assertEqual(content.karotz["color"], "yellow")

    def test_locked_blank_block7(self):
        content = rfid_st25tb.decode_blocks(blocks(system=BLOCK7_LOCKED))
        self.assertEqual(content.flags, TagFlags.CLEAR)
        self.assertEqual(content.header_block, 8)

    def test_locked_pynab_tag_is_read_only(self):
        content = rfid_st25tb.decode_blocks(
            blocks(0x4E621A07, system=BLOCK7_LOCKED)
        )
        self.assertEqual(content.flags, TagFlags.FORMATTED | TagFlags.READONLY)
        self.assertEqual(content.header_block, 7)

    def test_locked_block9_is_read_only(self):
        content = rfid_st25tb.decode_blocks(
            blocks(0x0000100B, system=0xFDFF7FFF)
        )
        self.assertEqual(content.flags, TagFlags.CLEAR | TagFlags.READONLY)

    def test_foreign_data(self):
        content = rfid_st25tb.decode_blocks(blocks(0x00000000))
        self.assertEqual(content.flags, TagFlags.FOREIGN_DATA)
        self.assertEqual(content.header_block, 7)
        self.assertIsNone(content.karotz)


class TestEncodeBlocks(TestCase):
    def test_no_data(self):
        self.assertEqual(
            rfid_st25tb.encode_blocks(26, 7, None, 7),
            b"\x07\x1A\x62\x4E\xFF\xFF\xFF\xFF",
        )

    def test_terminator_and_padding(self):
        self.assertEqual(
            rfid_st25tb.encode_blocks(26, 7, b"\x03\x00", 8),
            b"\x07\x1A\x62\x4E\x03\x00\xFF\xFF",
        )

    def test_full_blocks(self):
        self.assertEqual(
            len(rfid_st25tb.encode_blocks(1, 4, b"x" * 32, 7)), 36
        )
        self.assertEqual(
            len(rfid_st25tb.encode_blocks(1, 4, b"x" * 28, 8)), 32
        )

    def test_too_long(self):
        with self.assertRaises(ValueError):
            rfid_st25tb.encode_blocks(1, 4, b"x" * 29, 8)
        with self.assertRaises(ValueError):
            rfid_st25tb.encode_blocks(1, 4, b"x" * 33, 7)

    def test_written_tag_reads_back(self):
        data = b"default/9782070612758"
        written = rfid_st25tb.encode_blocks(255, 4, data, 8)
        values = struct.unpack(f"<{len(written) // 4}I", written)
        content = rfid_st25tb.decode_blocks(blocks(0x00011004, *values))
        self.assertEqual(content.flags, TagFlags.FORMATTED)
        self.assertEqual((content.picture, content.app), (255, 4))
        self.assertEqual(content.app_data.split(b"\xFF", 1)[0], data)


class TestClearBlocks(TestCase):
    def test_from_block_7(self):
        self.assertEqual(rfid_st25tb.clear_blocks(7), b"\xFF" * 36)

    def test_from_block_8_keeps_block_7(self):
        self.assertEqual(rfid_st25tb.clear_blocks(8), b"\xFF" * 32)
