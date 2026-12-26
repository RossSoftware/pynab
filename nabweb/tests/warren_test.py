import asyncio
from unittest import mock

from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from nabd.i18n import Config as LocaleConfig
from nabwarrend.nabwarrend import load_config, remember_members
from nabweb.models import RabbitConfig, WarrenMember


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
        self.status = status.start()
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

    def test_away_member_can_be_removed_but_nearby_member_cannot(self):
        config = RabbitConfig.load()
        config.name = "Rabbit"
        config.warren_group = "a" * 32
        config.save()
        WarrenMember.objects.create(
            identity="3" * 32,
            name="Away",
            group=config.warren_group,
            last_seen=timezone.now(),
        )
        self.assertContains(self.client.get("/warren/"), "Away")
        response = self.client.post(
            "/warren/", {"action": "forget", "identity": "2" * 32}
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/warren/", {"action": "forget", "identity": "3" * 32}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            WarrenMember.objects.filter(identity="3" * 32).exists()
        )

    def test_nearby_warren_can_be_joined(self):
        locale = LocaleConfig.load()
        locale.locale = "en_US"
        locale.save()
        config = RabbitConfig.load()
        config.name = "Rabbit"
        config.save()
        self.status.return_value["peers"][0]["group"] = "b" * 32
        self.assertContains(self.client.get("/warren/"), "Join them")
        self.client.post("/warren/", {"action": "join", "group": "b" * 32})
        self.assertEqual(RabbitConfig.load().warren_group, "b" * 32)

    def test_leaving_forgets_previous_members(self):
        config = RabbitConfig.load()
        config.name = "Rabbit"
        config.warren_group = "a" * 32
        config.save()
        WarrenMember.objects.create(
            identity="3" * 32,
            name="Away",
            group=config.warren_group,
            last_seen=timezone.now(),
        )
        self.client.post("/warren/", {"action": "leave"})
        self.assertFalse(WarrenMember.objects.exists())


class TestWarrenIdentity(TransactionTestCase):
    def test_sightings_are_persisted_and_other_groups_removed(self):
        config = RabbitConfig.load()
        config.warren_group = "a" * 32
        config.save()
        asyncio.run(
            remember_members(
                config.warren_group,
                [("b" * 32, "Friend", config.warren_group)],
            )
        )
        member = WarrenMember.objects.get(identity="b" * 32)
        self.assertEqual(member.name, "Friend")
        asyncio.run(
            remember_members(
                config.warren_group, [("b" * 32, "Friend", "c" * 32)]
            )
        )
        self.assertFalse(WarrenMember.objects.exists())
        config.warren_group = "d" * 32
        config.save()
        asyncio.run(
            remember_members("a" * 32, [("b" * 32, "Friend", "a" * 32)])
        )
        self.assertFalse(WarrenMember.objects.exists())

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
