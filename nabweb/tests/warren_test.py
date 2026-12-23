import asyncio
from unittest import mock

from django.test import TestCase, TransactionTestCase

from nabwarrend.nabwarrend import load_config
from nabweb.models import RabbitConfig


class TestWarrenView(TestCase):
    def setUp(self):
        signal = mock.patch("nabweb.views.NabWarrend.signal_daemon")
        status = mock.patch(
            "nabweb.views.warren.request",
            new_callable=mock.AsyncMock,
            return_value={
                "status": "ok",
                "id": "1" * 32,
                "name": "Rabbit",
                "group": "",
                "coordinator": "",
                "peers": [{"id": "2" * 32, "name": "Friend", "group": ""}],
            },
        )
        self.signal = signal.start()
        status.start()
        self.addCleanup(signal.stop)
        self.addCleanup(status.stop)

    def test_create_join_leave_and_display(self):
        config = RabbitConfig.load()
        config.name = "Rabbit"
        config.save()
        self.assertContains(self.client.get("/warren/"), "Friend")
        self.client.post("/warren/", {"action": "create"})
        self.assertEqual(len(RabbitConfig.load().warren_group), 32)
        self.client.post("/warren/", {"action": "leave"})
        self.assertEqual(RabbitConfig.load().warren_group, "")
        self.client.post("/warren/", {"action": "join", "group": "A" * 32})
        self.assertEqual(RabbitConfig.load().warren_group, "a" * 32)
        self.assertEqual(self.signal.call_count, 3)

    def test_no_name_cannot_join_and_invalid_code_is_rejected(self):
        response = self.client.post("/warren/", {"action": "create"})
        self.assertEqual(response.status_code, 400)
        config = RabbitConfig.load()
        config.name = "Rabbit"
        config.save()
        response = self.client.post(
            "/warren/", {"action": "join", "group": "not-a-code"}
        )
        self.assertTrue(response.context["group_form"].errors)
        self.assertEqual(RabbitConfig.load().warren_group, "")


class TestWarrenIdentity(TransactionTestCase):
    @mock.patch("nabwarrend.nabwarrend.device_identity", return_value="a" * 32)
    def test_identity_is_persisted_only_when_named(self, device_identity):
        config = RabbitConfig.load()
        self.assertEqual(asyncio.run(load_config()), ("", "", ""))
        config.refresh_from_db()
        self.assertEqual(config.warren_id, "")
        config.name = "Rabbit"
        config.save(update_fields=["name"])
        self.assertEqual(asyncio.run(load_config()), ("Rabbit", "a" * 32, ""))
        config.refresh_from_db()
        self.assertEqual(len(config.warren_id), 32)
        stored_id = config.warren_id
        asyncio.run(load_config())
        config.refresh_from_db()
        self.assertEqual(config.warren_id, stored_id)
        self.assertEqual(device_identity.call_count, 2)
