import asyncio
import unittest.mock
from unittest import TestCase

import nfcdev  # type: ignore

from nabd.rfid import TagFlags, TagTechnology
from nabd.rfid_nfc_dev import (
    RfidNFCDev,
    RfidNFCDevDetectTagRemoval,
    RfidNFCDevDiscoverTags,
    RfidNFCReadST25TB,
)


class FakeFSM:
    """Records what RfidNFCDev asks of pynfcdev's state machine."""

    def __init__(self, loop):
        self.loop = loop
        self.state = None
        self.messages = []

    def get_device_state(self):
        return nfcdev.NFCDeviceState.SELECTED

    def set_state(self, state):
        self.state = state

    def write_message(self, message):
        self.messages.append(message)


class TestRfidNFCDevWrite(TestCase):
    """
    After a tag is written, the reader must wait for its removal: discovering
    tags again reported the written tag as a new one, and services ran its
    new action right after the write (upstream #389).
    """

    UID = b"\xD0\x02\x1A\x05\x3B\x47\x2C\x74"

    def setUp(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        with unittest.mock.patch("os.path.exists", return_value=False):
            self.dev = RfidNFCDev()
        self.fsm = FakeFSM(self.loop)
        self.dev._RfidNFCDev__fsm = self.fsm
        self.tag_info = unittest.mock.Mock()
        self.tag_info.tag_id.return_value = bytes(reversed(self.UID))

    def tearDown(self):
        self.loop.close()
        asyncio.set_event_loop(None)

    def _write(self):
        return asyncio.ensure_future(
            self.dev.write(TagTechnology.ST25TB, self.UID, 26, 7, None)
        )

    async def _write_tag(self, succeed):
        write = self._write()
        await asyncio.sleep(0)
        # The reader selected the tag, then wrote its blocks.
        writing = self.fsm.state.process_selected_tag(
            nfcdev.NFCTagType.ST25TB, self.tag_info
        )
        if succeed:
            self.fsm.set_state(writing.success())
        else:
            self.fsm.set_state(writing.failure())
        return await write

    def test_written_tag_waits_for_removal(self):
        self.assertTrue(self.loop.run_until_complete(self._write_tag(True)))
        self.assertIsInstance(self.fsm.state, RfidNFCDevDetectTagRemoval)

    def test_failed_write_waits_for_removal(self):
        self.assertFalse(self.loop.run_until_complete(self._write_tag(False)))
        self.assertIsInstance(self.fsm.state, RfidNFCDevDetectTagRemoval)

    def test_timeout_discovers_tags_again(self):
        async def write_without_tag():
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self._write(), timeout=0.01)

        self.loop.run_until_complete(write_without_tag())
        self.assertIsInstance(self.fsm.state, RfidNFCDevDiscoverTags)


class TestRfidNFCDevKarotzTag(TestCase):
    """
    A Karotz tag keeps its block 7 (type and color): pynab writes its header
    in block 8.
    """

    UID = b"\xD0\x02\x1A\x35\x03\x94\x1D\xBF"
    # Blocks 7-15 and 255: Karotz flatnanoz, dark red, nothing else.
    BLOCKS = b"\x0B\x10\x00\x00" + b"\xFF" * 32 + b"\xFF\x7F\xFF\xFF"

    def setUp(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.events = []
        with unittest.mock.patch("os.path.exists", return_value=False):
            self.dev = RfidNFCDev()
        self.fsm = FakeFSM(self.loop)
        self.dev._RfidNFCDev__fsm = self.fsm
        self.dev._RfidNFCDev__callback = (self.loop, self._on_event)
        self.tag_info = unittest.mock.Mock()
        self.tag_info.uid = bytes(reversed(self.UID))
        self.tag_info.tag_id.return_value = bytes(reversed(self.UID))

    def tearDown(self):
        self.loop.close()
        asyncio.set_event_loop(None)

    def _on_event(self, tech, uid, picture, app, app_data, flags, tag_info):
        self.events.append((bytes(uid), picture, flags, tag_info))

    def _read(self):
        reading = RfidNFCReadST25TB(
            self.dev, self.fsm, nfcdev.NFCTagType.ST25TB, self.tag_info
        )
        reading.success(self.BLOCKS)
        self.loop.run_until_complete(asyncio.sleep(0))

    def test_detected_with_karotz_info(self):
        self._read()
        self.assertEqual(
            self.events,
            [
                (
                    self.UID,
                    None,
                    TagFlags.CLEAR,
                    {
                        "model": "SRI512",
                        "karotz": {
                            "app": 0,
                            "type": "flat",
                            "pict": 0,
                            "color": "dark_red",
                        },
                    },
                )
            ],
        )

    def test_write_keeps_block7(self):
        self._read()

        async def write():
            task = asyncio.ensure_future(
                self.dev.write(TagTechnology.ST25TB, self.UID, 26, 9, b"\x02")
            )
            await asyncio.sleep(0)
            writing = self.fsm.state.process_selected_tag(
                nfcdev.NFCTagType.ST25TB, self.tag_info
            )
            self.assertEqual(
                list(writing._NFCDevStateST25TBWriteBlocks__blocks), [8, 9]
            )
            self.assertEqual(
                writing._NFCDevStateST25TBWriteBlocks__data,
                b"\x09\x1A\x62\x4E\x02\xFF\xFF\xFF",
            )
            self.fsm.set_state(writing.success())
            return await task

        self.assertTrue(self.loop.run_until_complete(write()))

    def test_clear_keeps_block7(self):
        self._read()

        async def clear():
            task = asyncio.ensure_future(
                self.dev.clear(TagTechnology.ST25TB, self.UID)
            )
            await asyncio.sleep(0)
            writing = self.fsm.state.process_selected_tag(
                nfcdev.NFCTagType.ST25TB, self.tag_info
            )
            self.assertEqual(
                list(writing._NFCDevStateST25TBWriteBlocks__blocks),
                list(range(8, 16)),
            )
            self.assertEqual(
                writing._NFCDevStateST25TBWriteBlocks__data, b"\xFF" * 32
            )
            self.fsm.set_state(writing.success())
            return await task

        self.assertTrue(self.loop.run_until_complete(clear()))

    def test_clear_unread_tag_is_refused(self):
        with self.assertLogs(level="ERROR"):
            self.assertFalse(
                self.loop.run_until_complete(
                    self.dev.clear(TagTechnology.ST25TB, self.UID)
                )
            )
