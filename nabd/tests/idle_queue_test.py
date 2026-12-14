import asyncio
import collections
import unittest

from nabd.nabd import Nabd, State


class BoundedQueue(collections.deque):
    """Idle queue that fails instead of growing forever."""

    def append(self, item):
        if len(self) > 10:
            raise RuntimeError("idle queue keeps growing")
        super().append(item)


class FakeNabd:
    """What Nabd.process_idle_item needs, without hardware or database."""

    process_idle_item = Nabd.process_idle_item

    def __init__(self, queue):
        self.idle_queue = BoundedQueue(queue)
        self.events = []
        self.service_writers = {}

    def is_past(self, expiration):
        return False

    def write_response_packet(self, packet, response, writer):
        self.events.append(("response", packet["request_id"]))

    async def set_state(self, state):
        self.events.append(("state", state))

    async def perform(self, packet, writer):
        self.events.append(("perform", packet["request_id"]))


class TestProcessIdleItem(unittest.TestCase):
    def test_sleep_waits_for_queued_command(self):
        # nabclockd sends sleep while a command is still queued: the
        # command plays first, then the rabbit falls asleep (nabd used to
        # loop forever on the sleep item, appending it to the queue).
        sleep = ({"type": "sleep", "request_id": "sleep"}, None)
        command = (
            {"type": "command", "request_id": "command", "sequence": []},
            None,
        )
        fake = FakeNabd([command])
        asyncio.run(fake.process_idle_item(sleep))
        self.assertEqual(
            fake.events,
            [
                ("state", State.PLAYING),
                ("perform", "command"),
                ("response", "sleep"),
                ("state", State.ASLEEP),
            ],
        )
        self.assertEqual(len(fake.idle_queue), 0)

    def test_requests_of_gone_services_are_dropped(self):
        # The web page queued interactive mode, then gave up and closed its
        # connection: nabd must not enter interactive mode for nobody.
        interactive = (
            {"type": "mode", "mode": "interactive", "request_id": "mode"},
            "gone writer",
        )
        write = (
            {"type": "rfid_write", "request_id": "write"},
            "gone writer",
        )
        command = (
            {"type": "command", "request_id": "command", "sequence": []},
            None,
        )
        fake = FakeNabd([write, command])
        asyncio.run(fake.process_idle_item(interactive))
        self.assertEqual(
            fake.events,
            [
                ("state", State.PLAYING),
                ("perform", "command"),
                ("state", State.IDLE),
            ],
        )
