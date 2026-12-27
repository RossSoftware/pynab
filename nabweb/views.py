import abc
import asyncio
import base64
import datetime
import json
import logging
import os
import platform
import re
import socket
import subprocess
import tempfile
import threading
import uuid

from django import forms
from django.apps import apps
from django.conf import settings
from django.core.cache import cache
from django.core.validators import RegexValidator
from django.db import transaction
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _
from django.utils.translation import to_language, to_locale
from django.views.generic import View
from meteofrance_api.client import Place
from pytz import common_timezones

from nabairqualityd.nabairqualityd import NabAirqualityd
from nabclockd.models import Config as ClockConfig
from nabclockd.views import SettingsView as ClockSettingsView
from nabcommon import hardware, warren
from nabcommon.nabservice import NabService
from nabd.i18n import Config
from nabwarrend.nabwarrend import NabWarrend
from nabweatherd.models import Config as WeatherConfig
from nabweatherd.nabweatherd import NabWeatherd
from nabweatherd.views import parse_location

from . import tag_pictures
from .models import RabbitConfig, Tag, WarrenMember


class NabdConnection:
    async def __aenter__(self):
        conn = asyncio.open_connection(NabService.HOST, NabService.PORT_NUMBER)
        self.reader, self.writer = await asyncio.wait_for(conn, 0.5)
        return self

    async def __aexit__(self, type, value, traceback):
        self.writer.close()

    @staticmethod
    async def transaction(fun, *args):
        try:
            async with NabdConnection() as conn:
                return await fun(conn.reader, conn.writer, *args)
        except ConnectionRefusedError:
            return {"status": "error", "message": "Nabd is not running."}
        except asyncio.TimeoutError:
            return {
                "status": "error",
                "message": "Communication with Nabd timed out.",
            }


class BaseView(View, metaclass=abc.ABCMeta):
    @abc.abstractmethod
    def template_name(self):
        pass

    async def query_gestalt(self):
        return await NabdConnection.transaction(self._do_query_gestalt)

    async def _do_query_gestalt(self, reader, writer):
        writer.write(b'{"type":"gestalt","request_id":"gestalt"}\r\n')
        await writer.drain()
        while True:
            line = await asyncio.wait_for(reader.readline(), 0.5)
            packet = json.loads(line.decode("utf8"))
            if (
                "type" in packet
                and packet["type"] == "response"
                and "request_id" in packet
                and packet["request_id"] == "gestalt"
            ):
                return {"status": "ok", "result": packet}

    def get_locales(self):
        config = Config.load()
        return [
            (to_locale(lang), name, to_locale(lang) == config.locale)
            for (lang, name) in settings.LANGUAGES
        ]

    def get_context(self):
        user_locale = Config.load().locale
        locales = self.get_locales()
        return {"current_locale": user_locale, "locales": locales}

    def get(self, request, *args, **kwargs):
        context = self.get_context()
        return render(request, self.template_name(), context=context)

    @staticmethod
    def get_services(page):
        services = []
        for config in apps.get_app_configs():
            if hasattr(config.module, "NABAZTAG_SERVICE_PRIORITY"):
                service_page = "services"
                if hasattr(config.module, "NABAZTAG_SERVICE_PAGE"):
                    service_page = config.module.NABAZTAG_SERVICE_PAGE
                if service_page == page:
                    services.append(
                        {
                            "priority": (
                                config.module.NABAZTAG_SERVICE_PRIORITY
                            ),
                            "name": config.name,
                        }
                    )
        services_sorted = sorted(services, key=lambda s: s["priority"])
        services_names = [s["name"] for s in services_sorted]
        return services_names


class NabWebView(BaseView):
    def template_name(self):
        return "nabweb/index.html"

    def get_context(self):
        context = super().get_context()
        context["services"] = BaseView.get_services("home")
        context["rabbit"] = RabbitConfig.load()
        return context

    def post(self, request, *args, **kwargs):
        if "locale" in request.POST:
            config = Config.load()
            config.locale = request.POST["locale"]
            config.save()
            asyncio.run(self.notify_config_update("nabd", "locale"))
            user_language = to_language(config.locale)
            translation.activate(user_language)
            request.LANGUAGE_CODE = translation.get_language()
        context = self.get_context()
        return render(request, self.template_name(), context=context)

    async def notify_config_update(self, service, slot):
        await NabdConnection.transaction(
            self._do_notify_config_update, service, slot
        )

    async def _do_notify_config_update(self, reader, writer, service, slot):
        try:
            packet = (
                f'{{"type":"config-update","service":"{service}",'
                f'"slot":"{slot}"}}\r\n'
            )
            writer.write(packet.encode("utf-8"))
            await writer.drain()
            writer.close()
        except Exception:
            pass


class NabWebLegacyHomeView(NabWebView):
    def template_name(self):
        return "nabweb/legacy-home.html"


def scheduled_transition(config, now, state):
    """Find the next relevant clock transition, using nabclockd's 3am day."""
    if config.sleep_wakeup_override is not None or state not in (
        "idle",
        "asleep",
    ):
        return None
    days = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )

    def times(moment):
        suffix = ""
        if config.settings_per_day:
            day = (moment - datetime.timedelta(hours=3)).weekday()
            suffix = "_" + days[day]
        return (
            (
                getattr(config, "wakeup_hour" + suffix),
                getattr(config, "wakeup_min" + suffix),
            ),
            (
                getattr(config, "sleep_hour" + suffix),
                getattr(config, "sleep_min" + suffix),
            ),
        )

    def asleep(moment):
        wake, sleep = times(moment)
        current = (moment.hour, moment.minute)
        if wake < sleep:
            return current < wake or current >= sleep
        return sleep <= current < wake

    if asleep(now) != (state == "asleep"):
        return None

    # Day boundaries can change the active schedule at 03:00.
    clock_times = {(3, 0)}
    for day in ("", *("_" + name for name in days)):
        for prefix in ("wakeup", "sleep"):
            clock_times.add(
                (
                    getattr(config, prefix + "_hour" + day),
                    getattr(config, prefix + "_min" + day),
                )
            )
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    desired = state == "idle"
    for offset in range(9):
        date = start + datetime.timedelta(days=offset)
        for hour, minute in sorted(clock_times):
            candidate = date.replace(hour=hour, minute=minute)
            if candidate <= now:
                continue
            before = asleep(candidate - datetime.timedelta(minutes=1))
            after = asleep(candidate)
            if before != after and after == desired:
                return candidate.strftime("%H:%M")
    return None


