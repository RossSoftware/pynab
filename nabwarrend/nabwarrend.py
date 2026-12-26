import asyncio
import collections
import json
import logging
import os
import random
import re
import socket
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Dict

from asgiref.sync import sync_to_async
from django.db import DatabaseError

from nabcommon import nabservice, settings

DISCOVERY_PORT = int(os.getenv("NABWARREND_DISCOVERY_PORT", "10544"))
LOCAL_PORT = int(os.getenv("NABWARREND_LOCAL_PORT", "10545"))
HEARTBEAT = 5
PEER_TIMEOUT = 20
MEMBER_SAVE_INTERVAL = 30
COLLECTION_TIME = 5
DECISION_TIMEOUT = 9
LEASE_TIME = 15
COORDINATOR_GRACE = LEASE_TIME
MAX_PACKET = 4096
ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


@dataclass
class PendingLock:
    future: asyncio.Future
    ack: float


def device_identity(identity):
    for path in ("/proc/device-tree/serial-number", "/etc/machine-id"):
        try:
            with open(path, encoding="ascii") as identity_file:
                device_id = identity_file.read().strip("\0 \r\n")
        except FileNotFoundError:
            continue
        if device_id:
            return uuid.uuid5(uuid.UUID(identity), device_id).hex
    raise RuntimeError("Cannot determine a device identity for Warren")


@sync_to_async
def load_config():
    from nabweb.models import RabbitConfig

    config = RabbitConfig.load()
    if config.name and not config.warren_id:
        RabbitConfig.objects.filter(pk=1, warren_id="").update(
            warren_id=uuid.uuid4().hex
        )
        config.refresh_from_db()
    identity = device_identity(config.warren_id) if config.name else ""
    return config.name, identity, config.warren_group


@sync_to_async
def remember_members(group, peers):
    from django.db import transaction
    from django.utils import timezone

    from nabweb.models import RabbitConfig, WarrenMember

    with transaction.atomic():
        RabbitConfig.load()
        current = RabbitConfig.objects.select_for_update().get(pk=1)
        if current.warren_group != group:
            return
        now = timezone.now()
        for identity, name, peer_group in peers:
            if peer_group == group:
                WarrenMember.objects.update_or_create(
                    identity=identity,
                    defaults={
                        "name": name,
                        "group": group,
                        "last_seen": now,
                    },
                )
            else:
                WarrenMember.objects.filter(
                    identity=identity, group=group
                ).delete()


class DiscoveryProtocol(asyncio.DatagramProtocol):
    def __init__(self, service):
        self.service = service

    def datagram_received(self, data, addr):
        self.service.receive_datagram(data, addr)

    def error_received(self, exc):
        logging.warning("Warren network error: %s", exc)


