import ast
import datetime
import json

from django.http import JsonResponse, QueryDict
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.generic import TemplateView
from meteofrance_api.client import MeteoFranceClient, Place

from nabairqualityd.nabairqualityd import NabAirqualityd

from . import rfid_data
from .models import Config, ScheduledMessage
from .nabweatherd import NabWeatherd


class SettingsView(TemplateView):
    template_name = "nabweatherd/settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["config"] = Config.load()
        context["scheduled_messages"] = ScheduledMessage.objects.all()
        celsius_available = True
        farenheit_available = True
        user_language = self.request.LANGUAGE_CODE
        if user_language == "fr-fr":
            # Sounds not available for temperatures higher than 50
            farenheit_available = False
        context["celsius_available"] = celsius_available
        context["farenheit_available"] = farenheit_available
        return context

    def get(self, request, *args, **kwargs):
        json_places = []
        context = self.get_context_data(**kwargs)
        if "q" in request.GET:
            search_location = request.GET["q"]
            client = MeteoFranceClient()
            list_places = client.search_places(search_location)
            for one_place in list_places:
                json_places.append(
                    {
                        "value": json.dumps(one_place.raw_data),
                        "text": str(one_place),
                    }
                )
            return JsonResponse(json_places, status=200, safe=False)
        return render(request, SettingsView.template_name, context=context)

    def post(self, request, *args, **kwargs):
        config = Config.load()
        location_changed = False
        if "location" in request.POST:
            location = request.POST["location"]
            if location != "":
                try:
                    try:
                        location_json = json.loads(location)
                    except json.JSONDecodeError:
                        location_json = ast.literal_eval(location)
                    if not isinstance(location_json, dict):
                        raise ValueError("Location must be an object")
                    json.dumps(location_json, allow_nan=False)
                    if not all(
                        isinstance(location_json.get(key), str)
                        and location_json[key]
                        for key in ("name", "country")
                    ):
                        raise ValueError(
                            "Location must have a name and country"
                        )
                    for key, limit in (("lat", 90), ("lon", 180)):
                        value = location_json.get(key)
                        if (
                            isinstance(value, bool)
                            or not isinstance(value, (int, float))
                            or not -limit <= value <= limit
                        ):
                            raise ValueError("Invalid coordinates")
                except (ValueError, SyntaxError, TypeError):
                    return JsonResponse(
                        {"status": "error", "message": _("Invalid location.")},
                        status=400,
                    )
                location_place = Place(location_json)
                location_changed = config.location != location_json
                config.location = location_json
                config.location_user_friendly = location_place.__str__()

        if "unit" in request.POST:
            unit = request.POST["unit"]
            config.unit = int(unit)

        if "weather_animation_type" in request.POST:
            weather_animation_type = request.POST["weather_animation_type"]
            config.weather_animation_type = weather_animation_type

        if "weather_frequency" in request.POST:
            weather_frequency = request.POST["weather_frequency"]
            config.weather_frequency = weather_frequency

        config.save()
        NabWeatherd.signal_daemon()
        if location_changed:
            NabAirqualityd.signal_daemon()
        context = self.get_context_data(**kwargs)
        return render(request, SettingsView.template_name, context=context)

    def put(self, request, *args, **kwargs):
        put_dict = QueryDict(request.body, encoding=request._encoding)
        config = Config.load()
        config.next_performance_date = datetime.datetime.now(
            datetime.timezone.utc
        )
        config.next_performance_type = put_dict["type"]
        config.save()
        NabWeatherd.signal_daemon()
        return JsonResponse({"status": "ok"})


class RFIDDataView(TemplateView):
    template_name = "nabweatherd/rfid-data.html"

    def get(self, request, *args, **kwargs):
        """
        Unserialize RFID application data
        """
        type = "today"
        data = request.GET.get("data", None)
        if data:
            type = rfid_data.unserialize(data.encode("utf8"))
        context = self.get_context_data(**kwargs)
        context["type"] = type
        return render(request, RFIDDataView.template_name, context=context)

    def post(self, request, *args, **kwargs):
        """
        Serialize RFID application data
        """
        type = "today"
        if "type" in request.POST:
            type = request.POST["type"]
        data = rfid_data.serialize(type)
        data = data.decode("utf8")
        return JsonResponse({"data": data})