class NabWebLiveStatusView(View):
    async def read_state(self):
        async with NabdConnection() as conn:
            line = await asyncio.wait_for(conn.reader.readline(), 0.5)
            packet = json.loads(line.decode("utf-8"))
            if (
                not isinstance(packet, dict)
                or packet.get("type") != "state"
                or packet.get("state")
                not in (
                    "idle",
                    "asleep",
                    "interactive",
                    "playing",
                    "recording",
                )
            ):
                raise ValueError("Invalid nabd state packet")
            return packet["state"]

    def get(self, request):
        try:
            state = asyncio.run(self.read_state())
        except (OSError, asyncio.TimeoutError, ValueError, UnicodeError):
            logging.warning("Could not read nabd state", exc_info=True)
            state = "offline"
        rabbit = RabbitConfig.load()
        coordinator = False
        if rabbit.name and rabbit.warren_group:
            try:
                status = asyncio.run(warren.request({"type": "status"}, 0.5))
                coordinator = (
                    status.get("group") == rabbit.warren_group
                    and bool(status.get("id"))
                    and status.get("coordinator") == status.get("id")
                )
            except (OSError, asyncio.TimeoutError, ValueError):
                logging.warning("Could not query Warren daemon", exc_info=True)
        result = {
            "state": state,
            "name": rabbit.name,
            "coordinator": coordinator,
            "scheduled_time": scheduled_transition(
                ClockConfig.load(), datetime.datetime.now(), state
            ),
        }
        response = JsonResponse(result)
        response["Cache-Control"] = "no-store"
        return response


class NabWebServicesView(BaseView):
    def template_name(self):
        return "nabweb/services/index.html"

    def get_context(self):
        context = super().get_context()
        context["services"] = BaseView.get_services("services")
        from .services import service_context

        context.update(service_context(self.request))
        return context


class NabWebLegacyServicesView(NabWebServicesView):
    def template_name(self):
        return "nabweb/services/legacy.html"

    def get_context(self):
        context = BaseView.get_context(self)
        context["services"] = BaseView.get_services("services")
        return context


class NabWebRfidView(BaseView):
    APP_ICONS = {
        "nab8balld": ("question-circle", "sky"),
        "nabairqualityd": ("wind", "lime"),
        "nabbookd": ("book", "lime"),
        "nabclockd": ("moon-stars", "orange"),
        "nabiftttd": ("lightning-charge", "orange"),
        "nabradio": ("broadcast", "sky"),
        "nabsurprised": ("stars", "pink"),
        "nabtaichid": ("yin-yang", "orange"),
        "nabweatherd": ("cloud-sun", "sky"),
        "nabwebhook": ("link-45deg", "lime"),
    }

    def template_name(self):
        return "nabweb/rfid/index.html"

    @staticmethod
    def get_rfid_services():
        services = []
        for config in apps.get_app_configs():
            if hasattr(config.module, "NABAZTAG_SERVICE_PRIORITY"):
                if hasattr(config.module, "NABAZTAG_RFID_APPLICATION_NAME"):
                    if config.module.NABAZTAG_RFID_APPLICATION_NAME:
                        app_name = config.module.NABAZTAG_RFID_APPLICATION_NAME
                        services.append({"app": config.name, "name": app_name})
        services_sorted = sorted(services, key=lambda s: s["name"])
        return services_sorted

    def get_context(self):
        context = super().get_context()
        gestalt = asyncio.run(self.query_gestalt())
        if gestalt["status"] == "ok":
            rfid = {
                "status": "ok",
                "available": gestalt["result"]["hardware"]["rfid"],
            }
        else:
            rfid = gestalt
        context["rfid_support"] = rfid
        context["rfid_services"] = NabWebRfidView.get_rfid_services()
        context["tag_collections"] = tag_pictures.COLLECTIONS
        context["unknown_picture"] = tag_pictures.UNKNOWN_PICTURE
        context["karotz_pictures"] = tag_pictures.KAROTZ_PICTURES
        context["tags"] = NabWebRfidView.get_tags(context["rfid_services"])
        for service in context["rfid_services"]:
            service["icon"], service["color"] = self.APP_ICONS.get(
                service["app"], ("tag", "sky")
            )
        requested_app = self.request.GET.get("app", "")
        context["preset_app"] = next(
            (
                service["app"]
                for service in context["rfid_services"]
                if service["app"] == requested_app
            ),
            "",
        )
        context["setup"] = self.request.GET.get("setup") == "1" or bool(
            context["preset_app"]
        )
        requested_uid = self.request.GET.get("tag", "")
        selected_tag = next(
            (tag for tag in context["tags"] if tag["uid"] == requested_uid),
            None,
        )
        context["tag_open"] = selected_tag is not None
        context["selected_tag"] = selected_tag or (
            context["tags"][0] if context["tags"] else None
        )
        context["expected_uid"] = self.request.GET.get("uid", "")
        return context

    @staticmethod
    def get_tags(rfid_services):
        app_names = {
            service["app"]: service["name"] for service in rfid_services
        }
        tags = []
        for tag in Tag.objects.order_by("name", "uid"):
            # What the tag is: its Karotz type and color when it has one,
            # else the picture chosen for it.
            karotz_info = tag_pictures.picture_info(
                tag_pictures.picture_for_karotz(tag.karotz)
            )
            picture_info = tag_pictures.picture_info(tag.picture)
            if picture_info:
                picture = tag.picture
            elif karotz_info:
                picture = tag_pictures.picture_for_karotz(tag.karotz)
            else:
                picture = tag_pictures.UNKNOWN_PICTURE
            info = karotz_info or picture_info
            selected_picture_info = picture_info or karotz_info
            tags.append(
                {
                    "uid": tag.uid,
                    "tech": tag.tech,
                    "name": tag.name,
                    "picture": picture,
                    "picture_name": (
                        selected_picture_info[1]
                        if selected_picture_info
                        else ""
                    ),
                    "description": info[1] if info else "",
                    "app": app_names.get(tag.app, tag.app),
                    "written_at": tag.written_at,
                    "seen_at": tag.seen_at,
                }
            )
        return tags


def record_tag(uid, tech, data=None, **fields):
    """
    Create or update the copy of a tag listed on the NFC page. The tag
    itself was written: a failure here must not hide that.
    """
    if data is not None:
        fields["data"] = data.encode("utf8")
    try:
        Tag.objects.update_or_create(
            uid=uid, defaults={"tech": tech, **fields}
        )
        return True
    except Exception:
        logging.exception(f"Could not record tag {uid}")
        return False


def parse_karotz(value):
    """The Karotz value the page read on the tag (JSON), or None."""
    try:
        karotz = json.loads(value)
    except (TypeError, ValueError):
        return None
    keys = ("app", "type", "pict", "color")
    if not isinstance(karotz, dict) or not set(keys).issubset(karotz):
        return None
    return {key: karotz[key] for key in keys}