class NabWarrend(nabservice.NabService):
    def __init__(self):
        # The friendly name and Warren settings are owned by nabweb.
        settings.configure("nabweb")
        super().__init__()
        self.name = ""
        self.identity = ""
        self.group = ""
        self.peers = {}
        self.saved_peers = {}
        self.transport = None
        self.server = None
        self.stopped = asyncio.Event()
        self.pending = {}
        self.collections = {}
        self.decisions = {}
        self.tasks = set()
        self.member_save_task = None
        self.config_lock = asyncio.Lock()
        self.lease = None
        self.waiting = collections.OrderedDict()
        self.lock_pending: Dict[str, PendingLock] = {}
        self.last_coordinator = None
        self.coordinator_since = 0.0

    async def reload_config(self):
        async with self.config_lock:
            await self._reload_config()

    async def _reload_config(self):
        name, identity, group = await load_config()
        old_name, old_identity, old_group = (
            self.name,
            self.identity,
            self.group,
        )
        changed = (name, identity, group) != (
            self.name,
            self.identity,
            self.group,
        )
        self.name, self.identity, self.group = name, identity, group
        if not changed and (not name or self.transport):
            return
        if (
            changed
            and old_name
            and name
            and (identity, group) == (old_identity, old_group)
        ):
            self.announce()
            return
        self.peers.clear()
        self.saved_peers.clear()
        self.collections.clear()
        self.decisions.clear()
        for task in self.tasks.copy():
            task.cancel()
        self.lease = None
        self.waiting.clear()
        self.last_coordinator = None
        for future in self.pending.values():
            if not future.done():
                future.set_exception(RuntimeError("Warren settings changed"))
        for state in self.lock_pending.values():
            if not state.future.done():
                state.future.set_exception(
                    RuntimeError("Warren settings changed")
                )
        if not name and self.transport:
            self.transport.close()
            self.transport = None
        elif name and not self.transport:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setblocking(False)
                sock.bind(("", DISCOVERY_PORT))
                (
                    self.transport,
                    _,
                ) = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: DiscoveryProtocol(self), sock=sock
                )
            except BaseException:
                sock.close()
                raise
        if self.transport:
            self.announce()

    def send(self, packet, address):
        if self.transport:
            packet = {"version": 1, **packet}
            self.transport.sendto(
                json.dumps(packet, separators=(",", ":")).encode("utf-8"),
                address,
            )

    def announce(self):
        self.send(
            {
                "type": "hello",
                "id": self.identity,
                "name": self.name,
                "group": self.group,
            },
            ("255.255.255.255", DISCOVERY_PORT),
        )

    def expire(self):
        now = time.monotonic()
        self.peers = {
            key: value
            for key, value in self.peers.items()
            if now - value["seen"] < PEER_TIMEOUT
        }
        self.decisions = {
            key: value
            for key, value in self.decisions.items()
            if now - value[1] < 300
        }

    async def save_members(self):
        if not self.group:
            self.saved_peers.clear()
            return
        now = time.monotonic()
        self.saved_peers = {
            identity: saved
            for identity, saved in self.saved_peers.items()
            if identity in self.peers
        }
        changed = []
        for identity, peer in self.peers.items():
            saved = self.saved_peers.get(identity)
            details = (peer["name"], peer["group"])
            if (
                saved is None
                or saved[:2] != details
                or now - saved[2] >= MEMBER_SAVE_INTERVAL
            ):
                changed.append((identity, *details))
        if changed:
            group = self.group
            await remember_members(group, changed)
            if self.group != group:
                return
            for identity, name, group in changed:
                self.saved_peers[identity] = (name, group, now)

    async def save_members_safely(self):
        try:
            await self.save_members()
        except DatabaseError:
            logging.exception("Could not save Warren members")

    def schedule_member_save(self):
        if self.member_save_task and not self.member_save_task.done():
            return
        self.member_save_task = asyncio.create_task(self.save_members_safely())
        self.tasks.add(self.member_save_task)
        self.member_save_task.add_done_callback(self.tasks.discard)

    def coordinator(self):
        self.expire()
        members = [self.identity]
        members.extend(
            identity
            for identity, peer in self.peers.items()
            if peer["group"] == self.group
        )
        coordinator = min(members)
        if coordinator != self.last_coordinator:
            self.last_coordinator = coordinator
            self.coordinator_since = time.monotonic()
            self.lease = None
            self.waiting.clear()
        return coordinator

    def receive_datagram(self, data, address):
        if not self.name:
            return
        if len(data) > MAX_PACKET:
            logging.debug("Ignoring oversized Warren packet from %s", address)
            return
        try:
            packet = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            logging.debug("Ignoring invalid Warren JSON from %s", address)
            return
        if not isinstance(packet, dict) or packet.get("version") != 1:
            logging.debug(
                "Ignoring unsupported Warren packet from %s", address
            )
            return
        identity = packet.get("id")
        if not isinstance(identity, str) or not ID_PATTERN.fullmatch(identity):
            logging.debug("Ignoring invalid Warren identity from %s", address)
            return
        if identity == self.identity:
            return
        if packet.get("type") == "hello":
            name, group = packet.get("name"), packet.get("group")
            if (
                not isinstance(name, str)
                or not name.strip()
                or len(name) > 64
                or not isinstance(group, str)
                or (group and not ID_PATTERN.fullmatch(group))
            ):
                logging.debug("Ignoring invalid Warren hello from %s", address)
                return
            if identity not in self.peers and len(self.peers) >= 256:
                self.expire()
                if len(self.peers) >= 256:
                    return
            new_peer = identity not in self.peers
            self.peers[identity] = {
                "name": name,
                "group": group,
                "address": address,
                "seen": time.monotonic(),
            }
            if new_peer:
                self.send(
                    {
                        "type": "hello",
                        "id": self.identity,
                        "name": self.name,
                        "group": self.group,
                    },
                    address,
                )
            return
        self.expire()
        peer = self.peers.get(identity)
        if (
            not self.group
            or not peer
            or peer["group"] != self.group
            or peer["address"] != address
            or packet.get("group") != self.group
        ):
            return
        if packet.get("type") in (
            "lock_request",
            "lock_renew",
            "lock_release",
            "lock_grant",
            "lock_wait",
        ):
            ticket = packet.get("ticket")
            if isinstance(ticket, str) and ID_PATTERN.fullmatch(ticket):
                self.lock_packet(packet["type"], identity, ticket, address)
            else:
                logging.debug(
                    "Ignoring invalid Warren ticket from %s", address
                )
            return
        slot = packet.get("slot")
        if (
            not isinstance(slot, int)
            or isinstance(slot, bool)
            or abs(time.time() // 60 - slot) > 3
        ):
            logging.debug("Ignoring invalid Warren minute from %s", address)
            return
        if packet.get("type") == "request":
            self.collect(slot, identity, address)
        elif packet.get("type") == "decision":
            winner = packet.get("winner")
            if (
                identity == self.coordinator()
                and isinstance(winner, str)
                and ID_PATTERN.fullmatch(winner)
            ):
                self.deliver(slot, winner)

    def collect(self, slot, identity, address):
        if self.coordinator() != self.identity:
            return
        key = (self.group, slot)
        if key in self.decisions:
            self.reply(slot, identity, address, self.decisions[key][0])
            return
        if key not in self.collections:
            self.collections[key] = {}
            task = asyncio.create_task(self.choose(key))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        self.collections[key][identity] = address

    async def choose(self, key):
        await asyncio.sleep(COLLECTION_TIME)
        participants = self.collections.pop(key, None)
        if not participants or self.group != key[0]:
            return
        if self.coordinator() != self.identity:
            return
        winner = random.choice(sorted(participants))
        self.decisions[key] = (winner, time.monotonic())
        for identity, address in participants.items():
            self.reply(key[1], identity, address, winner)

    def reply(self, slot, identity, address, winner):
        if identity == self.identity:
            self.deliver(slot, winner)
        else:
            self.send(
                {
                    "type": "decision",
                    "id": self.identity,
                    "group": self.group,
                    "slot": slot,
                    "winner": winner,
                },
                address,
            )

    def deliver(self, slot, winner):
        future = self.pending.get(slot)
        if future and not future.done():
            future.set_result(winner == self.identity)

    def lock_send(self, kind, identity, ticket, address):
        if identity == self.identity:
            self.lock_packet(kind, self.identity, ticket, None)
        else:
            self.send(
                {
                    "type": kind,
                    "id": self.identity,
                    "group": self.group,
                    "ticket": ticket,
                },
                address,
            )

    def lock_packet(self, kind, identity, ticket, address):
        if kind in ("lock_wait", "lock_grant"):
            if identity != self.coordinator():
                return
            state = self.lock_pending.get(ticket)
            if state:
                state.ack = time.monotonic()
                if kind == "lock_grant" and not state.future.done():
                    state.future.set_result(True)
            return
        if self.coordinator() != self.identity:
            return
        now = time.monotonic()
        if self.lease and self.lease[2] <= now:
            self.lease = None
        self.waiting = collections.OrderedDict(
            (key, value)
            for key, value in self.waiting.items()
            if now - value[1] < LEASE_TIME
        )
        key = (identity, ticket)
        if kind == "lock_release":
            self.waiting.pop(key, None)
            if self.lease and self.lease[:2] == key:
                self.lease = None
            return
        if kind == "lock_renew":
            if (
                not self.lease
                and now - self.coordinator_since < COORDINATOR_GRACE
            ):
                self.lease = (identity, ticket, now + LEASE_TIME)
            if self.lease and self.lease[:2] == key:
                self.lease = (identity, ticket, now + LEASE_TIME)
            return
        if self.lease and self.lease[:2] == key:
            self.lease = (identity, ticket, now + LEASE_TIME)
            self.lock_send("lock_grant", identity, ticket, address)
            return
        if key not in self.waiting and len(self.waiting) >= 256:
            logging.warning("Warren playback queue is full")
            return
        self.waiting[key] = (address, now)
        if (
            not self.lease
            and now - self.coordinator_since >= COORDINATOR_GRACE
            and next(iter(self.waiting)) == key
        ):
            self.waiting.pop(key)
            self.lease = (identity, ticket, now + LEASE_TIME)
            self.lock_send("lock_grant", identity, ticket, address)
        else:
            self.lock_send("lock_wait", identity, ticket, address)

    def contact_coordinator(self, kind, ticket):
        leader = self.coordinator()
        if leader == self.identity:
            self.lock_packet(kind, self.identity, ticket, None)
        else:
            self.lock_send(kind, leader, ticket, self.peers[leader]["address"])

    async def acquire(self, ticket):
        future = asyncio.get_running_loop().create_future()
        state = PendingLock(future, time.monotonic())
        self.lock_pending[ticket] = state
        group = self.group
        try:
            while True:
                if not self.running or not self.name or self.group != group:
                    raise RuntimeError("Warren settings changed")
                self.contact_coordinator("lock_request", ticket)
                if time.monotonic() - state.ack > DECISION_TIMEOUT:
                    raise asyncio.TimeoutError
                try:
                    await asyncio.wait_for(asyncio.shield(future), 0.5)
                    return
                except asyncio.TimeoutError:
                    continue
        finally:
            self.lock_pending.pop(ticket, None)
            if not future.done():
                future.cancel()

    async def chime_decision(self, slot):
        if not self.name or not self.group:
            return True
        if slot in self.pending:
            raise ValueError("A decision for this minute is already pending")
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self.pending[slot] = future
        group = self.group
        deadline = loop.time() + DECISION_TIMEOUT
        try:
            while True:
                if not self.running or self.group != group or not self.name:
                    raise RuntimeError("Warren settings changed")
                leader = self.coordinator()
                if leader == self.identity:
                    self.collect(slot, self.identity, None)
                else:
                    self.send(
                        {
                            "type": "request",
                            "id": self.identity,
                            "group": group,
                            "slot": slot,
                        },
                        self.peers[leader]["address"],
                    )
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise asyncio.TimeoutError
                try:
                    return await asyncio.wait_for(
                        asyncio.shield(future), min(0.5, remaining)
                    )
                except asyncio.TimeoutError:
                    continue
        finally:
            self.pending.pop(slot, None)
            if not future.done():
                future.cancel()

    def status(self):
        self.expire()
        return {
            "name": self.name,
            "id": self.identity,
            "group": self.group,
            "coordinator": (
                self.coordinator() if self.name and self.group else ""
            ),
            "peers": [
                {"id": identity, "name": peer["name"], "group": peer["group"]}
                for identity, peer in self.peers.items()
            ],
        }

    async def local_client(self, reader, writer):
        ticket = None
        try:
            data = await asyncio.wait_for(reader.readline(), 2)
            if len(data) > MAX_PACKET:
                raise ValueError("Request too large")
            request = json.loads(data.decode("utf-8"))
            if not isinstance(request, dict):
                raise ValueError("Invalid request")
            if request.get("type") == "status":
                response = {"status": "ok", **self.status()}
            elif request.get("type") == "chime":
                slot = request.get("slot")
                if (
                    not isinstance(slot, int)
                    or isinstance(slot, bool)
                    or abs(time.time() // 60 - slot) > 3
                ):
                    raise ValueError("Invalid chime minute")
                response = {
                    "status": "ok",
                    "play": await self.chime_decision(slot),
                }
            elif request.get("type") == "acquire":
                if self.name and self.group:
                    ticket = uuid.uuid4().hex
                    acquire_task = asyncio.create_task(self.acquire(ticket))
                    disconnected = asyncio.create_task(reader.read(1))
                    done, _ = await asyncio.wait(
                        (acquire_task, disconnected),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if disconnected in done:
                        acquire_task.cancel()
                        await asyncio.gather(
                            acquire_task, return_exceptions=True
                        )
                        self.contact_coordinator("lock_release", ticket)
                        writer.close()
                        await writer.wait_closed()
                        return
                    disconnected.cancel()
                    await asyncio.gather(disconnected, return_exceptions=True)
                    await acquire_task
                response = {"status": "ok"}
            else:
                raise ValueError("Unknown request")
        except (ValueError, UnicodeDecodeError, asyncio.TimeoutError) as exc:
            logging.warning("Warren request failed: %s", exc)
            response = {"status": "error", "message": str(exc)}
        except RuntimeError as exc:
            logging.warning("Warren request interrupted: %s", exc)
            response = {"status": "error", "message": str(exc)}
        try:
            writer.write((json.dumps(response) + "\n").encode("utf-8"))
            await writer.drain()
            if ticket and response["status"] == "ok":
                group = self.group
                while self.running and self.name and self.group == group:
                    try:
                        if not await asyncio.wait_for(reader.read(1), 3):
                            break
                    except asyncio.TimeoutError:
                        self.contact_coordinator("lock_renew", ticket)
        except (ConnectionError, OSError):
            logging.warning("Warren local client disconnected")
        finally:
            if ticket and self.name and self.group:
                self.contact_coordinator("lock_release", ticket)
            writer.close()
            await writer.wait_closed()

    async def service_loop(self):
        try:
            self.server = await asyncio.start_server(
                self.local_client, "127.0.0.1", LOCAL_PORT, limit=MAX_PACKET
            )
            await self.reload_config()
            while self.running:
                if self.name and not self.transport:
                    await self.reload_config()
                if self.transport:
                    self.expire()
                    self.schedule_member_save()
                    self.announce()
                try:
                    await asyncio.wait_for(self.stopped.wait(), HEARTBEAT)
                except asyncio.TimeoutError:
                    pass
        finally:
            if self.transport:
                self.transport.close()
                self.transport = None
            if self.server:
                self.server.close()
                await self.server.wait_closed()
            for task in self.tasks:
                task.cancel()
            if self.tasks:
                await asyncio.gather(*self.tasks, return_exceptions=True)
            if self.running:
                asyncio.get_running_loop().stop()

    def start_service_loop(self, loop):
        return loop.create_task(self.service_loop())

    async def stop_service_loop(self):
        self.running = False
        self.stopped.set()


if __name__ == "__main__":
    NabWarrend.main(sys.argv[1:])
