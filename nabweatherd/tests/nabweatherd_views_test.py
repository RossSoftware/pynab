import datetime
import json
from unittest import mock

from django.http import JsonResponse
from django.test import Client, TestCase
from meteofrance_api.client import Place

from nabweatherd.models import Config


class TestView(TestCase):
    NYC_LOCATION_JSON = (
        '{"insee":"","name":"New York City",'
        '"lat":40.71427,"lon":-74.00597,"country":"US",'
        '"admin":"New York","admin2":"","postCode":""}'
    )

    PARIS_LOCATION = dict(
        insee="75056",
        name="Paris 14",
        lat=48.8331,
        lon=2.3264,
        country="FR",
        admin="Île-de-France",
        admin2="75",
        postCode="75014",
    )

    PARIS_LOCATION_USERFRIENDLY = "Paris 14 - Île-de-France (75) - FR"

    def setUp(self):
        Config.load()
        weather = mock.patch("nabweatherd.views.NabWeatherd.signal_daemon")
        air = mock.patch("nabweatherd.views.NabAirqualityd.signal_daemon")
        self.weather_signal = weather.start()
        self.air_signal = air.start()
        self.addCleanup(weather.stop)
        self.addCleanup(air.stop)

    def test_get_settings(self):
        c = Client()
        response = c.get("/nabweatherd/settings")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabweatherd/settings.html"
        )
        self.assertTrue("config" in response.context)
        config = Config.load()
        self.assertEqual(response.context["config"], config)
        self.assertEqual(config.location, TestView.PARIS_LOCATION)
        self.assertEqual(
            config.location_user_friendly, TestView.PARIS_LOCATION_USERFRIENDLY
        )
        self.assertEqual(config.unit, 1)
        self.assertEqual(config.next_performance_date, None)

    def test_set_unit(self):
        c = Client()
        response = c.post("/nabweatherd/settings", {"unit": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabweatherd/settings.html"
        )
        self.assertTrue("config" in response.context)
        config = Config.load()
        self.assertEqual(response.context["config"], config)
        self.assertEqual(config.unit, 2)
        self.assertEqual(config.next_performance_date, None)
        self.assertEqual(config.next_performance_type, None)

    def test_set_location(self):
        c = Client()
        response = c.post(
            "/nabweatherd/settings", {"location": TestView.NYC_LOCATION_JSON}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabweatherd/settings.html"
        )
        self.assertTrue("config" in response.context)
        config = Config.load()
        self.assertEqual(response.context["config"], config)
        self.assertEqual(
            config.location, json.loads(TestView.NYC_LOCATION_JSON)
        )
        self.assertEqual(
            config.location_user_friendly, "New York City - New York - US"
        )
        self.assertEqual(config.next_performance_date, None)
        self.assertEqual(config.next_performance_type, None)
        self.weather_signal.assert_called_once()
        self.air_signal.assert_called_once()

    @mock.patch("nabweatherd.views.MeteoFranceClient")
    def test_search_and_save_location_with_apostrophe(self, client):
        location = {
            **self.PARIS_LOCATION,
            "name": "L'Haÿ-les-Roses",
            "admin": None,
        }
        client.return_value.search_places.return_value = [Place(location)]
        results = self.client.get("/nabweatherd/settings", {"q": "Haÿ"}).json()
        self.assertEqual(json.loads(results[0]["value"]), location)
        response = self.client.post(
            "/nabweatherd/settings", {"location": results[0]["value"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Config.load().location, location)
        self.air_signal.assert_called_once()

    def test_old_location_values_and_invalid_input(self):
        old_value = repr({**self.PARIS_LOCATION, "name": "L'Haÿ-les-Roses"})
        response = self.client.post(
            "/nabweatherd/settings", {"location": old_value}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Config.load().location["name"], "L'Haÿ-les-Roses")
        self.air_signal.reset_mock()
        response = self.client.post(
            "/nabweatherd/settings", {"location": '{"name": "bad"}'}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Config.load().location["name"], "L'Haÿ-les-Roses")
        self.air_signal.assert_not_called()

    def test_forecast_today(self):
        c = Client()
        response = c.put("/nabweatherd/settings", "type=today")
        self.assertEqual(response.status_code, 200)
        response_json = response.json()
        self.assertTrue("status" in response_json)
        self.assertEqual(response_json["status"], "ok")
        config = Config.load()
        now = datetime.datetime.now(datetime.timezone.utc)
        self.assertTrue(config.next_performance_date < now)
        self.assertTrue(
            config.next_performance_date > now - datetime.timedelta(seconds=15)
        )
        self.assertEqual(config.next_performance_type, "today")

    def test_forecast_tomorrow(self):
        c = Client()
        response = c.put("/nabweatherd/settings", "type=tomorrow")
        self.assertEqual(response.status_code, 200)
        response_json = response.json()
        self.assertTrue("status" in response_json)
        self.assertEqual(response_json["status"], "ok")
        config = Config.load()
        now = datetime.datetime.now(datetime.timezone.utc)
        self.assertTrue(config.next_performance_date < now)
        self.assertTrue(
            config.next_performance_date > now - datetime.timedelta(seconds=15)
        )
        self.assertEqual(config.next_performance_type, "tomorrow")

    def test_get_rfid_data(self):
        c = Client()
        response = c.get("/nabweatherd/rfid-data")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabweatherd/rfid-data.html"
        )
        self.assertEqual(response.context["type"], "today")

    def test_get_rfid_data_param(self):
        c = Client()
        response = c.get("/nabweatherd/rfid-data?data=%02")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.templates[0].name, "nabweatherd/rfid-data.html"
        )
        self.assertEqual(response.context["type"], "tomorrow")

    def test_post_rfid_data(self):
        c = Client()
        response = c.post("/nabweatherd/rfid-data")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(isinstance(response, JsonResponse))
        self.assertEqual(response.content, b'{"data": "\\u0001"}')

    def test_post_rfid_data_param(self):
        c = Client()
        response = c.post("/nabweatherd/rfid-data", {"type": "tomorrow"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(isinstance(response, JsonResponse))
        self.assertEqual(response.content, b'{"data": "\\u0002"}')
