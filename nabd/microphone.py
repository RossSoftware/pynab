import asyncio
import logging
import math
import struct


class MicrophoneTest:
    DURATION = 5
    START_TIMEOUT = 5
    MAX_BYTES = 16000 * 2 * (DURATION + 1)

    def __init__(self, sound):
        self.sound = sound
        self.state = "idle"
        self.level = 0
        self.peak = 0
        self.error = ""
        self.task = None

    def start(self):
        self.state = "starting"
        self.level = 0
        self.peak = 0
        self.error = ""
        self.task = asyncio.create_task(self._run())

    def status(self):
        return {
            "state": self.state,
            "level": self.level,
            "peak": self.peak,
            "error": self.error,
        }

    async def _run(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        recording = bytearray()

        def capture(data, finalize):
            if not data:
                return
            samples = [sample[0] for sample in struct.iter_unpack("<h", data)]
            rms = math.sqrt(
                sum(sample * sample for sample in samples) / len(samples)
            )
            peak = max(abs(sample) for sample in samples)
            recording.extend(data[: max(0, self.MAX_BYTES - len(recording))])
            loop.call_soon_threadsafe(update, rms, peak)

        def update(rms, peak):
            if rms:
                db = 20 * math.log10(rms / 32768)
                self.level = max(0, min(100, round((db + 60) * 100 / 60)))
            else:
                self.level = 0
            self.peak = max(self.peak, min(100, round(peak * 100 / 32768)))
            started.set()

        try:
            await self.sound.start_test_recording(capture)
            try:
                await asyncio.wait_for(started.wait(), self.START_TIMEOUT)
                self.state = "recording"
                await asyncio.sleep(self.DURATION)
            finally:
                await self.sound.stop_recording()
            if not recording:
                raise RuntimeError("No audio was captured.")
            self.level = 0
            self.state = "playing"
            await self.sound.play_recording(bytes(recording))
            self.state = "complete"
        except Exception:
            logging.exception("Microphone test failed")
            self.level = 0
            self.state = "error"
            self.error = "Microphone test failed; check the nabd log."