async def check_is_idle_state(reader):
    line = await asyncio.wait_for(reader.readline(), 1.0)
    packet = json.loads(line.decode("utf8"))
    if (
        "type" not in packet
        or packet["type"] != "state"
        or "state" not in packet
    ):
        return False, {
            "status": "error",
            "message": "Expected state packet",
        }
    if packet["state"] != "idle":
        return False, {
            "status": "error",
            "message": f"Nabaztag is busy ({packet['state']})",
        }
    return True, None


# The NFC page's Cancel button sets this; the read, write or reset waiting
# for a tag checks it. nabd does one of them at a time (it must be idle).
# nabweb runs with several threads (nabweb.service), so the cancel request
# is served while another one waits.
rfid_cancel = threading.Event()
RFID_CANCEL_POLL = 0.5
RFID_TIMEOUT = 30.0
RFID_MODE_TIMEOUT = 10.0
# nabd answers an rfid_write within its own timeout (20 s) once it starts
# it, after what it is playing. Read + write stay under nginx's 60 s.
RFID_WRITE_WAIT = 25.0


class RfidCanceled(Exception):
    pass


async def wait_for_packet(reader, timeout, matches, cancelable=True):
    """
    The next packet from nabd for which matches(packet) is true, or None
    after timeout. Raises RfidCanceled when the user cancels.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        if cancelable and rfid_cancel.is_set():
            raise RfidCanceled()
        remaining = deadline - loop.time()
        if remaining <= 0:
            return None
        try:
            # readline keeps a partial line in the buffer when it times out.
            line = await asyncio.wait_for(
                reader.readline(), min(RFID_CANCEL_POLL, remaining)
            )
        except asyncio.TimeoutError:
            continue
        if not line:
            return None
        packet = json.loads(line.decode("utf8"))
        if matches(packet):
            return packet


def is_response(request_id):
    return lambda packet: (
        packet.get("type") == "response"
        and packet.get("request_id") == request_id
    )


async def read_tag_event(reader, writer, timeout):
    """
    Turn the nose red and wait for a tag. Returns the rfid_event packet, or
    a result dict (timeout, error). Leaves nabd in interactive mode: closing
    the connection, or an idle mode packet, ends it.
    """
    # Enter interactive mode to get every rfid event (instead of apps)
    packet = (
        '{"type":"mode","mode":"interactive","events":["rfid/*"],'
        '"request_id":"mode"}\r\n'
    )
    writer.write(packet.encode("utf8"))
    await writer.drain()
    # nabd answers once it is idle: after a sound it is playing, say.
    response = await wait_for_packet(
        reader, RFID_MODE_TIMEOUT, is_response("mode")
    )
    if response is None or response.get("status", "ok") != "ok":
        return {"status": "error", "message": "Could not wait for a tag"}
    # Turn nose red to mean we're expecting a tag now
    base64chor = base64.b64encode(bytes([0, 7, 4, 255, 0, 0, 0, 0]))
    packet = (
        b'{"type":"command","sequence":['
        b'{"choreography":'
        b'"data:application/x-nabaztag-mtl-choreography;base64,'
        + base64chor
        + b'"}]}\r\n'
    )
    writer.write(packet)
    await writer.drain()
    event = await wait_for_packet(
        reader,
        timeout,
        lambda packet: packet.get("type") == "rfid_event"
        and packet.get("event") != "removed",
    )
    if event is None:
        return {"status": "timeout", "message": "No RFID tag was detected."}
    return event


async def cancel_rfid_write(reader, writer, request_id):
    cancel = {"type": "cancel", "request_id": request_id}
    writer.write((json.dumps(cancel) + "\r\n").encode("utf8"))
    await writer.drain()
    return await wait_for_packet(
        reader, 5.0, is_response(request_id), cancelable=False
    )


async def rfid_write(reader, writer, packet, timeout, leave_interactive=False):
    """
    Send an rfid_write packet and wait for its response. The Cancel button
    cancels it in nabd too: a tag put on the rabbit later is not written.
    With leave_interactive, the packet is sent before leaving interactive
    mode: nabd writes the tag first, then plays the messages other services
    queued meanwhile (sending it after would let one of them start first).
    """
    request_id = packet["request_id"]
    writer.write((json.dumps(packet) + "\r\n").encode("utf8"))
    if leave_interactive:
        writer.write(
            b'{"type":"mode","mode":"idle","events":[],'
            b'"request_id":"idle"}\r\n'
        )
    await writer.drain()
    try:
        response = await wait_for_packet(
            reader, timeout, is_response(request_id)
        )
    except RfidCanceled:
        response = await cancel_rfid_write(reader, writer, request_id)
        if response is None:
            return {"status": "uncertain"}
    else:
        if response is None:
            response = await cancel_rfid_write(reader, writer, request_id)
            if response is None:
                return {"status": "uncertain"}
            if response["status"] == "canceled":
                return {
                    "status": "timeout",
                    "message": "No RFID tag was detected.",
                }
    result = {"status": response["status"]}
    if "message" in response:
        result["message"] = response["message"]
    return result


class NabWebRfidCancelView(View):
    """Stop waiting for a tag (read, write or reset)."""

    def post(self, request, *args, **kwargs):
        rfid_cancel.set()
        return JsonResponse({"status": "ok"})


class NabWebRfidReadView(View):
    READ_TIMEOUT = RFID_TIMEOUT

    async def read_tag(self, timeout):
        return await NabdConnection.transaction(self._do_read_tag, timeout)

    async def _do_read_tag(self, reader, writer, timeout):
        is_idle, error_msg = await check_is_idle_state(reader)
        if not is_idle:
            return error_msg
        try:
            event = await read_tag_event(reader, writer, timeout)
        except RfidCanceled:
            return {"status": "canceled"}
        if "status" in event:
            return event
        return {"status": "ok", "event": event}

    def post(self, request, *args, **kwargs):
        rfid_cancel.clear()
        read_result = asyncio.run(
            self.read_tag(NabWebRfidReadView.READ_TIMEOUT)
        )
        return JsonResponse(read_result)


class NabWebRfidWriteView(View):
    WRITE_TIMEOUT = RFID_TIMEOUT

    async def write_tag(self, tech, uid, picture, app, data, timeout):
        return await NabdConnection.transaction(
            self._do_write_tag, tech, uid, picture, app, data, timeout
        )

    async def _do_write_tag(
        self, reader, writer, tech, uid, picture, app, data, timeout
    ):
        is_idle, error_msg = await check_is_idle_state(reader)
        if not is_idle:
            return error_msg
        packet = {
            "type": "rfid_write",
            "tech": tech,
            "uid": uid,
            "picture": int(picture),
            "app": app,
            "data": data,
            "request_id": "rfid_write",
        }
        result = await rfid_write(reader, writer, packet, timeout)
        result["rfid"] = {
            "tech": tech,
            "uid": uid,
            "picture": picture,
            "app": app,
            "data": data,
        }
        return result

    def post(self, request, *args, **kwargs):
        if (
            "tech" not in request.POST
            or "uid" not in request.POST
            or "picture" not in request.POST
            or "app" not in request.POST
        ):
            return JsonResponse(
                {"status": "error", "message": "Missing arguments."},
                status=400,
            )
        tech = request.POST["tech"]
        uid = request.POST["uid"]
        picture = request.POST["picture"]
        app = request.POST["app"]
        if "data" in request.POST:
            data = request.POST["data"]
        else:
            data = ""
        rfid_cancel.clear()
        write_result = asyncio.run(
            self.write_tag(
                tech,
                uid,
                picture,
                app,
                data,
                NabWebRfidWriteView.WRITE_TIMEOUT,
            )
        )
        if write_result["status"] == "ok":
            # The list shows written tags only.
            now = timezone.now()
            fields = {}
            if "name" in request.POST:
                fields["name"] = request.POST["name"].strip()[
                    : Tag._meta.get_field("name").max_length
                ]
            write_result["recorded"] = record_tag(
                uid,
                tech,
                picture=int(picture),
                # "255" is the page's "None" application.
                app=None if app == "255" else app,
                data=data,
                karotz=parse_karotz(request.POST.get("karotz")),
                written_at=now,
                seen_at=now,
                **fields,
            )
        return JsonResponse(write_result)


class NabWebRfidResetView(View):
    """
    Erase pynab's data from a tag of the list (its Karotz block 7 is kept),
    then forget it. The user puts the tag on the rabbit: nabd must read it
    first, to know where pynab's data starts.
    """

    async def reset_tag(self, uid, timeout):
        return await NabdConnection.transaction(
            self._do_reset_tag, uid, timeout
        )

    async def _do_reset_tag(self, reader, writer, uid, timeout):
        is_idle, error_msg = await check_is_idle_state(reader)
        if not is_idle:
            return error_msg
        try:
            event = await read_tag_event(reader, writer, timeout)
        except RfidCanceled:
            return {"status": "canceled"}
        if "status" in event:
            return event
        if event["uid"] != uid:
            return {"status": "other-tag", "uid": event["uid"]}
        if event["tech"] != "st25tb":
            return {"status": "unsupported"}
        packet = {
            "type": "rfid_write",
            "tech": event["tech"],
            "uid": uid,
            "clear": True,
            "request_id": "rfid_clear",
        }
        # nabd writes tags when idle: rfid_write leaves interactive mode.
        result = await rfid_write(
            reader, writer, packet, RFID_WRITE_WAIT, leave_interactive=True
        )
        if result["status"] == "timeout":
            # Read, then lifted before nabd could erase it.
            result["status"] = "removed"
        return result

    def post(self, request, uid, *args, **kwargs):
        if not Tag.objects.filter(uid=uid).exists():
            return JsonResponse(
                {"status": "error", "message": "Unknown tag."}, status=404
            )
        rfid_cancel.clear()
        result = asyncio.run(self.reset_tag(uid, RFID_TIMEOUT))
        if result["status"] == "ok":
            Tag.objects.filter(uid=uid).delete()
        else:
            logging.warning(f"Reset of tag {uid}: {result}")
        return JsonResponse(result)


class NabWebRfidTagsView(View):
    """
    The list of tags alone, to refresh it after a read or a write: unlike
    the page, it does not ask nabd anything.
    """

    def get(self, request, *args, **kwargs):
        rfid_services = NabWebRfidView.get_rfid_services()
        return render(
            request,
            "nabweb/rfid/_tags.html",
            {"tags": NabWebRfidView.get_tags(rfid_services)},
        )


class NabWebRfidTagView(View):
    """Rename (POST name=) or forget (DELETE) a tag of the list."""

    def post(self, request, uid, *args, **kwargs):
        if "name" not in request.POST:
            return JsonResponse(
                {"status": "error", "message": "Missing arguments."},
                status=400,
            )
        name = request.POST["name"].strip()[
            : Tag._meta.get_field("name").max_length
        ]
        updated = Tag.objects.filter(uid=uid).update(name=name)
        if not updated:
            return JsonResponse(
                {"status": "error", "message": "Unknown tag."}, status=404
            )
        return JsonResponse({"status": "ok", "name": name})

    def delete(self, request, uid, *args, **kwargs):
        deleted, _ = Tag.objects.filter(uid=uid).delete()
        if not deleted:
            return JsonResponse(
                {"status": "error", "message": "Unknown tag."}, status=404
            )
        return JsonResponse({"status": "ok"})


class RabbitNameForm(forms.Form):
    name = forms.CharField(max_length=64, required=False)


class WarrenGroupForm(forms.Form):
    group = forms.RegexField(
        regex=r"\A[0-9a-fA-F]{32}\Z",
        max_length=32,
        error_messages={"invalid": _("Enter a 32-character Warren code.")},
    )


class NabWebWarrenView(BaseView):
    def template_name(self):
        return "nabweb/warren/index.html"

    def get_context(self):
        context = super().get_context()
        config = RabbitConfig.load()
        context["rabbit"] = config
        context["group_form"] = WarrenGroupForm()
        try:
            context["warren"] = asyncio.run(
                warren.request({"type": "status"}, 2)
            )
        except (OSError, asyncio.TimeoutError, ValueError):
            logging.warning("Could not query Warren daemon", exc_info=True)
            context["warren_error"] = True
        peers = context.get("warren", {}).get("peers", [])
        online = {
            peer["id"]: peer
            for peer in peers
            if config.warren_group and peer["group"] == config.warren_group
        }
        members = [
            {"id": peer["id"], "name": peer["name"], "online": True}
            for peer in online.values()
        ]
        if config.warren_group:
            for member in WarrenMember.objects.filter(
                group=config.warren_group
            ).order_by("name", "identity"):
                if member.identity not in online and not any(
                    peer["id"] == member.identity for peer in peers
                ):
                    members.append(
                        {
                            "id": member.identity,
                            "name": member.name,
                            "online": False,
                            "last_seen": member.last_seen,
                        }
                    )
        context["warren_members"] = members
        nearby = {}
        for peer in peers:
            if peer["group"]:
                nearby.setdefault(peer["group"], []).append(peer["name"])
        context["nearby_warrens"] = [
            {"group": group, "names": names} for group, names in nearby.items()
        ]
        return context

    def post(self, request, *args, **kwargs):
        config = RabbitConfig.load()
        action = request.POST.get("action")
        if action == "forget":
            context = self.get_context()
            if context.get("warren_error"):
                return JsonResponse(
                    {"status": "error", "message": "Warren is unavailable."},
                    status=503,
                )
            identity = request.POST.get("identity", "")
            if any(
                peer["id"] == identity
                for peer in context.get("warren", {}).get("peers", [])
            ):
                return HttpResponseBadRequest("Rabbit is still nearby.")
            deleted = WarrenMember.objects.filter(
                identity=identity, group=config.warren_group
            ).delete()[0]
            if not deleted:
                return HttpResponseBadRequest("Unknown Warren member.")
            context = self.get_context()
            context["settings_message"] = _("Rabbit removed from the list.")
            return render(request, self.template_name(), context=context)
        form = WarrenGroupForm(request.POST)
        old_group = config.warren_group
        if action == "leave":
            config.warren_group = ""
        elif action == "create" and config.name:
            config.warren_group = uuid.uuid4().hex
        elif action == "join" and config.name:
            if not form.is_valid():
                context = self.get_context()
                context["group_form"] = form
                return render(request, self.template_name(), context=context)
            config.warren_group = form.cleaned_data["group"].lower()
        else:
            return HttpResponseBadRequest("Invalid Warren action.")
        with transaction.atomic():
            locked = RabbitConfig.objects.select_for_update().get(pk=config.pk)
            if locked.warren_group != old_group:
                return HttpResponseBadRequest("Warren settings changed.")
            locked.warren_group = config.warren_group
            locked.save(update_fields=["warren_group"])
            if old_group != locked.warren_group:
                WarrenMember.objects.filter(group=old_group).delete()
        NabWarrend.signal_daemon()
        context = self.get_context()
        context["settings_message"] = _("Warren settings saved.")
        return render(request, self.template_name(), context=context)


class HostnameForm(forms.Form):
    hostname = forms.CharField(
        max_length=63,
        validators=[
            RegexValidator(
                r"\A[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?\Z",
                _(
                    "Use 1 to 63 letters, digits or hyphens; "
                    "start and end with a letter or digit."
                ),
            )
        ],
    )


class RabbitSettingsForm(forms.Form):
    name = forms.CharField(max_length=64, required=False)
    location = forms.CharField(required=False)
    timezone = forms.CharField()
    locale = forms.ChoiceField()

    def __init__(self, *args, current_timezone=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_timezone = current_timezone
        self.fields["locale"].choices = [
            (to_locale(language), label)
            for language, label in settings.LANGUAGES
        ]

    def clean_location(self):
        location = self.cleaned_data["location"]
        if not location:
            return None
        try:
            return parse_location(location)
        except ValueError as error:
            raise forms.ValidationError(_("Invalid location.")) from error

    def clean_timezone(self):
        zone = self.cleaned_data["timezone"]
        if zone not in common_timezones and zone != self.current_timezone:
            raise forms.ValidationError(_("Invalid time zone."))
        return zone


def update_hosts_hostname(old_hostname, new_hostname, path="/etc/hosts"):
    path = os.path.realpath(path)
    with open(path, encoding="utf-8") as hosts_file:
        original = hosts_file.read()
    lines = []
    for line in original.splitlines(keepends=True):
        entry, separator, comment = line.partition("#")
        fields = entry.split()
        if fields and fields[0] in ("127.0.0.1", "127.0.1.1", "::1"):
            address_end = len(entry) - len(entry.lstrip()) + len(fields[0])
            aliases = re.sub(
                r"(?<!\S)" + re.escape(old_hostname) + r"(?!\S)",
                lambda match: (
                    match.group() + " " + new_hostname
                    if old_hostname.lower() == "localhost"
                    else new_hostname
                ),
                entry[address_end:],
                flags=re.IGNORECASE,
            )
            entry = entry[:address_end] + aliases
        lines.append(entry + separator + comment)
    updated = "".join(lines)
    if updated != original:
        original_stat = os.stat(path)
        fd, temporary_path = tempfile.mkstemp(dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as hosts_file:
                os.fchown(
                    hosts_file.fileno(),
                    original_stat.st_uid,
                    original_stat.st_gid,
                )
                os.fchmod(hosts_file.fileno(), original_stat.st_mode & 0o7777)
                hosts_file.write(updated)
            os.replace(temporary_path, path)
        finally:
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)


class NabWebSytemInfoView(BaseView):
    def template_name(self):
        return "nabweb/system-info/index.html"

    def get_wifi_network(self):
        try:
            result = subprocess.run(
                [
                    "nmcli",
                    "--terse",
                    "--escape",
                    "no",
                    "--fields",
                    "ACTIVE,SSID",
                    "device",
                    "wifi",
                    "list",
                    "--rescan",
                    "no",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
                env={**os.environ, "LC_ALL": "C"},
            )
        except (OSError, subprocess.SubprocessError):
            logging.exception("Could not read the active Wi-Fi network")
            return ""
        for line in result.stdout.splitlines():
            active, separator, ssid = line.partition(":")
            if separator and active == "yes":
                return ssid
        return ""

    def get_os_info(self):
        version = "(Unknown)"
        if os.path.isdir("/boot/dietpi"):
            variant = "DietPi"
        elif os.path.isfile("/etc/rpi-issue"):
            variant = "Raspberry Pi"
        else:
            variant = ""
        try:
            with open("/etc/os-release") as release_f:
                line = release_f.readline()
                matchObj = re.match(r'PRETTY_NAME="(.+)"$', line, re.M)
                if matchObj:
                    version = matchObj.group(1)
        except FileNotFoundError:
            pass
        kernel_release = platform.release()
        kernel_build = platform.version()
        kernel_machine = platform.machine()
        matchObj = re.match(r"#[0-9]+", kernel_build)
        if matchObj:
            kernel_build = matchObj.group()
        version = (
            f"{version} - "
            f"Kernel {kernel_release} {kernel_build} {kernel_machine}"
        )
        hostname = os.popen("hostname").read().rstrip()
        ip_address = os.popen("hostname -I").read().rstrip()
        wifi_essid = self.get_wifi_network()
        try:
            with open("/proc/uptime", "r") as uptime_f:
                uptime = int(float(uptime_f.readline().split()[0]))
        except FileNotFoundError:
            uptime = 0
        ssh_state = os.popen("systemctl is-active dropbear").read().rstrip()
        if ssh_state == "inactive":
            ssh_state = os.popen("systemctl is-active ssh").read().rstrip()
        if ssh_state == "active" and os.path.isfile("/run/sshwarn"):
            ssh_state = "sshwarn"
        return {
            "variant": variant,
            "version": version,
            "hostname": hostname,
            "address": ip_address,
            "network": wifi_essid,
            "uptime": uptime,
            "ssh": ssh_state,
        }

    def get_pi_info(self):
        model = hardware.device_model()
        return {"model": model}

    def get_context(self):
        context = super().get_context()
        gestalt = asyncio.run(self.query_gestalt())
        context["gestalt"] = gestalt
        context["os"] = self.get_os_info()
        context["pi"] = self.get_pi_info()
        context["name_form"] = RabbitNameForm(
            initial={"name": RabbitConfig.load().name}
        )
        context["hostname_form"] = HostnameForm(
            initial={"hostname": context["os"]["hostname"]}
        )
        section = self.request.GET.get("section", "")
        sections = ("rabbit", "network", "updates", "status", "power", "help")
        context["section"] = section if section in sections else "rabbit"
        context["section_open"] = section in sections
        weather = WeatherConfig.load()
        zone = ClockSettingsView().get_system_tz()
        context["weather"] = weather
        context["timezone"] = zone
        context["timezones"] = common_timezones
        context["settings_form"] = RabbitSettingsForm(
            initial={
                "name": RabbitConfig.load().name,
                "timezone": zone,
                "locale": Config.load().locale,
            },
            current_timezone=zone,
        )
        context["hardware_attention"] = False
        if gestalt.get("status") == "ok":
            hardware_info = gestalt.get("result", {}).get("hardware", {})
            context["hardware_attention"] = (
                not hardware_info.get("model")
                or not hardware_info.get("sound_card")
                or not hardware_info.get("sound_input")
                or not hardware_info.get("rfid")
                or any(
                    not hardware_info.get(ear)
                    or "broken" in hardware_info[ear].lower()
                    for ear in ("left_ear_status", "right_ear_status")
                )
            )
        rabbit = RabbitConfig.load()
        context["system_groups"] = [
            {
                "name": _("Set up"),
                "items": [
                    (
                        "rabbit",
                        _("Your rabbit"),
                        "rabbit",
                        "pink",
                        rabbit.name or _("No name yet"),
                    ),
                    (
                        "network",
                        _("Network"),
                        "wifi",
                        "sky",
                        context["os"]["network"] or _("Unknown"),
                    ),
                ],
            },
            {
                "name": _("Maintenance"),
                "items": [
                    (
                        "updates",
                        _("Updates"),
                        "arrow-repeat",
                        "lime",
                        _("Software updates"),
                    ),
                    (
                        "status",
                        _("Status"),
                        "cpu",
                        "orange",
                        (
                            _("Can't reach nabd")
                            if gestalt.get("status") != "ok"
                            else (
                                _("Check hardware")
                                if context["hardware_attention"]
                                else _("Hardware available")
                            )
                        ),
                    ),
                    (
                        "power",
                        _("Power"),
                        "power",
                        "pink",
                        _("Restart or shut down"),
                    ),
                ],
            },
            {
                "name": _("Support"),
                "items": [
                    (
                        "help",
                        _("Help"),
                        "question-lg",
                        "lime",
                        _("Lights, voice and links"),
                    ),
                ],
            },
        ]
        context["repositories"] = [
            (key, GitInfo.NAMES[key]) for key in GitInfo.REPOSITORIES
        ]
        return context

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action")
        if action == "settings":
            current_zone = ClockSettingsView().get_system_tz()
            form = RabbitSettingsForm(
                request.POST, current_timezone=current_zone
            )
            message = None
            if form.is_valid():
                data = form.cleaned_data
                try:
                    if data["timezone"] != current_zone:
                        ClockSettingsView().set_system_tz(data["timezone"])
                except (OSError, subprocess.SubprocessError):
                    logging.exception("Could not change system time zone")
                    form.add_error(
                        "timezone", _("Could not change the time zone.")
                    )
                else:
                    with transaction.atomic():
                        rabbit = RabbitConfig.load()
                        name_changed = rabbit.name != data["name"]
                        rabbit.name = data["name"]
                        rabbit.save(update_fields=["name"])
                        weather = WeatherConfig.load()
                        location = data["location"]
                        location_changed = bool(
                            location and location != weather.location
                        )
                        if location_changed:
                            weather.location = location
                            weather.location_user_friendly = str(
                                Place(location)
                            )
                            weather.save(
                                update_fields=[
                                    "location",
                                    "location_user_friendly",
                                ]
                            )
                        config = Config.load()
                        locale_changed = config.locale != data["locale"]
                        config.locale = data["locale"]
                        config.save(update_fields=["locale"])
                    if name_changed:
                        NabWarrend.signal_daemon()
                    if location_changed:
                        NabWeatherd.signal_daemon()
                        NabAirqualityd.signal_daemon()
                    if data["timezone"] != current_zone:
                        from nabclockd.nabclockd import NabClockd

                        NabClockd.signal_daemon()
                    if locale_changed:
                        asyncio.run(
                            NabWebView().notify_config_update("nabd", "locale")
                        )
                        translation.activate(to_language(config.locale))
                        request.LANGUAGE_CODE = translation.get_language()
                    message = _("Settings saved.")
            context = self.get_context()
            context["section"] = "rabbit"
            context["section_open"] = True
            context["settings_form"] = form
            if form.cleaned_data.get("location"):
                context["selected_location"] = str(
                    Place(form.cleaned_data["location"])
                )
        elif action == "name":
            form = RabbitNameForm(request.POST)
            if form.is_valid():
                config = RabbitConfig.load()
                config.name = form.cleaned_data["name"]
                config.save(update_fields=["name"])
                NabWarrend.signal_daemon()
                message = _("Rabbit name saved.")
            else:
                message = None
            context = self.get_context()
            context["name_form"] = form
        elif action == "hostname":
            form = HostnameForm(request.POST)
            message = None
            if form.is_valid():
                hostname = form.cleaned_data["hostname"].lower()
                old_hostname = socket.gethostname()
                if hostname != old_hostname:
                    try:
                        subprocess.run(
                            ["hostnamectl", "set-hostname", hostname],
                            check=True,
                            capture_output=True,
                            text=True,
                            timeout=10,
                        )
                    except (OSError, subprocess.SubprocessError):
                        logging.exception("Could not change hostname")
                        form.add_error(
                            "hostname",
                            _(
                                "Could not confirm the hostname change. "
                                "Check the logs and current hostname."
                            ),
                        )
                    else:
                        try:
                            update_hosts_hostname(old_hostname, hostname)
                        except OSError:
                            logging.exception("Could not update /etc/hosts")
                            form.add_error(
                                "hostname",
                                _(
                                    "Hostname changed, but /etc/hosts could "
                                    "not be updated. Check the logs."
                                ),
                            )
                if not form.errors:
                    message = _(
                        "Hostname saved. Reconnect using the new hostname "
                        "if necessary."
                    )
            context = self.get_context()
            context["section"] = "network"
            context["section_open"] = True
            context["hostname_form"] = form
        else:
            return HttpResponseBadRequest("Unknown action.")
        context["settings_message"] = message
        return render(request, self.template_name(), context=context)


class NabWebMicrophoneView(View):
    async def request_microphone(self, action, gain=None):
        return await NabdConnection.transaction(
            self._request_microphone, action, gain
        )

    async def _request_microphone(self, reader, writer, action, gain):
        packet = {
            "type": "microphone",
            "action": action,
            "request_id": "microphone",
        }
        if gain is not None:
            packet["gain"] = gain
        writer.write((json.dumps(packet) + "\r\n").encode("utf8"))
        await writer.drain()
        while True:
            line = await asyncio.wait_for(reader.readline(), 5)
            if not line:
                return {"status": "error", "message": "Nabd disconnected."}
            response = json.loads(line.decode("utf8"))
            if response.get("request_id") == "microphone":
                return response

    def get(self, request):
        response = asyncio.run(self.request_microphone("status"))
        return JsonResponse(response)

    def post(self, request):
        action = request.POST.get("action")
        if action == "start":
            response = asyncio.run(self.request_microphone(action))
        elif action == "gain":
            try:
                gain = int(request.POST.get("gain", ""))
            except ValueError:
                return HttpResponseBadRequest("Invalid microphone gain.")
            if not 0 <= gain <= 100:
                return HttpResponseBadRequest("Invalid microphone gain.")
            response = asyncio.run(self.request_microphone(action, gain))
        else:
            return HttpResponseBadRequest("Invalid microphone action.")
        return JsonResponse(response)


class NabWebHardwareTestView(View):
    TEST_TIMEOUT = 30.0

    async def hardware_test(self, test, timeout):
        return await NabdConnection.transaction(
            self._do_hardware_test, test, timeout
        )

    async def _do_hardware_test(self, reader, writer, test, timeout):
        try:
            packet = (
                f'{{"type":"test","test":"{test}","request_id":"test"}}\r\n'
            )
            writer.write(packet.encode("utf8"))
            await writer.drain()
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout)
                packet = json.loads(line.decode("utf8"))
                if (
                    "type" in packet
                    and packet["type"] == "response"
                    and "request_id" in packet
                    and packet["request_id"] == "test"
                ):
                    if packet.get("status") != "ok":
                        return {
                            "status": "error",
                            "message": packet.get(
                                "message", "Hardware test failed."
                            ),
                        }
                    return {"status": "ok", "result": packet}
        except asyncio.TimeoutError:
            return {
                "status": "error",
                "message": "Communication with Nabd timed out (running test).",
            }

    def post(self, request, *args, **kwargs):
        test = kwargs.get("test")
        test_result = asyncio.run(
            self.hardware_test(test, NabWebHardwareTestView.TEST_TIMEOUT)
        )
        return JsonResponse(test_result)


class GitInfo:
    REPOSITORIES = {
        "pynab": ".",
        "sound_driver": "../wm8960",
        "ears_driver": "../tagtagtag-ears/",
        "rfid_driver": "../cr14/",
        "nfc_driver": "../st25r391x/",
        "nabblockly": "nabblockly",
        "pynab_cli": "../pynab_cli/",
    }
    NAMES = {
        "pynab": "Pynab",
        "sound_driver": "Tagtagtag sound card driver",
        "ears_driver": "Ears driver",
        "rfid_driver": "RFID reader driver",
        "nfc_driver": "NFC card driver",
        "nabblockly": "NabBlockly",
        "pynab_cli": "Pynab CLI",
    }

    @staticmethod
    def get_root_dir():
        root_dir = (
            os.popen(
                "sed -nE -e 's|WorkingDirectory=(.+)|\\1|p' "
                "< /lib/systemd/system/nabd.service"
            )
            .read()
            .rstrip()
        )
        if root_dir == "":
            root_dir = os.path.dirname(os.path.dirname(__file__))
        return root_dir

    @staticmethod
    def get_repository_info(repository, cached=False, force=False):
        relpath = GitInfo.REPOSITORIES[repository]
        cache_key = f"git/info/{repository}"
        if not force:
            info = cache.get(cache_key)
            if info is not None:
                return info
        if cached:
            return None
        info = GitInfo.do_get_repository_info(repository, relpath)
        timeout = 600
        if info["status"] == "ok":
            timeout = 86400
        cache.set(cache_key, info, timeout)
        return info

    @staticmethod
    def do_get_repository_info(repository, relpath):
        root_dir = GitInfo.get_root_dir()
        if root_dir is None:
            return {
                "status": "error",
                "message": "Cannot locate Pynab installation from "
                "OS systemd services.",
                "info_date": datetime.datetime.now(),
                "name": GitInfo.NAMES[repository],
            }
        repo_dir = root_dir + "/" + relpath
        try:
            repo_owner = str(os.stat(repo_dir).st_uid)
        except FileNotFoundError:
            return {
                "status": "error",
                "message": "Repository directory not found.",
                "info_date": datetime.datetime.now(),
                "name": GitInfo.NAMES[repository],
            }
        head_sha1 = (
            os.popen(f"git -C {repo_dir} rev-parse HEAD").read().rstrip()
        )
        if head_sha1 == "":
            return {
                "status": "error",
                "message": "Cannot get HEAD - not a git repository?",
                "info_date": datetime.datetime.now(),
                "name": GitInfo.NAMES[repository],
            }
        info = {}
        info["head"] = head_sha1
        info["branch"] = (
            os.popen(f"git -C {repo_dir} rev-parse --abbrev-ref HEAD")
            .read()
            .rstrip()
        )
        upstream_branch = (
            os.popen(
                f"git -C {repo_dir} rev-parse --abbrev-ref @{{upstream}} "
                f"2>/dev/null"
            )
            .read()
            .rstrip()
        )
        # note: upstream_branch will be "" if on purely local branch
        info["upstream_branch"] = upstream_branch
        remote = upstream_branch.split("/")[0]
        # note: url will be "" if on purely local branch
        info["url"] = (
            os.popen(f"git -C {repo_dir} remote get-url {remote} 2>/dev/null")
            .read()
            .rstrip()
        )
        info["local_changes"] = (
            os.popen(
                f"(git -C {repo_dir} status -s) >/dev/null && "
                f"git -C {repo_dir} diff-index --quiet HEAD -- || "
                f"echo 'local_changes' "
            )
            .read()
            .strip()
            != ""
        )
        commits_count = (
            os.popen(
                f"sudo -u \\#{repo_owner} "
                f"git -C {repo_dir} fetch -t -f >/dev/null && "
                f"git -C {repo_dir} rev-list --count HEAD..{upstream_branch}"
            )
            .read()
            .rstrip()
        )
        local_commits_count = (
            os.popen(
                f"git -C {repo_dir} rev-list --count {upstream_branch}..HEAD"
            )
            .read()
            .rstrip()
        )
        if commits_count == "":
            info["status"] = "error"
            info["message"] = (
                "Cannot get number of commits from upstream. "
                "Not connected to the internet?"
            )
        else:
            info["status"] = "ok"
            info["commits_count"] = int(commits_count)
            info["local_commits_count"] = int(local_commits_count)
        info["tag"] = (
            os.popen(
                f"git -C {repo_dir} describe --long --tags --always "
                f"2>/dev/null"
            )
            .read()
            .strip()
        )
        info["info_date"] = datetime.datetime.now()
        info["name"] = GitInfo.NAMES[repository]
        return info


class NabWebUpgradeView(BaseView):
    def template_name(self):
        return "nabweb/upgrade/index.html"

    def get_context(self):
        context = super().get_context()
        last_check = None
        partial = False
        pynab_info = GitInfo.get_repository_info("pynab")
        for repository in GitInfo.REPOSITORIES.keys():
            info = GitInfo.get_repository_info(repository, cached=True)
            if info is None:
                partial = True
                continue
            context[repository] = info
            if last_check is None:
                last_check = info["info_date"]
            else:
                last_check = min(last_check, info["info_date"])
        updatable = (
            "commits_count" in pynab_info
            and pynab_info["commits_count"] > 0
            and "local_commits_count" in pynab_info
            and pynab_info["local_commits_count"] == 0
        )
        context["partial"] = partial
        context["updatable"] = updatable
        context["last_check"] = last_check
        return context


class NabWebUpgradeRepositoryInfoView(View):
    def get(self, request, *args, **kwargs):
        repository = kwargs.get("repository")
        if repository not in GitInfo.REPOSITORIES:
            return JsonResponse({"status": "error"}, status=404)
        repo_info = GitInfo.get_repository_info(repository)
        if request.GET.get("format") == "json":
            return JsonResponse(repo_info)
        pynab_info = GitInfo.get_repository_info("pynab", cached=True)
        updatable = (
            pynab_info is not None
            and "commits_count" in pynab_info
            and pynab_info["commits_count"] > 0
            and "local_commits_count" in pynab_info
            and pynab_info["local_commits_count"] == 0
        )
        template_name = "nabweb/upgrade/_repository.html"
        context = {"repo": repo_info, "updatable": updatable}
        return render(request, template_name, context=context)


class NabWebUpgradeCheckNowView(View):
    def post(self, request, *args, **kwargs):
        for repository in GitInfo.REPOSITORIES.keys():
            GitInfo.get_repository_info(repository, force=True)
        return JsonResponse({"status": "ok"})


class NabWebUpgradeStatusView(View):
    def get(self, request, *args, **kwargs):
        repo_info = GitInfo.get_repository_info("pynab")
        return JsonResponse(repo_info)


class NabWebUpgradeNowView(View):
    root_owner = "1000"

    def get(self, request, *args, **kwargs):
        step = (
            os.popen(
                f"sudo -u \\#{self.root_owner} "
                f"flock -n /tmp/pynab.upgrade echo 'Not upgrading' "
                f"|| cat /tmp/pynab.upgrade"
            )
            .read()
            .rstrip()
        )
        if step == "Not upgrading":
            return JsonResponse({"status": "done"})
        else:
            return JsonResponse({"status": "ok", "message": step})

    def post(self, request, *args, **kwargs):
        root_dir = GitInfo.get_root_dir()
        if root_dir is None:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Cannot locate Pynab installation.",
                },
                status=500,
            )
        try:
            self.root_owner = str(os.stat(root_dir).st_uid)
        except FileNotFoundError:
            return JsonResponse(
                {
                    "status": "error",
                    "message": "Pynab installation directory not found.",
                },
                status=500,
            )
        locked = (
            os.popen(
                f"sudo -u \\#{self.root_owner} "
                f"flock -n /tmp/pynab.upgrade echo 'OK' "
                f"|| echo 'Locked'"
            )
            .read()
            .rstrip()
        )
        if locked == "OK":
            command = [
                "/usr/bin/nohup",
                "sudo",
                "-u",
                f"#{self.root_owner}",
                "flock",
                "/tmp/pynab.upgrade",
                "bash",
                f"{root_dir}/upgrade.sh",
            ]
            subprocess.Popen(
                command,
                stdout=open("/tmp/pynab-upgrade-stdout.log", "w"),
                stderr=open("/tmp/pynab-upgrade-stderr.log", "w"),
                preexec_fn=os.setpgrp,
            )
            return JsonResponse({"status": "ok"})
        if locked == "Locked":
            return JsonResponse({"status": "ok"})
        return JsonResponse(
            {
                "status": "error",
                "message": "Could not acquire lock, a problem occurred.",
            }
        )


class NabWebShutdownView(View):
    SHUTDOWN_TIMEOUT = 30.0

    async def os_shutdown(self, mode):
        connection = NabdConnection()
        try:
            await connection.__aenter__()
        except ConnectionRefusedError:
            return {"status": "unavailable"}
        except (OSError, asyncio.TimeoutError):
            logging.exception("Could not contact nabd for power action")
            return {
                "status": "error",
                "message": "Could not contact nabd.",
            }
        try:
            return await self._do_os_shutdown(
                connection.reader, connection.writer, mode
            )
        except (OSError, ValueError):
            logging.exception("Nabd power request failed")
            return {"status": "error", "message": "Nabd power request failed."}
        finally:
            await connection.__aexit__(None, None, None)

    async def _do_os_shutdown(self, reader, writer, mode):
        try:
            packet = (
                f'{{"type":"shutdown","mode":"{mode}",'
                f'"request_id":"shutdown"}}\r\n'
            )
            writer.write(packet.encode("utf8"))
            await writer.drain()
            while True:
                line = await asyncio.wait_for(
                    reader.readline(), NabWebShutdownView.SHUTDOWN_TIMEOUT
                )
                packet = json.loads(line.decode("utf8"))
                if (
                    "type" in packet
                    and packet["type"] == "response"
                    and "request_id" in packet
                    and packet["request_id"] == "shutdown"
                ):
                    if packet.get("status") != "ok":
                        return {
                            "status": "error",
                            "message": packet.get(
                                "message", "Power request failed."
                            ),
                        }
                    return {"status": "ok", "result": packet}
        except asyncio.TimeoutError:
            return {
                "status": "error",
                "message": "Communication with Nabd timed out (shutdown).",
            }

    def post(self, request, *args, **kwargs):
        mode = kwargs.get("mode")
        if mode not in ("reboot", "shutdown"):
            return HttpResponseBadRequest("Invalid power action.")
        shutdown_result = asyncio.run(self.os_shutdown(mode))
        if shutdown_result.get("status") == "unavailable":
            try:
                subprocess.run(
                    [
                        "/bin/systemctl",
                        "--no-block",
                        "reboot" if mode == "reboot" else "poweroff",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError):
                logging.exception("Could not request system power action")
                return JsonResponse(
                    {"status": "error", "message": _("Power request failed.")},
                    status=500,
                )
            return JsonResponse({"status": "ok", "direct": True})
        return JsonResponse(
            shutdown_result,
            status=200 if shutdown_result.get("status") == "ok" else 503,
        )
