import asyncio
import datetime
import json
import os
import subprocess
import tempfile
import threading
import time
from unittest import TestCase as UnitTestCase
from unittest import mock

from django.http import JsonResponse
from django.template.loader import render_to_string
from django.test import Client, RequestFactory, SimpleTestCase, TestCase
from django.utils import translation

from nabclockd.models import Config as ClockConfig
from nabclockd.views import SettingsView as ClockSettingsView
from nabcommon import nabservice
from nabd.i18n import Config as LocaleConfig
from nabmastodond.models import Config as MastodonConfig
from nabtaichid.models import Config as TaichiConfig
from nabweatherd.models import Config as WeatherConfig
from nabweb.models import RabbitConfig, Tag
from nabweb.views import (
    NabWebLiveStatusView,
    NabWebMicrophoneView,
    NabWebRfidReadView,
    NabWebRfidResetView,
    NabWebRfidView,
    NabWebRfidWriteView,
    NabWebShutdownView,
    NabWebSytemInfoView,
    RfidCanceled,
    is_response,
    rfid_cancel,
    rfid_write,
    scheduled_transition,
    update_hosts_hostname,
    wait_for_packet,
)


class TestMicrophoneView(UnitTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @mock.patch.object(NabWebMicrophoneView, "request_microphone")
    def test_gain_is_validated_and_forwarded(self, request_microphone):
        request_microphone.return_value = {"status": "ok", "gain": 70}
        view = NabWebMicrophoneView.as_view()
        response = view(
            self.factory.post(
                "/system-info/microphone/", {"action": "gain", "gain": "70"}
            )
        )
        self.assertEqual(json.loads(response.content)["gain"], 70)
        request_microphone.assert_awaited_once_with("gain", 70)
        response = view(
            self.factory.post(
                "/system-info/microphone/", {"action": "gain", "gain": "101"}
            )
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(request_microphone.await_count, 1)

    @mock.patch.object(NabWebMicrophoneView, "request_microphone")
    def test_start_is_forwarded(self, request_microphone):
        request_microphone.return_value = {"status": "ok"}
        response = NabWebMicrophoneView.as_view()(
            self.factory.post("/system-info/microphone/", {"action": "start"})
        )
        self.assertEqual(response.status_code, 200)
        request_microphone.assert_awaited_once_with("start")

    def test_microphone_controls_require_supported_hardware(self):
        context = {
            "section": "status",
            "os": {"uptime": 0},
            "gestalt": {
                "status": "ok",
                "result": {"uptime": 0, "hardware": {"sound_input": True}},
            },
        }
        rendered = render_to_string("nabweb/system-info/index.html", context)
        self.assertIn('id="microphone-start"', rendered)
        self.assertIn('id="microphone-level"', rendered)
        context["gestalt"]["result"]["hardware"]["sound_input"] = False
        rendered = render_to_string("nabweb/system-info/index.html", context)
        self.assertNotIn('id="microphone-start"', rendered)


class TestView(TestCase):
    def test_get_home(self):
        c = Client()
        response = c.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.templates[0].name, "nabweb/index.html")
        self.assertTrue("services" in response.context)
        self.assertTrue("nabmastodond" in response.context["services"])
        self.assertTrue("current_locale" in response.context)
        self.assertEqual(response.context["current_locale"], "fr_FR")
        for url in ("/home/settings/", "/upgrade/", "/help/"):
            self.assertNotContains(response, f'href="{url}"')

    def test_legacy_home_keeps_settings_accessible(self):
        response = self.client.get("/home/settings/")
        self.assertTemplateUsed(response, "nabweb/legacy-home.html")
        self.assertContains(response, "/home/settings/")

    def test_post_home_empty(self):
        c = Client()
        response = c.post("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.templates[0].name, "nabweb/index.html")
        self.assertTrue("services" in response.context)
        self.assertTrue("nabmastodond" in response.context["services"])
        self.assertTrue("current_locale" in response.context)
        self.assertEqual(response.context["current_locale"], "fr_FR")

    def test_post_home_set_locale(self):
        c = Client()
        response = c.post("/", {"locale": "en_US"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.templates[0].name, "nabweb/index.html")
        self.assertTrue("services" in response.context)
        self.assertTrue("nabmastodond" in response.context["services"])
        self.assertTrue("current_locale" in response.context)
        self.assertEqual(response.context["current_locale"], "en_US")

    def test_get_rfid(self):
        c = Client()
        response = c.get("/rfid/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.templates[0].name, "nabweb/rfid/index.html")
        self.assertTrue("rfid_services" in response.context)
        rfid_services = response.context["rfid_services"]
        for item in rfid_services:
            self.assertTrue("app" in item)
            self.assertTrue("name" in item)
        self.assertTrue("rfid_support" in response.context)
        self.assertEqual(response.context["rfid_support"]["status"], "error")

    def test_get_services(self):
        c = Client()
        response = c.get("/services/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabweb/services/index.html"
        )
        self.assertTrue("services" in response.context)
        self.assertFalse("nabmastodond" in response.context["services"])
        self.assertTrue("current_locale" in response.context)
        self.assertEqual(response.context["current_locale"], "fr_FR")

    @mock.patch(
        "nabclockd.nabclockd.os.path.realpath",
        return_value="/usr/share/zoneinfo/Europe/Paris",
    )
    @mock.patch("nabclockd.nabclockd.open", side_effect=FileNotFoundError)
    def test_services_without_timezone_file(self, opened, realpath):
        response = self.client.get("/services/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["timezone"], "Europe/Paris")


class TestServicesRedesign(TestCase):
    def setUp(self):
        locale = LocaleConfig.load()
        locale.locale = "en_US"
        locale.save()
        tz = mock.patch(
            "nabweb.services.ClockSettingsView.get_system_tz",
            return_value="Europe/Paris",
        )
        tz.start()
        self.addCleanup(tz.stop)

    def test_service_panels_and_tag_links_render(self):
        panels = {
            "clock": "wakeup_time_monday",
            "weather": "weather_frequency",
            "air": "visual_airquality",
            "taichi": "taichi_frequency",
            "surprise": "surprise_frequency",
            "8ball": 'name="enabled"',
            "ifttt": 'name="ifttt_key"',
            "mastodon": 'id="mastodon-connect"',
            "books": "/rfid/?app=nabbookd",
            "radio": "/rfid/?app=nabradio",
            "webhook": "/rfid/?app=nabwebhook",
            "location": 'id="location-search"',
            "timezone": 'name="timezone"',
        }
        for service, expected in panels.items():
            with self.subTest(service=service):
                response = self.client.get("/services/", {"service": service})
                self.assertContains(response, expected)
                self.assertEqual(response.context["selected"], service)
                self.assertNotContains(response, 'href="/services/legacy/"')
        self.assertTemplateUsed(
            self.client.get("/services/legacy/"),
            "nabweb/services/legacy.html",
        )

    def test_values_preserved_and_fahrenheit_disabled_in_french(self):
        config = TaichiConfig.load()
        config.taichi_frequency = 30
        config.save()
        response = self.client.get("/services/", {"service": "taichi"})
        self.assertContains(
            response, '<option value="30" selected>Rarely</option>'
        )
        self.assertEqual(TaichiConfig.load().taichi_frequency, 30)
        locale = LocaleConfig.load()
        locale.locale = "fr_FR"
        locale.save()
        response = self.client.get("/services/", {"service": "weather"})
        self.assertContains(response, '<option value="2" disabled>')
        self.assertContains(
            response, WeatherConfig.load().location_user_friendly
        )

    def test_mastodon_pairing_states_render_escaped_handles(self):
        config = MastodonConfig.load()
        config.access_token = "test-token"
        config.username = "rabbit"
        config.spouse_handle = "<rabbit>@example.test"
        for state, control in (
            (None, 'id="mastodon-propose"'),
            ("proposed", 'data-wedding="delete"'),
            ("waiting_approval", 'data-wedding="accept"'),
            ("married", 'data-wedding="delete"'),
        ):
            with self.subTest(state=state):
                config.spouse_pairing_state = state
                config.save()
                response = self.client.get(
                    "/services/", {"service": "mastodon"}
                )
                self.assertContains(response, control)
                self.assertNotContains(response, "<rabbit>@example.test")

    @mock.patch("nab8balld.views.Nab8Balld.signal_daemon")
    def test_service_form_posts_with_csrf(self, signal):
        client = Client(enforce_csrf_checks=True)
        response = client.get("/services/", {"service": "8ball"})
        token = response.cookies["csrftoken"].value
        response = client.post(
            "/nab8balld/settings",
            {"enabled": "false"},
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        from nab8balld.models import Config as EightBallConfig

        self.assertFalse(EightBallConfig.load().enabled)
        signal.assert_called_once()

    @mock.patch("nabclockd.views.subprocess.run")
    @mock.patch.object(ClockSettingsView, "get_system_tz", return_value="UTC")
    def test_timezone_failure_is_not_reported_as_success(self, timezone, run):
        run.side_effect = subprocess.CalledProcessError(1, "ln")
        with mock.patch("builtins.open", mock.mock_open()) as opened:
            with self.assertRaises(subprocess.CalledProcessError):
                ClockSettingsView().set_system_tz("Europe/Paris")
        opened.assert_not_called()

    @mock.patch("nabclockd.views.NabClockd.signal_daemon")
    @mock.patch.object(ClockSettingsView, "set_system_tz")
    def test_timezone_post_reports_failures(self, set_timezone, signal):
        response = self.client.post(
            "/nabclockd/settings", {"timezone": "not/a-timezone"}
        )
        self.assertEqual(response.status_code, 400)
        set_timezone.assert_not_called()
        set_timezone.side_effect = OSError("permission denied")
        with self.assertLogs(level="ERROR"):
            response = self.client.post(
                "/nabclockd/settings", {"timezone": "Europe/Paris"}
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["status"], "error")
        signal.assert_not_called()


class TestHomeStatus(TestCase):
    @mock.patch("nabweatherd.views.NabWeatherd.signal_daemon")
    def test_quick_weather_request_uses_csrf_and_type(self, signal):
        client = Client(enforce_csrf_checks=True)
        home = client.get("/")
        token = home.cookies["csrftoken"].value
        response = client.put(
            "/nabweatherd/settings",
            "type=tomorrow",
            content_type="application/x-www-form-urlencoded",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(
            WeatherConfig.load().next_performance_type, "tomorrow"
        )
        signal.assert_called_once()

    @mock.patch.object(NabWebLiveStatusView, "read_state")
    @mock.patch("nabweb.views.warren.request")
    def test_status_reports_state_name_and_coordinator(self, warren, state):
        rabbit = RabbitConfig.load()
        rabbit.name = "Clover"
        rabbit.warren_group = "a" * 32
        rabbit.save()
        state.return_value = "idle"
        warren.return_value = {
            "id": "rabbit-id",
            "coordinator": "rabbit-id",
            "group": rabbit.warren_group,
        }
        response = self.client.get("/home/status")
        self.assertEqual(response.json()["state"], "idle")
        self.assertEqual(response.json()["name"], "Clover")
        self.assertTrue(response.json()["coordinator"])
        self.assertEqual(response["Cache-Control"], "no-store")

    @mock.patch.object(NabWebLiveStatusView, "read_state")
    def test_status_handles_unavailable_nabd(self, state):
        state.side_effect = ConnectionRefusedError()
        response = self.client.get("/home/status")
        self.assertEqual(response.json()["state"], "offline")
        self.assertIsNone(response.json()["scheduled_time"])


class TestHomeClock(SimpleTestCase):
    def test_daily_schedule_and_override(self):
        config = ClockConfig()
        now = datetime.datetime(2026, 12, 21, 21, 0)
        self.assertEqual(scheduled_transition(config, now, "idle"), "22:00")
        self.assertEqual(
            scheduled_transition(config, now.replace(hour=23), "asleep"),
            "07:00",
        )
        self.assertIsNone(scheduled_transition(config, now, "asleep"))
        config.sleep_wakeup_override = True
        self.assertIsNone(scheduled_transition(config, now, "asleep"))

    def test_per_day_sleep_after_midnight(self):
        config = ClockConfig(settings_per_day=True)
        config.sleep_hour_monday = 0
        config.sleep_min_monday = 30
        config.wakeup_hour_monday = 8
        monday = datetime.datetime(2026, 12, 21, 23, 0)
        self.assertEqual(scheduled_transition(config, monday, "idle"), "00:30")
        tuesday = datetime.datetime(2026, 12, 22, 1, 0)
        self.assertEqual(
            scheduled_transition(config, tuesday, "asleep"), "07:00"
        )

    @mock.patch("nabweb.views.NabdConnection")
    def test_reads_and_validates_initial_nabd_packet(self, connection):
        reader = connection.return_value.__aenter__.return_value.reader
        reader.readline = mock.AsyncMock(
            return_value=b'{"type":"state","state":"recording"}\n'
        )
        self.assertEqual(
            asyncio.run(NabWebLiveStatusView().read_state()), "recording"
        )
        reader.readline.return_value = b'{"type":"state","state":"unknown"}\n'
        with self.assertRaises(ValueError):
            asyncio.run(NabWebLiveStatusView().read_state())


class TestRabbitIdentity(TestCase):
    def setUp(self):
        os_info = {
            "hostname": "old-rabbit",
            "variant": "",
            "version": "",
            "address": "",
            "network": "",
            "uptime": 0,
            "ssh": "",
        }
        patchers = [
            mock.patch.object(
                NabWebSytemInfoView, "get_os_info", return_value=os_info
            ),
            mock.patch.object(
                NabWebSytemInfoView, "get_pi_info", return_value={"model": ""}
            ),
            mock.patch.object(
                NabWebSytemInfoView,
                "query_gestalt",
                mock.AsyncMock(return_value={"status": "error"}),
            ),
            mock.patch("nabweb.views.NabWarrend.signal_daemon"),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_name_is_saved_displayed_and_can_be_cleared(self):
        response = self.client.post(
            "/system-info/", {"action": "name", "name": "  Lapin Étoile  "}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RabbitConfig.load().name, "Lapin Étoile")
        self.assertContains(self.client.get("/system-info/"), "Lapin Étoile")
        self.client.post("/system-info/", {"action": "name", "name": ""})
        self.assertEqual(RabbitConfig.load().name, "")

    def test_invalid_name_is_not_saved(self):
        response = self.client.post(
            "/system-info/", {"action": "name", "name": "x" * 65}
        )
        self.assertTrue(response.context["name_form"].errors)
        self.assertEqual(RabbitConfig.load().name, "")

    @mock.patch("nabweb.views.update_hosts_hostname")
    @mock.patch("nabweb.views.subprocess.run")
    @mock.patch("nabweb.views.socket.gethostname", return_value="old-rabbit")
    def test_hostname_change(self, gethostname, run, update_hosts):
        response = self.client.post(
            "/system-info/", {"action": "hostname", "hostname": "New-Rabbit"}
        )
        self.assertFalse(response.context["hostname_form"].errors)
        run.assert_called_once_with(
            ["hostnamectl", "set-hostname", "new-rabbit"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        update_hosts.assert_called_once_with("old-rabbit", "new-rabbit")

    @mock.patch("nabweb.views.subprocess.run")
    def test_invalid_hostname_does_not_run_command(self, run):
        for hostname in (
            "",
            "-rabbit",
            "rabbit-",
            "a.b",
            "a;reboot",
            "x" * 64,
        ):
            with self.subTest(hostname=hostname):
                response = self.client.post(
                    "/system-info/",
                    {"action": "hostname", "hostname": hostname},
                )
                self.assertTrue(response.context["hostname_form"].errors)
        run.assert_not_called()

    @mock.patch("nabweb.views.update_hosts_hostname")
    @mock.patch("nabweb.views.subprocess.run", side_effect=OSError("failed"))
    @mock.patch("nabweb.views.socket.gethostname", return_value="old-rabbit")
    def test_hostname_failure_is_reported(
        self, gethostname, run, update_hosts
    ):
        with self.assertLogs(level="ERROR"):
            response = self.client.post(
                "/system-info/",
                {"action": "hostname", "hostname": "new-rabbit"},
            )
        self.assertTrue(response.context["hostname_form"].errors)
        self.assertIsNone(response.context["settings_message"])
        update_hosts.assert_not_called()

    @mock.patch("nabweb.views.update_hosts_hostname", side_effect=OSError)
    @mock.patch("nabweb.views.subprocess.run")
    @mock.patch("nabweb.views.socket.gethostname", return_value="old-rabbit")
    def test_hosts_failure_is_reported(self, gethostname, run, update_hosts):
        with self.assertLogs(level="ERROR"):
            response = self.client.post(
                "/system-info/",
                {"action": "hostname", "hostname": "new-rabbit"},
            )
        self.assertTrue(response.context["hostname_form"].errors)
        self.assertIsNone(response.context["settings_message"])


class TestWifiNetwork(SimpleTestCase):
    @mock.patch("nabweb.views.os.popen")
    @mock.patch("nabweb.views.subprocess.run")
    def test_os_info_reads_active_ssid(self, run, popen):
        run.return_value.stdout = "no:Other network\nyes:Rabbit: Wi-Fi\\5G\n"
        popen.return_value.read.return_value = ""
        self.assertEqual(
            NabWebSytemInfoView().get_os_info()["network"],
            "Rabbit: Wi-Fi\\5G",
        )
        run.assert_called_once_with(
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

    @mock.patch("nabweb.views.subprocess.run")
    def test_disconnected_wifi(self, run):
        for output in ("", "no:Other network\n"):
            with self.subTest(output=output):
                run.return_value.stdout = output
                self.assertEqual(NabWebSytemInfoView().get_wifi_network(), "")

    @mock.patch("nabweb.views.subprocess.run")
    def test_command_failures_are_logged(self, run):
        for error in (
            FileNotFoundError("nmcli"),
            subprocess.CalledProcessError(1, "nmcli"),
            subprocess.TimeoutExpired("nmcli", 5),
        ):
            with self.subTest(error=error):
                run.side_effect = error
                with self.assertLogs(level="ERROR"):
                    self.assertEqual(
                        NabWebSytemInfoView().get_wifi_network(), ""
                    )


class TestSystemRedesign(TestCase):
    def setUp(self):
        TestRabbitIdentity.setUp(self)

    def test_updates_has_no_legacy_link(self):
        response = self.client.get("/system-info/", {"section": "updates"})
        self.assertNotContains(response, 'href="/upgrade/"')
        self.assertContains(response, 'id="start-update"')

    def test_network_displays_ssid(self):
        with mock.patch.object(
            NabWebSytemInfoView,
            "get_os_info",
            return_value={
                "hostname": "rabbit",
                "network": "Rabbit: Wi-Fi\\5G",
            },
        ):
            response = self.client.get("/system-info/", {"section": "network"})
        self.assertContains(response, "<dd>Rabbit: Wi-Fi\\5G</dd>", html=True)
        self.assertContains(
            response, "<small>Rabbit: Wi-Fi\\5G</small>", html=True
        )
        network = response.context["system_groups"][0]["items"][1]
        self.assertEqual(network[4], "Rabbit: Wi-Fi\\5G")

    def test_network_summary_is_unknown_when_ssid_unavailable(self):
        response = self.client.get("/system-info/")
        network = response.context["system_groups"][0]["items"][1]
        with translation.override("en"):
            self.assertEqual(str(network[4]), "Unknown")

    @mock.patch(
        "nabclockd.nabclockd.os.path.realpath",
        return_value="/usr/share/zoneinfo/Europe/Paris",
    )
    @mock.patch("nabclockd.nabclockd.open", side_effect=FileNotFoundError)
    def test_system_without_timezone_file(self, opened, realpath):
        response = self.client.get("/system-info/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["timezone"], "Europe/Paris")

    def test_unavailable_status_and_unknown_ssh_are_not_reported_as_off(self):
        config = LocaleConfig.load()
        config.locale = "en_US"
        config.save()
        response = self.client.get("/system-info/", {"section": "status"})
        self.assertContains(response, "Can't reach nabd")
        self.assertNotContains(response, "Not running")
        response = self.client.get("/system-info/", {"section": "network"})
        self.assertContains(response, "<dd>Unknown</dd>", html=True)

    def test_sections_and_hardware_warning(self):
        hardware = {
            "model": "2022_NFC",
            "sound_card": "tagtagtagsound",
            "sound_input": False,
            "rfid": False,
            "left_ear_status": "broken",
            "right_ear_status": "ok",
        }
        gestalt = {
            "status": "ok",
            "result": {
                "hardware": hardware,
                "uptime": 120,
                "connections": 3,
                "state": "idle",
            },
        }
        with mock.patch.object(
            NabWebSytemInfoView,
            "query_gestalt",
            mock.AsyncMock(return_value=gestalt),
        ):
            for section in (
                "rabbit",
                "network",
                "updates",
                "status",
                "power",
                "help",
            ):
                with self.subTest(section=section):
                    response = self.client.get(
                        "/system-info/", {"section": section}
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context["section"], section)
                    self.assertTrue(response.context["hardware_attention"])
            response = self.client.get("/system-info/", {"section": "status"})
            self.assertContains(response, "broken")
            self.assertContains(response, "tagtagtagsound")

    @mock.patch(
        "nabweb.views.NabWebView.notify_config_update",
        new_callable=mock.AsyncMock,
    )
    @mock.patch("nabclockd.nabclockd.NabClockd.signal_daemon")
    @mock.patch("nabweb.views.NabAirqualityd.signal_daemon")
    @mock.patch("nabweb.views.NabWeatherd.signal_daemon")
    @mock.patch.object(ClockSettingsView, "set_system_tz")
    @mock.patch.object(ClockSettingsView, "get_system_tz", return_value="UTC")
    def test_shared_settings_save(
        self,
        get_zone,
        set_zone,
        weather_signal,
        air_signal,
        clock_signal,
        notify,
    ):
        location = {
            "name": "L'Haÿ",
            "country": "FR",
            "lat": 48.8,
            "lon": 2.3,
        }
        response = self.client.post(
            "/system-info/?section=rabbit",
            {
                "action": "settings",
                "name": "Clover",
                "location": json.dumps(location),
                "timezone": "Europe/Paris",
                "locale": "en_US",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RabbitConfig.load().name, "Clover")
        self.assertEqual(WeatherConfig.load().location, location)
        self.assertEqual(LocaleConfig.load().locale, "en_US")
        set_zone.assert_called_once_with("Europe/Paris")
        weather_signal.assert_called_once()
        air_signal.assert_called_once()
        clock_signal.assert_called_once()
        notify.assert_awaited_once()

    @mock.patch.object(ClockSettingsView, "set_system_tz")
    @mock.patch.object(ClockSettingsView, "get_system_tz", return_value="UTC")
    def test_invalid_settings_do_not_change_anything(self, get_zone, set_zone):
        original = WeatherConfig.load().location
        response = self.client.post(
            "/system-info/?section=rabbit",
            {
                "action": "settings",
                "name": "Clover",
                "location": "{}",
                "timezone": "Europe/Paris",
                "locale": "en_US",
            },
        )
        self.assertTrue(response.context["settings_form"].errors)
        self.assertEqual(RabbitConfig.load().name, "")
        self.assertEqual(WeatherConfig.load().location, original)
        set_zone.assert_not_called()

    @mock.patch.object(ClockSettingsView, "set_system_tz", side_effect=OSError)
    @mock.patch.object(ClockSettingsView, "get_system_tz", return_value="UTC")
    def test_timezone_error_leaves_settings_unsaved(self, get_zone, set_zone):
        with self.assertLogs(level="ERROR"):
            response = self.client.post(
                "/system-info/?section=rabbit",
                {
                    "action": "settings",
                    "name": "Clover",
                    "location": "",
                    "timezone": "Europe/Paris",
                    "locale": "en_US",
                },
            )
        self.assertTrue(response.context["settings_form"].errors)
        self.assertEqual(RabbitConfig.load().name, "")


class TestSafePowerFallback(TestCase):
    @mock.patch("nabweb.views.subprocess.run")
    @mock.patch.object(
        NabWebShutdownView, "os_shutdown", new_callable=mock.AsyncMock
    )
    def test_fallback_only_for_definite_connection_refusal(
        self, shutdown, run
    ):
        shutdown.return_value = {"status": "unavailable"}
        response = self.client.post("/system-info/shutdown/reboot")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["direct"])
        self.assertEqual(
            run.call_args.args[0], ["/bin/systemctl", "--no-block", "reboot"]
        )
        run.reset_mock()
        shutdown.return_value = {"status": "error", "message": "Timed out"}
        response = self.client.post("/system-info/shutdown/shutdown")
        self.assertEqual(response.status_code, 503)
        run.assert_not_called()
        response = self.client.post("/system-info/shutdown/invalid")
        self.assertEqual(response.status_code, 400)
        run.assert_not_called()

    @mock.patch("nabweb.views.NabdConnection")
    def test_refusal_after_connection_does_not_trigger_fallback(
        self, connection
    ):
        connection.return_value.__aenter__ = mock.AsyncMock()
        connection.return_value.__aexit__ = mock.AsyncMock()
        view = NabWebShutdownView()
        with mock.patch.object(
            view,
            "_do_os_shutdown",
            mock.AsyncMock(side_effect=ConnectionRefusedError),
        ), self.assertLogs(level="ERROR"):
            result = asyncio.run(view.os_shutdown("reboot"))
        self.assertEqual(result["status"], "error")

    @mock.patch("nabweb.views.NabdConnection")
    def test_connection_refusal_allows_direct_fallback(self, connection):
        connection.return_value.__aenter__ = mock.AsyncMock(
            side_effect=ConnectionRefusedError
        )
        result = asyncio.run(NabWebShutdownView().os_shutdown("reboot"))
        self.assertEqual(result["status"], "unavailable")


class TestHostsHostname(SimpleTestCase):
    def test_only_local_hostname_is_replaced(self):
        hosts = (
            "127.0.0.1 localhost\n"
            "127.0.1.1 Old-Rabbit alias # Old-Rabbit\n"
            "192.0.2.1 old-rabbit\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "hosts")
            with open(path, "w", encoding="utf-8") as hosts_file:
                hosts_file.write(hosts)
            update_hosts_hostname("old-rabbit", "new-rabbit", path)
            with open(path, encoding="utf-8") as hosts_file:
                self.assertEqual(
                    hosts_file.read(),
                    "127.0.0.1 localhost\n"
                    "127.0.1.1 new-rabbit alias # Old-Rabbit\n"
                    "192.0.2.1 old-rabbit\n",
                )

    def test_failed_replace_preserves_hosts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "hosts")
            with open(path, "w", encoding="utf-8") as hosts_file:
                hosts_file.write("127.0.1.1 old-rabbit\n")
            with mock.patch("nabweb.views.os.replace", side_effect=OSError):
                with self.assertRaises(OSError):
                    update_hosts_hostname("old-rabbit", "new-rabbit", path)
            with open(path, encoding="utf-8") as hosts_file:
                self.assertEqual(hosts_file.read(), "127.0.1.1 old-rabbit\n")
            self.assertEqual(os.listdir(directory), ["hosts"])

    def test_localhost_alias_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "hosts")
            with open(path, "w", encoding="utf-8") as hosts_file:
                hosts_file.write("127.0.0.1 localhost\n")
            update_hosts_hostname("localhost", "new-rabbit", path)
            with open(path, encoding="utf-8") as hosts_file:
                self.assertEqual(
                    hosts_file.read(), "127.0.0.1 localhost new-rabbit\n"
                )


class TestNabdClientBase(TestCase):
    async def mock_nabd_service_handler(self, reader, writer):
        self.service_writer = writer
        if hasattr(self, "state_packet"):
            writer.write(self.state_packet)
        else:
            writer.write(b'{"type":"state","state":"idle"}\r\n')
        await writer.drain()
        while not reader.at_eof():
            line = await reader.readline()
            if line != b"":
                packet = json.loads(line.decode("utf8"))
                if packet["type"] == "gestalt" and hasattr(
                    self, "gestalt_answer"
                ):
                    response_packet = self.gestalt_answer.copy()
                    if "request_id" in packet:
                        response_packet["request_id"] = packet["request_id"]
                    response_json = json.JSONEncoder().encode(response_packet)
                    response_json += "\r\n"
                    writer.write(response_json.encode("utf8"))
                    self.gestalt_answered += 1
                elif hasattr(self, "packet_handler"):
                    self.packet_handler(packet, writer)

    def mock_nabd_thread_entry_point(self, kwargs):
        self.mock_nabd_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.mock_nabd_loop)
        server_task = self.mock_nabd_loop.create_task(
            asyncio.start_server(
                self.mock_nabd_service_handler,
                "localhost",
                nabservice.NabService.PORT_NUMBER,
            )
        )
        try:
            self.mock_nabd_loop.run_forever()
        finally:
            server = server_task.result()
            server.close()
            if self.service_writer:
                self.service_writer.close()
            self.mock_nabd_loop.close()

    def setUp(self):
        self.service_writer = None
        self.mock_nabd_loop = None
        self.mock_nabd_thread = threading.Thread(
            target=self.mock_nabd_thread_entry_point, args=[self]
        )
        self.mock_nabd_thread.start()
        time.sleep(1)

    def tearDown(self):
        self.mock_nabd_loop.call_soon_threadsafe(
            lambda: self.mock_nabd_loop.stop()
        )
        self.mock_nabd_thread.join(3)


class TestRfidView(TestNabdClientBase):
    def test_get_rfid_unsupported(self):
        self.gestalt_answer = {"type": "response", "hardware": {"rfid": False}}
        self.gestalt_answered = 0
        c = Client()
        response = c.get("/rfid/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.gestalt_answered, 1)
        self.assertEqual(response.templates[0].name, "nabweb/rfid/index.html")
        self.assertTrue("rfid_services" in response.context)
        rfid_services = response.context["rfid_services"]
        for item in rfid_services:
            self.assertTrue("app" in item)
            self.assertTrue("name" in item)
        self.assertTrue("rfid_support" in response.context)
        self.assertEqual(response.context["rfid_support"]["status"], "ok")
        self.assertEqual(response.context["rfid_support"]["available"], False)

    def test_get_rfid_supported(self):
        self.gestalt_answer = {"type": "response", "hardware": {"rfid": True}}
        self.gestalt_answered = 0
        c = Client()
        response = c.get("/rfid/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.gestalt_answered, 1)
        self.assertEqual(response.templates[0].name, "nabweb/rfid/index.html")
        self.assertTrue("rfid_services" in response.context)
        rfid_services = response.context["rfid_services"]
        for item in rfid_services:
            self.assertTrue("app" in item)
            self.assertTrue("name" in item)
        self.assertTrue("rfid_support" in response.context)
        self.assertEqual(response.context["rfid_support"]["status"], "ok")
        self.assertEqual(response.context["rfid_support"]["available"], True)


class TestRfidReadView(TestNabdClientBase):
    def read_timeout_handler(self, packet, writer):
        self.packets.append(packet)
        response_packet = None
        if packet["type"] == "mode":
            response_packet = {"type": "response"}
            if "request_id" in packet:
                response_packet["request_id"] = packet["request_id"]
        elif packet["type"] == "command":
            response_packet = {"type": "response"}
            if "request_id" in packet:
                response_packet["request_id"] = packet["request_id"]
        if response_packet:
            response_json = json.JSONEncoder().encode(response_packet)
            response_json += "\r\n"
            writer.write(response_json.encode("utf8"))

    def test_read_timeout(self):
        self.packet_handler = self.read_timeout_handler
        self.packets = []
        c = Client()
        response = c.post("/rfid/read")
        self.assertEqual(response.status_code, 200)
        print(self.packets)
        self.assertEqual(len(self.packets), 2)
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "timeout")

    def read_rfid_handler(self, packet, writer):
        self.packets.append(packet)
        response_packet = None
        if packet["type"] == "mode":
            response_packet = {"type": "response"}
            if "request_id" in packet:
                response_packet["request_id"] = packet["request_id"]
        elif packet["type"] == "command":
            response_packet = {"type": "response"}
            if "request_id" in packet:
                response_packet["request_id"] = packet["request_id"]
        if response_packet:
            response_json = json.JSONEncoder().encode(response_packet)
            response_json += "\r\n"
            writer.write(response_json.encode("utf8"))
        if packet["type"] == "command":
            event_json = json.JSONEncoder().encode(self.rfid_event)
            event_json += "\r\n"
            writer.write(event_json.encode("utf8"))

    def test_read_clear(self):
        self.packet_handler = self.read_rfid_handler
        self.rfid_event = {
            "type": "rfid_event",
            "event": "detected",
            "tech": "st25tb",
            "uid": "d0:02:18:01:02:03:04:05",
            "support": "empty",
        }
        self.packets = []
        c = Client()
        response = c.post("/rfid/read")
        self.assertEqual(response.status_code, 200)
        print(self.packets)
        self.assertEqual(len(self.packets), 2)
        self.assertEqual(self.packets[0]["type"], "mode")
        self.assertEqual(self.packets[1]["type"], "command")
        self.assertTrue("sequence" in self.packets[1])
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "ok")
        self.assertTrue("event" in json_response)
        self.assertTrue("support" in json_response["event"])
        self.assertEqual(json_response["event"]["support"], "empty")

    def test_read_formatted(self):
        self.packet_handler = self.read_rfid_handler
        self.rfid_event = {
            "type": "rfid_event",
            "event": "detected",
            "tech": "st25tb",
            "uid": "d0:02:18:01:02:03:04:05",
            "app": "nabtaichid",
            "picture": 8,
            "data": "",
            "support": "formatted",
        }
        self.packets = []
        c = Client()
        response = c.post("/rfid/read")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.packets), 2)
        self.assertEqual(self.packets[0]["type"], "mode")
        self.assertEqual(self.packets[1]["type"], "command")
        self.assertTrue("sequence" in self.packets[1])
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "ok")
        self.assertTrue("event" in json_response)
        self.assertTrue("support" in json_response["event"])
        self.assertEqual(json_response["event"]["support"], "formatted")
        self.assertTrue("app" in json_response["event"])
        self.assertEqual(json_response["event"]["app"], "nabtaichid")
        self.assertTrue("picture" in json_response["event"])
        self.assertEqual(json_response["event"]["picture"], 8)


class TestRfidWriteView(TestNabdClientBase):
    def write_rfid_handler(self, packet, writer):
        self.packets.append(packet)
        response_packet = None
        if packet["type"] == "rfid_write":
            response_packet = self.write_response
            if "request_id" in packet:
                response_packet["request_id"] = packet["request_id"]
        if response_packet:
            response_json = json.JSONEncoder().encode(response_packet)
            response_json += "\r\n"
            writer.write(response_json.encode("utf8"))

    def test_write_ok(self):
        self.packet_handler = self.write_rfid_handler
        self.write_response = {"type": "response", "status": "ok"}
        self.packets = []
        c = Client()
        response = c.post(
            "/rfid/write",
            {
                "tech": "st25tb",
                "uid": "d0:02:18:01:02:03:04:05",
                "app": "nabweatherd",
                "picture": 8,
                "data": "\x02",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.packets), 1)
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "ok")
        self.assertTrue("rfid" in json_response)
        self.assertTrue("uid" in json_response["rfid"])
        self.assertEqual(
            json_response["rfid"]["uid"], "d0:02:18:01:02:03:04:05"
        )

    def test_write_missing_uid(self):
        self.packet_handler = self.write_rfid_handler
        self.write_response = {"type": "response", "status": "ok"}
        self.packets = []
        c = Client()
        response = c.post(
            "/rfid/write", {"app": "nabweatherd", "picture": 8, "data": "\x02"}
        )
        self.assertEqual(response.status_code, 400)

    def test_write_timeout(self):
        self.packet_handler = self.write_rfid_handler
        self.write_response = {"type": "response", "status": "timeout"}
        self.packets = []
        c = Client()
        response = c.post(
            "/rfid/write",
            {
                "tech": "st25tb",
                "uid": "d0:02:18:01:02:03:04:05",
                "app": "nabweatherd",
                "picture": 8,
                "data": "\x02",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.packets), 1)
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "timeout")


class TestShutdownView(TestNabdClientBase):
    def shutdown_view_handler(self, packet, writer):
        self.packets.append(packet)
        response_packet = None
        if packet["type"] == "shutdown":
            response_packet = self.write_response
            if "request_id" in packet:
                response_packet["request_id"] = packet["request_id"]
        if response_packet:
            response_json = json.JSONEncoder().encode(response_packet)
            response_json += "\r\n"
            writer.write(response_json.encode("utf8"))

    def test_post_reboot_action(self):
        self.packet_handler = self.shutdown_view_handler
        self.write_response = {"type": "response", "status": "ok"}
        self.packets = []
        c = Client()
        response = c.post(
            "/system-info/shutdown/reboot",
            {"mode": "reboot"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.packets), 1)
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "ok")

    def test_post_shutdown_action(self):
        self.packet_handler = self.shutdown_view_handler
        self.write_response = {"type": "response", "status": "ok"}
        self.packets = []
        c = Client()
        response = c.post(
            "/system-info/shutdown/shutdown",
            {"mode": "shutdown"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.packets), 1)
        self.assertTrue(isinstance(response, JsonResponse))
        json_response = json.loads(response.content.decode("utf8"))
        self.assertTrue("status" in json_response)
        self.assertEqual(json_response["status"], "ok")


class TestRfidTagList(TestCase):
    """The NFC page's list of tags, filled by the write view."""

    UID = "d0:02:1a:35:03:94:1d:bf"
    KAROTZ = {"app": 0, "type": "flat", "pict": 0, "color": "dark_red"}

    def read(self, event):
        result = {"status": "ok", "event": event}
        with mock.patch.object(
            NabWebRfidReadView, "read_tag", mock.AsyncMock(return_value=result)
        ):
            return Client().post("/rfid/read")

    def write(self, status="ok", data="\x02", karotz=None, name=None):
        result = {"status": status}
        post = {
            "tech": "st25tb",
            "uid": self.UID,
            "picture": "60",
            "app": "nabweatherd",
            "data": data,
        }
        if karotz is not None:
            post["karotz"] = karotz
        if name is not None:
            post["name"] = name
        with mock.patch.object(
            NabWebRfidWriteView,
            "write_tag",
            mock.AsyncMock(return_value=result),
        ):
            return Client().post("/rfid/write", post)

    def test_nfc_alias(self):
        for url in ("/rfid/", "/nfc/"):
            response = Client().get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.templates[0].name, "nabweb/rfid/index.html"
            )
            self.assertIn("tags", response.context)

    def test_setup_preset_and_saved_tag_detail(self):
        Tag.objects.create(uid=self.UID, tech="st25tb", name="Bordeaux")
        response = Client().get("/rfid/", {"tag": self.UID})
        self.assertEqual(response.context["selected_tag"]["uid"], self.UID)
        self.assertContains(response, 'value="Bordeaux"')
        response = Client().get("/rfid/", {"app": "nabradio"})
        self.assertTrue(response.context["setup"])
        self.assertEqual(response.context["preset_app"], "nabradio")
        response = Client().get("/rfid/", {"app": "invalid"})
        self.assertEqual(response.context["preset_app"], "")

    def test_read_records_nothing(self):
        response = self.read(
            {
                "type": "rfid_event",
                "tech": "st25tb",
                "uid": self.UID,
                "event": "detected",
                "support": "empty",
                "tag_info": {"karotz": self.KAROTZ},
            }
        )
        self.assertEqual(response.json()["status"], "ok")
        self.assertFalse(Tag.objects.exists())

    def test_write_records_tag(self):
        self.write(karotz=json.dumps(self.KAROTZ))
        tag = Tag.objects.get(uid=self.UID)
        self.assertEqual(tag.tech, "st25tb")
        self.assertEqual(tag.picture, 60)
        self.assertEqual(tag.app, "nabweatherd")
        self.assertEqual(bytes(tag.data), b"\x02")
        self.assertEqual(tag.karotz, self.KAROTZ)
        self.assertIsNotNone(tag.written_at)
        tags = NabWebRfidView.get_tags(
            [{"app": "nabweatherd", "name": "Weather"}]
        )
        self.assertEqual(tags[0]["app"], "Weather")
        # Described by its Karotz type and color.
        self.assertEqual(tags[0]["description"], "Flatnanoz bordeaux")

    def test_selected_picture_and_unknown_application_are_preserved(self):
        Tag.objects.create(
            uid=self.UID,
            tech="st25tb",
            picture=32,
            karotz=self.KAROTZ,
            app="nabblockly",
        )
        with translation.override("en"):
            tag = NabWebRfidView.get_tags([])[0]
        self.assertEqual(tag["picture_name"], "NFC Tag Red")
        self.assertEqual(tag["description"], "Flatnanoz bordeaux")
        self.assertEqual(tag["app"], "nabblockly")

    def test_name_is_recorded_only_after_successful_write(self):
        Tag.objects.create(uid=self.UID, tech="st25tb", name="Old")
        self.write(status="timeout", name="New")
        self.assertEqual(Tag.objects.get(uid=self.UID).name, "Old")
        response = self.write(name="  New  ")
        self.assertTrue(response.json()["recorded"])
        self.assertEqual(Tag.objects.get(uid=self.UID).name, "New")
        self.write()
        self.assertEqual(Tag.objects.get(uid=self.UID).name, "New")

    @mock.patch(
        "nabweb.views.Tag.objects.update_or_create", side_effect=OSError
    )
    def test_successful_write_reports_list_failure(self, update):
        with self.assertLogs(level="ERROR"):
            response = self.write(name="New")
        self.assertEqual(response.json()["status"], "ok")
        self.assertFalse(response.json()["recorded"])

    def test_write_ignores_bad_karotz_value(self):
        self.write(karotz='{"type": "flat"}')
        self.assertIsNone(Tag.objects.get(uid=self.UID).karotz)
        self.write(karotz="not json")
        self.assertIsNone(Tag.objects.get(uid=self.UID).karotz)

    def test_write_records_nul_data(self):
        # nabsurprised writes "\x03\x00": PostgreSQL refuses NUL in text.
        self.write(data="\x03\x00")
        self.assertEqual(
            bytes(Tag.objects.get(uid=self.UID).data), b"\x03\x00"
        )

    def test_failed_write_records_nothing(self):
        self.write(status="timeout")
        self.assertFalse(Tag.objects.exists())
        self.write(status="canceled")
        self.assertFalse(Tag.objects.exists())

    def reset(self, result):
        with mock.patch.object(
            NabWebRfidResetView,
            "reset_tag",
            mock.AsyncMock(return_value=result),
        ):
            return Client().post(f"/rfid/tags/{self.UID}/reset")

    def test_reset_forgets_tag(self):
        Tag.objects.create(uid=self.UID, tech="st25tb")
        response = self.reset({"status": "ok"})
        self.assertEqual(response.json()["status"], "ok")
        self.assertFalse(Tag.objects.exists())

    def test_failed_reset_keeps_tag(self):
        Tag.objects.create(uid=self.UID, tech="st25tb")
        for status in (
            "timeout",
            "canceled",
            "uncertain",
            "other-tag",
            "error",
        ):
            response = self.reset({"status": status})
            self.assertEqual(response.json()["status"], status)
            self.assertTrue(Tag.objects.exists())

    def test_reset_tag_lifted_too_early(self):
        # Read, then lifted before nabd could erase it.
        event = {"type": "rfid_event", "uid": self.UID, "tech": "st25tb"}
        idle = {"type": "state", "state": "idle"}
        view = NabWebRfidResetView()
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        with mock.patch(
            "nabweb.views.check_is_idle_state",
            mock.AsyncMock(return_value=(True, None)),
        ), mock.patch(
            "nabweb.views.read_tag_event", mock.AsyncMock(return_value=event)
        ), mock.patch(
            "nabweb.views.wait_for_packet", mock.AsyncMock(return_value=idle)
        ), mock.patch(
            "nabweb.views.rfid_write",
            mock.AsyncMock(return_value={"status": "timeout"}),
        ):
            result = asyncio.run(
                view._do_reset_tag(mock.Mock(), writer, self.UID, 1.0)
            )
        self.assertEqual(result["status"], "removed")

    def test_reset_unknown_tag(self):
        self.assertEqual(self.reset({"status": "ok"}).status_code, 404)

    def test_cancel(self):
        rfid_cancel.clear()
        response = Client().post("/rfid/cancel")
        self.assertEqual(response.json()["status"], "ok")
        self.assertTrue(rfid_cancel.is_set())
        rfid_cancel.clear()

    def test_tags_fragment(self):
        Tag.objects.create(uid=self.UID, tech="st25tb", name="Bordeaux")
        response = Client().get("/rfid/tags")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.templates[0].name, "nabweb/rfid/_tags.html")
        self.assertContains(response, self.UID)
        self.assertContains(response, 'value="Bordeaux"')

    def test_rename_and_forget(self):
        Tag.objects.create(uid=self.UID, tech="st25tb")
        url = f"/rfid/tags/{self.UID}"
        response = Client().post(url, {"name": "  Bordeaux flat  "})
        self.assertEqual(
            response.json(), {"status": "ok", "name": "Bordeaux flat"}
        )
        self.assertEqual(Tag.objects.get(uid=self.UID).name, "Bordeaux flat")
        response = Client().delete(url)
        self.assertEqual(response.json()["status"], "ok")
        self.assertFalse(Tag.objects.exists())
        self.assertEqual(Client().delete(url).status_code, 404)
        self.assertEqual(Client().post(url, {"name": "x"}).status_code, 404)


class TestWaitForPacket(TestCase):
    def stream(self, *lines):
        reader = asyncio.StreamReader()
        for line in lines:
            reader.feed_data(line)
        return reader

    def test_matching_packet(self):
        async def run():
            reader = self.stream(
                b'{"type":"state","state":"idle"}\r\n',
                b'{"type":"response","request_id":"x","status":"ok"}\r\n',
            )
            return await wait_for_packet(reader, 1.0, is_response("x"))

        rfid_cancel.clear()
        self.assertEqual(asyncio.run(run())["status"], "ok")

    def test_timeout(self):
        async def run():
            return await wait_for_packet(self.stream(), 0.2, is_response("x"))

        rfid_cancel.clear()
        self.assertIsNone(asyncio.run(run()))

    def test_rfid_write_before_leaving_interactive(self):
        # The write must reach nabd's queue before nabd, back to idle,
        # starts a message another service queued.
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        packet = {"type": "rfid_write", "request_id": "clear"}

        async def run():
            reader = self.stream(
                b'{"type":"response","request_id":"idle","status":"ok"}\r\n',
                b'{"type":"response","request_id":"clear","status":"ok"}\r\n',
            )
            return await rfid_write(
                reader, writer, packet, 1.0, leave_interactive=True
            )

        rfid_cancel.clear()
        self.assertEqual(asyncio.run(run()), {"status": "ok"})
        sent = [json.loads(c.args[0]) for c in writer.write.call_args_list]
        self.assertEqual(sent[0]["type"], "rfid_write")
        self.assertEqual(sent[1], {**sent[1], "type": "mode", "mode": "idle"})

    def test_write_completed_during_cancellation_is_reported_as_success(self):
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        with mock.patch(
            "nabweb.views.wait_for_packet",
            mock.AsyncMock(side_effect=[RfidCanceled(), {"status": "ok"}]),
        ):
            result = asyncio.run(
                rfid_write(mock.Mock(), writer, {"request_id": "write"}, 1.0)
            )
        self.assertEqual(result["status"], "ok")

    def test_unconfirmed_write_cancellation_is_uncertain(self):
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        with mock.patch(
            "nabweb.views.wait_for_packet",
            mock.AsyncMock(side_effect=[RfidCanceled(), None]),
        ):
            result = asyncio.run(
                rfid_write(mock.Mock(), writer, {"request_id": "write"}, 1.0)
            )
        self.assertEqual(result["status"], "uncertain")

    def test_write_timeout_after_confirmed_cancellation(self):
        writer = mock.Mock()
        writer.drain = mock.AsyncMock()
        with mock.patch(
            "nabweb.views.wait_for_packet",
            mock.AsyncMock(side_effect=[None, {"status": "canceled"}]),
        ):
            result = asyncio.run(
                rfid_write(mock.Mock(), writer, {"request_id": "write"}, 1.0)
            )
        self.assertEqual(result["status"], "timeout")

    def test_canceled(self):
        async def run():
            return await wait_for_packet(self.stream(), 10.0, is_response("x"))

        rfid_cancel.set()
        try:
            with self.assertRaises(RfidCanceled):
                asyncio.run(run())
        finally:
            rfid_cancel.clear()
