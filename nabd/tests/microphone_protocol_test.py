import asyncio
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, mock

from nabd.microphone import MicrophoneTest
from nabd.nabd import Nabd, State


class TestMicrophoneProtocol(IsolatedAsyncioTestCase):
    def setUp(self):
        self.sound = mock.Mock()
        self.sound.get_capture_volume.return_value = 40
        self.sound.set_capture_volume.return_value = 70
        self.sound.start_test_recording = mock.AsyncMock()
        self.sound.stop_recording = mock.AsyncMock()
        self.sound.play_recording = mock.AsyncMock()
        self.daemon = Nabd.__new__(Nabd)
        self.daemon.nabio = SimpleNamespace(
            sound=self.sound, has_sound_input=lambda: True
        )
        self.daemon.idle_cv = asyncio.Condition()
        self.daemon.microphone_gain_lock = asyncio.Lock()
        self.daemon.microphone_test = MicrophoneTest(self.sound)
        self.daemon.microphone_test.START_TIMEOUT = 0.01
        self.daemon.state = State.IDLE
        self.daemon.service_writers = {}
        self.daemon._do_transition_to_idle = mock.AsyncMock()
        self.writer = mock.Mock()

    def response(self):
        return json.loads(self.writer.write.call_args.args[0])

    async def test_start_rejects_busy_and_restores_state_after_error(self):
        packet = {"type": "microphone", "action": "start"}
        self.daemon.state = State.RECORDING
        await self.daemon.process_microphone_packet(packet, self.writer)
        self.assertEqual(self.response()["class"], "Busy")
        self.daemon.state = State.IDLE
        with self.assertLogs(level="ERROR"):
            await self.daemon.process_microphone_packet(packet, self.writer)
            self.assertEqual(self.daemon.state, State.PLAYING)
            await self.daemon.microphone_test.task
            await asyncio.sleep(0)
        self.assertEqual(self.daemon.microphone_test.state, "error")
        self.assertEqual(self.daemon.state, State.IDLE)
        self.sound.stop_recording.assert_awaited_once()

    async def test_gain_is_validated_and_persisted(self):
        packet = {"type": "microphone", "action": "gain", "gain": 101}
        await self.daemon.process_microphone_packet(packet, self.writer)
        self.assertEqual(self.response()["status"], "error")
        self.sound.set_capture_volume.assert_not_called()
        config = SimpleNamespace(
            microphone_gain=None, save_async=mock.AsyncMock()
        )
        packet["gain"] = 70
        with mock.patch(
            "nabd.i18n.Config.load_async",
            new=mock.AsyncMock(return_value=config),
        ):
            await self.daemon.process_microphone_packet(packet, self.writer)
        self.assertEqual(self.response()["status"], "ok")
        self.assertEqual(config.microphone_gain, 70)
        config.save_async.assert_awaited_once_with(
            update_fields=["microphone_gain"]
        )

    async def test_failed_save_restores_previous_gain(self):
        config = SimpleNamespace(
            microphone_gain=None,
            save_async=mock.AsyncMock(side_effect=RuntimeError("database")),
        )
        with mock.patch(
            "nabd.i18n.Config.load_async",
            new=mock.AsyncMock(return_value=config),
        ), self.assertLogs(level="ERROR"):
            await self.daemon.process_microphone_packet(
                {"type": "microphone", "action": "gain", "gain": 70},
                self.writer,
            )
        self.assertEqual(self.response()["status"], "error")
        self.assertEqual(
            self.sound.set_capture_volume.call_args_list,
            [mock.call(70), mock.call(40)],
        )
