import struct
import unittest

from nabd.microphone import MicrophoneTest


class FakeSound:
    def __init__(self, frames):
        self.frames = frames
        self.played = None
        self.stopped = False

    async def start_test_recording(self, callback):
        if self.frames is not None:
            callback(self.frames, False)

    async def stop_recording(self):
        self.stopped = True

    async def play_recording(self, frames):
        self.played = frames


class TestMicrophone(unittest.IsolatedAsyncioTestCase):
    async def test_records_meter_and_plays_without_saving(self):
        frames = struct.pack("<hhh", 10000, -32768, 0)
        sound = FakeSound(frames)
        test = MicrophoneTest(sound)
        test.DURATION = 0.01
        test.start()
        await test.task
        self.assertEqual(test.state, "complete")
        self.assertEqual(test.peak, 100)
        self.assertEqual(test.level, 0)
        self.assertEqual(sound.played, frames)
        self.assertTrue(sound.stopped)

    async def test_no_samples_stops_and_reports_error(self):
        sound = FakeSound(None)
        test = MicrophoneTest(sound)
        test.START_TIMEOUT = 0.01
        with self.assertLogs(level="ERROR"):
            test.start()
            await test.task
        self.assertEqual(test.state, "error")
        self.assertTrue(sound.stopped)
        self.assertIsNone(sound.played)

    async def test_recording_is_bounded(self):
        frames = struct.pack("<h", 123) * 100
        sound = FakeSound(frames)
        test = MicrophoneTest(sound)
        test.MAX_BYTES = 20
        test.DURATION = 0.01
        test.start()
        await test.task
        self.assertEqual(len(sound.played), 20)
