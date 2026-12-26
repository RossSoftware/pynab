import datetime
import itertools
from unittest import mock

from dateutil.tz import tzutc
from django.test import Client, TestCase
from mastodon import (  # type: ignore
    MastodonNetworkError,
    MastodonUnauthorizedError,
)

from nabmastodond.models import Config


def mock_mastodon():
    """
    Patch Mastodon in the views, so that tests need no network: each
    create_app call returns new credentials.
    """
    patcher = mock.patch("nabmastodond.views.Mastodon")
    mastodon = patcher.start()
    counter = itertools.count(1)

    def create_app(*args, **kwargs):
        n = next(counter)
        return (f"client_id_{n}", f"client_secret_{n}")

    mastodon.create_app.side_effect = create_app
    mastodon.return_value.auth_request_url.return_value = (
        "https://mastodon.social/oauth/authorize"
    )
    return patcher, mastodon


class TestView(TestCase):
    def setUp(self):
        Config.load()
        signal = mock.patch("nabmastodond.views.NabMastodond.signal_daemon")
        signal.start()
        self.addCleanup(signal.stop)

    def test_oauth_callback_returns_to_mastodon_settings(self):
        response = self.client.get("/nabmastodond/oauthcb")
        self.assertEqual(response["Location"], "/services/?service=mastodon")

    def test_get_settings(self):
        c = Client()
        response = c.get("/nabmastodond/settings")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabmastodond/settings.html"
        )
        self.assertTrue("config" in response.context)
        config = Config.load()
        self.assertEqual(response.context["config"], config)
        self.assertEqual(config.client_id, None)
        self.assertEqual(config.client_secret, None)
        self.assertEqual(config.redirect_uri, None)
        self.assertEqual(config.access_token, None)
        self.assertEqual(config.username, None)
        self.assertEqual(config.display_name, None)
        self.assertEqual(config.avatar, None)
        self.assertEqual(config.spouse_handle, None)
        self.assertEqual(config.spouse_pairing_state, None)
        self.assertEqual(config.spouse_pairing_date, None)
        self.assertEqual(config.spouse_left_ear_position, None)
        self.assertEqual(config.spouse_right_ear_position, None)
        self.assertEqual(config.last_processed_status_id, None)
        self.assertEqual(config.last_processed_status_date, None)

    def test_post_connect(self):
        patcher, _ = mock_mastodon()
        self.addCleanup(patcher.stop)
        c = Client()
        config = Config.load()
        config.client_id = "test_client_id"
        config.client_secret = "test_client_secret"
        config.save()

        response = c.post(
            "/nabmastodond/connect",
            {
                "location": "http://192.168.0.42/",
                "instance": "mastodon.social",
            },
        )
        self.assertEqual(response.status_code, 200)
        response_json = response.json()
        self.assertTrue("status" in response_json)
        self.assertTrue("request_url" in response_json)
        config = Config.load()
        self.assertEqual(config.instance, "mastodon.social")
        self.assertNotEqual(config.client_id, "test_client_id")
        self.assertNotEqual(config.client_secret, "test_client_secret")
        self.assertEqual(
            config.redirect_uri, "http://192.168.0.42/nabmastodond/oauthcb"
        )
        ms1_client_id = config.client_id
        ms1_client_secret = config.client_secret

        response = c.post(
            "/nabmastodond/connect",
            {
                "location": "http://192.168.0.42/",
                "instance": "mastodon.social",
            },
        )
        response_json = response.json()
        self.assertTrue("status" in response_json)
        self.assertTrue("request_url" in response_json)
        config = Config.load()
        self.assertEqual(config.instance, "mastodon.social")
        self.assertEqual(config.client_id, ms1_client_id)
        self.assertEqual(config.client_secret, ms1_client_secret)
        self.assertEqual(
            config.redirect_uri, "http://192.168.0.42/nabmastodond/oauthcb"
        )

        response = c.post(
            "/nabmastodond/connect",
            {"location": "http://10.10.10.42/", "instance": "mastodon.social"},
        )
        response_json = response.json()
        self.assertTrue("status" in response_json)
        self.assertTrue("request_url" in response_json)
        config = Config.load()
        self.assertEqual(config.instance, "mastodon.social")
        self.assertNotEqual(config.client_id, ms1_client_id)
        self.assertNotEqual(config.client_secret, ms1_client_secret)
        self.assertEqual(
            config.redirect_uri, "http://10.10.10.42/nabmastodond/oauthcb"
        )
        ms2_client_id = config.client_id
        ms2_client_secret = config.client_secret

        response = c.post(
            "/nabmastodond/connect",
            {"location": "http://10.10.10.42/", "instance": "mamot.fr"},
        )
        response_json = response.json()
        self.assertTrue("status" in response_json)
        self.assertTrue("request_url" in response_json)
        config = Config.load()
        self.assertNotEqual(config.client_id, ms2_client_id)
        self.assertNotEqual(config.client_secret, ms2_client_secret)
        self.assertEqual(
            config.redirect_uri, "http://10.10.10.42/nabmastodond/oauthcb"
        )

    def test_post_connect_error(self):
        patcher, mastodon = mock_mastodon()
        self.addCleanup(patcher.stop)
        mastodon.create_app.side_effect = MastodonNetworkError(
            'Could not complete request: "unreachable"'
        )
        c = Client()
        response = c.post(
            "/nabmastodond/connect",
            {"location": "http://192.168.0.42/", "instance": "mamot.fr"},
        )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response["Content-Type"], "application/json")
        response_json = response.json()
        self.assertEqual(response_json["status"], "error")
        self.assertEqual(response_json["code"], "MastodonError")
        self.assertEqual(
            response_json["message"],
            'Could not complete request: "unreachable"',
        )

    def test_get_login_not_connected(self):
        c = Client()
        response = c.get("/nabmastodond/login")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(), {"status": "error", "result": "not_found"}
        )

    def test_get_login_errors(self):
        patcher, mastodon = mock_mastodon()
        self.addCleanup(patcher.stop)
        config = Config.load()
        config.client_id = "test_client_id"
        config.client_secret = "test_client_secret"
        config.instance = "mastodon.social"
        config.access_token = "test_access_token"
        config.save()
        verify = mastodon.return_value.account_verify_credentials
        c = Client()

        verify.side_effect = MastodonNetworkError("unreachable")
        response = c.get("/nabmastodond/login")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.json(), {"status": "error", "message": "unreachable"}
        )

        verify.side_effect = MastodonUnauthorizedError("revoked")
        with mock.patch(
            "nabmastodond.views.NabMastodond.signal_daemon"
        ) as signal_daemon:
            response = c.get("/nabmastodond/login")
        signal_daemon.assert_called_once()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json(),
            {
                "status": "error",
                "result": "unauthorized",
                "message": "revoked",
            },
        )
        self.assertIsNone(Config.load().access_token)

    def test_delete_connect(self):
        c = Client()
        config = Config.load()
        config.client_id = "test_client_id"
        config.client_secret = "test_client_secret"
        config.redirect_uri = "test_redirect_uri"
        config.access_token = "test_access_token"
        config.username = "test_username"
        config.display_name = "test_display_name"
        config.avatar = "test_avatar"
        config.spouse_handle = "test_spouse_handle"
        config.spouse_pairing_state = "spouse_pairing_state"
        config.spouse_pairing_date = datetime.datetime(
            2018, 11, 11, 11, 11, 11, tzinfo=tzutc()
        )
        config.spouse_left_ear_position = 3
        config.spouse_right_ear_position = 5
        config.last_processed_status_id = 42
        config.last_processed_status_date = datetime.datetime(
            2018, 11, 11, 11, 11, 0, tzinfo=tzutc()
        )
        config.save()
        response = c.delete("/nabmastodond/connect")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabmastodond/settings.html"
        )
        self.assertTrue("config" in response.context)
        config = Config.load()
        self.assertEqual(response.context["config"], config)
        self.assertEqual(config.client_id, "test_client_id")
        self.assertEqual(config.client_secret, "test_client_secret")
        self.assertEqual(config.redirect_uri, "test_redirect_uri")
        self.assertEqual(config.access_token, None)
        self.assertEqual(config.username, None)
        self.assertEqual(config.display_name, None)
        self.assertEqual(config.avatar, None)
        self.assertEqual(config.spouse_handle, None)
        self.assertEqual(config.spouse_pairing_state, None)
        self.assertEqual(config.spouse_pairing_date, None)
        self.assertEqual(config.spouse_left_ear_position, None)
        self.assertEqual(config.spouse_right_ear_position, None)
        self.assertEqual(config.last_processed_status_id, None)
        self.assertEqual(config.last_processed_status_date, None)
