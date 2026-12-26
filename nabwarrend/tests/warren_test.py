import asyncio
import collections
import json
import socket
import time
import unittest
from unittest import mock

from nabclockd.nabclockd import NabClockd
from nabcommon import warren
from nabd.nabd import Nabd, State
from nabwarrend import nabwarrend


class Network:
    def __init__(self):
        self.nodes = {}

    def add(self, node, address):
        self.nodes[address] = node
        node.transport = Transport(self, address)

    def send(self, data, source, destination):
        if destination[0] == "255.255.255.255":
            targets = self.nodes.values()
        else:
            target = self.nodes.get(destination)
            targets = [target] if target else []
        loop = asyncio.get_running_loop()
        for target in targets:
            loop.call_soon(target.receive_datagram, data, source)


class Transport:
    def __init__(self, network, address):
        self.network = network
        self.address = address

    def sendto(self, data, destination):
        self.network.send(data, self.address, destination)


class WarrenTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        grace = mock.patch.object(nabwarrend, "COORDINATOR_GRACE", 0.05)
        grace.start()
        self.addCleanup(grace.stop)
        self.network = Network()
        self.nodes = []
        for i in range(2):
            node = nabwarrend.NabWarrend()
            node.loop = asyncio.get_running_loop()
            node.name = f"Rabbit {i}"
            node.identity = format(i + 1, "032x")
            node.group = "a" * 32
            self.network.add(node, (f"192.0.2.{i + 1}", 10544))
            self.nodes.append(node)
        for node in self.nodes:
            node.announce()
        await asyncio.sleep(0.06)

    async def asyncTearDown(self):
        for node in self.nodes:
            for task in node.tasks:
                task.cancel()
            if node.tasks:
                await asyncio.gather(*node.tasks, return_exceptions=True)

    async def test_discovery_and_expiry(self):
        first, second = self.nodes
        self.assertEqual(first.peers[second.identity]["name"], "Rabbit 1")
        self.assertEqual(first.coordinator(), first.identity)
        first.peers[second.identity]["seen"] -= nabwarrend.PEER_TIMEOUT + 1
        first.expire()
        self.assertNotIn(second.identity, first.peers)

    async def test_member_save_does_not_block_or_overlap(self):
        first, _ = self.nodes
        started = asyncio.Event()
        finish = asyncio.Event()

        async def slow_save():
            started.set()
            await finish.wait()

        with mock.patch.object(
            first, "save_members", side_effect=slow_save
        ) as save:
            first.schedule_member_save()
            await started.wait()
            first.schedule_member_save()
            self.assertEqual(save.call_count, 1)
            self.assertFalse(first.member_save_task.done())
            finish.set()
            await first.member_save_task
            first.schedule_member_save()
            await first.member_save_task
            self.assertEqual(save.call_count, 2)

    async def test_member_save_failure_is_logged(self):
        first, _ = self.nodes
        with mock.patch.object(
            first,
            "save_members",
            new_callable=mock.AsyncMock,
            side_effect=nabwarrend.DatabaseError("database unavailable"),
        ), self.assertLogs(level="ERROR") as logs:
            first.schedule_member_save()
            await first.member_save_task
        self.assertIn("Could not save Warren members", logs.output[0])

    async def test_one_hourly_chime_and_duplicate_requests(self):
        first, second = self.nodes
        slot = int(time.time() // 60)
        with mock.patch.object(nabwarrend, "COLLECTION_TIME", 0.05):
            decisions = await asyncio.gather(
                first.chime_decision(slot), second.chime_decision(slot)
            )
            again = await second.chime_decision(slot)
        self.assertEqual(sum(decisions), 1)
        self.assertEqual(again, decisions[1])

    async def test_audio_lease_is_exclusive_until_release(self):
        first, second = self.nodes
        first_ticket, second_ticket = "b" * 32, "c" * 32
        await first.acquire(first_ticket)
        waiting = asyncio.create_task(second.acquire(second_ticket))
        await asyncio.sleep(0.1)
        self.assertFalse(waiting.done())
        first.contact_coordinator("lock_release", first_ticket)
        await asyncio.wait_for(waiting, 2)
        self.assertEqual(first.lease[:2], (second.identity, second_ticket))
        second.contact_coordinator("lock_release", second_ticket)

    async def test_stopping_interrupts_a_waiting_acquire(self):
        first, second = self.nodes
        await first.acquire("b" * 32)
        waiting = asyncio.create_task(second.acquire("c" * 32))
        await asyncio.sleep(0.1)
        second.running = False
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(waiting, 2)
        first.contact_coordinator("lock_release", "b" * 32)

    async def test_other_group_cannot_request_or_control_lease(self):
        first, second = self.nodes
        second.group = "f" * 32
        second.announce()
        await asyncio.sleep(0.01)
        packet = {
            "version": 1,
            "type": "lock_request",
            "id": second.identity,
            "group": first.group,
            "ticket": "c" * 32,
        }
        first.receive_datagram(
            json.dumps(packet).encode(), ("192.0.2.2", 10544)
        )
        self.assertIsNone(first.lease)
        self.assertEqual(first.coordinator(), first.identity)

    async def test_local_client_holds_lease_until_connection_closes(self):
        first, _ = self.nodes
        server = await asyncio.start_server(first.local_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with mock.patch.object(warren, "LOCAL_PORT", port):
                writer = await warren.acquire(2)
                pending = asyncio.create_task(warren.acquire(3))
                await asyncio.sleep(0.1)
                self.assertFalse(pending.done())
                writer.close()
                await writer.wait_closed()
                second_writer = await pending
                second_writer.close()
                await second_writer.wait_closed()
                await asyncio.sleep(0.05)
        finally:
            server.close()
            await server.wait_closed()

    async def test_new_coordinator_adopts_existing_lease(self):
        first, second = self.nodes
        first_ticket, second_ticket = "b" * 32, "c" * 32
        await first.acquire(first_ticket)
        old_identity = second.identity
        second.identity = "0" * 32
        first.peers.pop(old_identity)
        second.announce()
        await asyncio.sleep(0.01)
        first.contact_coordinator("lock_renew", first_ticket)
        await asyncio.sleep(0.01)
        self.assertEqual(second.lease[:2], (first.identity, first_ticket))
        waiting = asyncio.create_task(second.acquire(second_ticket))
        await asyncio.sleep(0.1)
        self.assertFalse(waiting.done())
        first.contact_coordinator("lock_release", first_ticket)
        await asyncio.wait_for(waiting, 2)
        second.contact_coordinator("lock_release", second_ticket)

    async def test_clearing_name_closes_discovery(self):
        first, _ = self.nodes
        first.transport.close = mock.Mock()
        with mock.patch.object(
            nabwarrend, "load_config", new_callable=mock.AsyncMock
        ) as load:
            load.return_value = ("", first.identity, first.group)
            await first.reload_config()
        self.assertIsNone(first.transport)
        self.assertFalse(first.peers)

    async def test_discovery_receives_real_udp_packets(self):
        first, _ = self.nodes
        first.transport = None
        first.name = "Rabbit"
        first.announce = mock.Mock()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
            peer.bind(("127.0.0.1", 0))
            peer.setblocking(False)
            with mock.patch.object(
                nabwarrend, "DISCOVERY_PORT", port
            ), mock.patch.object(
                nabwarrend, "load_config", new_callable=mock.AsyncMock
            ) as load:
                load.return_value = ("Rabbit", first.identity, first.group)
                await first.reload_config()
                try:
                    packet = {
                        "version": 1,
                        "type": "hello",
                        "id": "f" * 32,
                        "name": "UDP friend",
                        "group": first.group,
                    }
                    await first.loop.sock_sendto(
                        peer, json.dumps(packet).encode(), ("127.0.0.1", port)
                    )
                    data, _ = await asyncio.wait_for(
                        first.loop.sock_recvfrom(peer, 4096), 2
                    )
                    self.assertEqual(json.loads(data)["name"], "Rabbit")
                    self.assertEqual(
                        first.peers["f" * 32]["name"], "UDP friend"
                    )
                finally:
                    first.transport.close()
                    first.transport = None


class PlaybackTest(unittest.IsolatedAsyncioTestCase):
    async def test_clock_marks_scheduled_and_interactive_chimes(self):
        clock = NabClockd.__new__(NabClockd)
        clock.writer = mock.Mock()
        clock.writer.drain = mock.AsyncMock()
        await clock.chime(4, 123)
        scheduled = json.loads(clock.writer.write.call_args.args[0])
        self.assertEqual(scheduled["warren_event"], 123)
        await clock.chime(4)
        interactive = json.loads(clock.writer.write.call_args.args[0])
        self.assertTrue(interactive["warren_bypass"])

    async def test_audio_is_arbitrated_but_interactive_and_visual_are_not(
        self,
    ):
        nabd = Nabd.__new__(Nabd)
        lease = mock.Mock()
        with mock.patch(
            "nabd.nabd.warren.acquire", new_callable=mock.AsyncMock
        ) as acquire:
            acquire.return_value = lease
            packet = {"type": "message", "body": [{"audio": ["sound.mp3"]}]}
            self.assertEqual(
                await nabd.coordinate_playback(packet), (True, lease)
            )
            packet["warren_bypass"] = True
            self.assertEqual(
                await nabd.coordinate_playback(packet), (True, None)
            )
            self.assertEqual(
                await nabd.coordinate_playback(
                    {"type": "command", "sequence": [{"choreography": "x"}]}
                ),
                (True, None),
            )
            acquire.assert_awaited_once()

    async def test_chime_suppression_and_broker_failure(self):
        nabd = Nabd.__new__(Nabd)
        packet = {
            "type": "message",
            "body": [{"audio": ["sound.mp3"]}],
            "warren_event": 123,
        }
        with mock.patch(
            "nabd.nabd.warren.request", new_callable=mock.AsyncMock
        ) as request, mock.patch(
            "nabd.nabd.warren.acquire", new_callable=mock.AsyncMock
        ) as acquire:
            request.return_value = {"play": False}
            self.assertEqual(
                await nabd.coordinate_playback(packet), (False, None)
            )
            acquire.assert_not_awaited()
            request.side_effect = OSError("offline")
            with self.assertLogs(level="WARNING"):
                self.assertEqual(
                    await nabd.coordinate_playback(packet), (True, None)
                )

    async def test_waiting_for_warren_releases_idle_lock(self):
        nabd = Nabd.__new__(Nabd)
        nabd.idle_cv = asyncio.Condition()
        nabd.idle_queue = collections.deque()
        nabd.state = State.IDLE
        nabd.running = True
        nabd.coordination_task = None
        nabd.perform = mock.AsyncMock()
        ready = asyncio.Event()
        release = asyncio.Event()
        lease = mock.Mock()
        lease.wait_closed = mock.AsyncMock()

        async def coordinate(packet):
            ready.set()
            await release.wait()
            return True, lease

        nabd.coordinate_playback = coordinate
        item = (
            {"type": "message", "body": [{"audio": ["sound.mp3"]}]},
            mock.Mock(),
        )

        async def run():
            async with nabd.idle_cv:
                await nabd.process_idle_item(item)

        worker = asyncio.create_task(run())
        await ready.wait()
        async with nabd.idle_cv:
            nabd.state = State.RECORDING
        release.set()
        await worker
        self.assertEqual(nabd.idle_queue.popleft(), item)
        lease.close.assert_called_once()
        nabd.perform.assert_not_awaited()

    async def test_queued_audio_returns_to_idle_before_coordination(self):
        for play in (True, False):
            with self.subTest(play=play):
                nabd = Nabd.__new__(Nabd)
                nabd.idle_cv = asyncio.Condition()
                nabd.idle_queue = collections.deque()
                nabd.state = State.IDLE
                nabd.running = True
                nabd.coordination_task = None
                nabd.write_response_packet = mock.Mock()
                nabd.perform = mock.AsyncMock()

                async def set_state(state):
                    nabd.state = state

                async def coordinate(packet):
                    return packet is first or play, None

                nabd.set_state = set_state
                nabd.coordinate_playback = coordinate
                first = {
                    "type": "message",
                    "body": [{"audio": ["first.mp3"]}],
                }
                second = {
                    "type": "message",
                    "body": [{"audio": ["second.mp3"]}],
                }
                writer = mock.Mock()
                nabd.idle_queue.append((second, writer))

                async with nabd.idle_cv:
                    await nabd.process_idle_item((first, writer))

                self.assertEqual(nabd.state, State.IDLE)
                self.assertFalse(nabd.idle_queue)
                self.assertEqual(nabd.perform.await_count, 1 + int(play))
                if not play:
                    self.assertEqual(
                        nabd.write_response_packet.call_args.args[1]["status"],
                        "canceled",
                    )

    async def test_expired_item_does_not_play_after_waiting(self):
        nabd = Nabd.__new__(Nabd)
        nabd.idle_cv = asyncio.Condition()
        nabd.idle_queue = collections.deque()
        nabd.state = State.IDLE
        nabd.running = True
        nabd.coordination_task = None
        nabd.is_past = mock.Mock(side_effect=[False, True])
        nabd.write_response_packet = mock.Mock()
        nabd.perform = mock.AsyncMock()
        nabd.set_state = mock.AsyncMock()
        lease = mock.Mock()
        lease.wait_closed = mock.AsyncMock()
        nabd.coordinate_playback = mock.AsyncMock(return_value=(True, lease))
        packet = {
            "type": "message",
            "body": [{"audio": ["sound.mp3"]}],
            "expiration": "2026-01-01T00:00:00",
        }
        async with nabd.idle_cv:
            await nabd.process_idle_item((packet, mock.Mock()))
        lease.close.assert_called_once()
        self.assertEqual(
            nabd.write_response_packet.call_args.args[1]["status"], "expired"
        )
        nabd.perform.assert_not_awaited()

    async def test_interactive_mode_preempts_waiting_background_audio(self):
        nabd = Nabd.__new__(Nabd)
        nabd.idle_cv = asyncio.Condition()
        nabd.idle_queue = collections.deque()
        nabd.state = State.IDLE
        nabd.running = True
        nabd.coordination_task = None
        nabd.interactive_service_writer = None
        writer = mock.Mock()
        nabd.service_writers = {writer: []}
        nabd.write_response_packet = mock.Mock()
        ready = asyncio.Event()

        async def coordinate(packet):
            ready.set()
            await asyncio.Event().wait()

        async def set_state(state):
            nabd.state = state

        nabd.coordinate_playback = coordinate
        nabd.set_state = set_state
        item = (
            {"type": "message", "body": [{"audio": ["sound.mp3"]}]},
            mock.Mock(),
        )

        async def run():
            async with nabd.idle_cv:
                await nabd.process_idle_item(item)

        worker = asyncio.create_task(run())
        await ready.wait()
        await nabd.process_mode_packet(
            {"type": "mode", "mode": "interactive"}, writer
        )
        await asyncio.wait_for(worker, 1)
        self.assertEqual(nabd.state, State.INTERACTIVE)
        self.assertEqual(nabd.idle_queue.popleft(), item)

    async def test_waiting_playback_can_be_canceled(self):
        nabd = Nabd.__new__(Nabd)
        nabd.idle_cv = asyncio.Condition()
        nabd.idle_queue = collections.deque()
        nabd.state = State.IDLE
        nabd.running = True
        nabd.coordination_task = None
        nabd.write_response_packet = mock.Mock()
        ready = asyncio.Event()

        async def coordinate(packet):
            ready.set()
            await asyncio.Event().wait()

        nabd.coordinate_playback = coordinate
        writer = mock.Mock()
        packet = {
            "type": "message",
            "request_id": "waiting",
            "body": [{"audio": ["sound.mp3"]}],
        }

        async def run():
            async with nabd.idle_cv:
                await nabd.process_idle_item((packet, writer))

        worker = asyncio.create_task(run())
        await ready.wait()
        await nabd.process_cancel_packet(
            {"type": "cancel", "request_id": "waiting"}, writer
        )
        await asyncio.wait_for(worker, 1)
        self.assertEqual(
            nabd.write_response_packet.call_args.args[1]["status"], "canceled"
        )
        self.assertFalse(nabd.idle_queue)


class IdentityTest(unittest.TestCase):
    def test_cloned_configuration_has_distinct_device_identities(self):
        stored_id = "1" * 32
        with mock.patch("builtins.open", mock.mock_open(read_data="serial-a")):
            first = nabwarrend.device_identity(stored_id)
        with mock.patch("builtins.open", mock.mock_open(read_data="serial-b")):
            second = nabwarrend.device_identity(stored_id)
        self.assertNotEqual(first, second)
