from django.utils.translation import gettext_lazy as _
from pytz import common_timezones

from nab8balld.models import Config as EightBallConfig
from nabairqualityd.models import Config as AirConfig
from nabclockd.models import Config as ClockConfig
from nabclockd.views import SettingsView as ClockSettingsView
from nabiftttd.models import Config as IftttConfig
from nabmastodond.models import Config as MastodonConfig
from nabsurprised.models import Config as SurpriseConfig
from nabtaichid.models import Config as TaichiConfig
from nabweatherd.models import Config as WeatherConfig


def select_field(name, label, value, choices, disabled=()):
    options = [
        {
            "value": str(key),
            "label": text,
            "selected": str(key) == str(value),
            "disabled": key in disabled,
        }
        for key, text in choices
    ]
    if not any(option["selected"] for option in options):
        options.insert(0, {"value": value, "label": value, "selected": True})
    return {"name": name, "label": label, "options": options}


def service_context(request):
    clock = ClockConfig.load()
    weather = WeatherConfig.load()
    air = AirConfig.load()
    taichi = TaichiConfig.load()
    surprise = SurpriseConfig.load()
    eightball = EightBallConfig.load()
    mastodon = MastodonConfig.load()
    ifttt = IftttConfig.load()
    timezone = ClockSettingsView().get_system_tz()

    fields = {
        "weather": [
            select_field(
                "unit",
                _("Unit"),
                weather.unit,
                [(1, _("Celsius")), (2, _("Fahrenheit"))],
                disabled=(
                    (2,) if request.LANGUAGE_CODE.startswith("fr") else ()
                ),
            ),
            select_field(
                "weather_animation_type",
                _("Light animation"),
                weather.weather_animation_type,
                [
                    ("weather_only", _("Current forecast")),
                    ("rain_only", _("Rain alert")),
                    ("weather_and_rain", _("Both")),
                    ("nothing", _("None")),
                ],
            ),
            select_field(
                "weather_frequency",
                _("Spoken forecast"),
                weather.weather_frequency,
                [
                    (1, _("Every hour")),
                    (2, _("Every two to three hours")),
                    (3, _("At wake-up and bedtime")),
                    (0, _("Never")),
                ],
            ),
        ],
        "air": [
            select_field(
                "index_airquality",
                _("Index"),
                air.index_airquality,
                [("aqi", _("AQI")), ("pm25", _("PM 2.5"))],
            ),
            select_field(
                "visual_airquality",
                _("Light animation"),
                air.visual_airquality,
                [
                    ("always", _("Always on")),
                    ("alert", _("Alerts only")),
                    ("nothing", _("None")),
                ],
            ),
        ],
        "taichi": [
            select_field(
                "taichi_frequency",
                _("How often"),
                taichi.taichi_frequency,
                [
                    (0, _("Not at all")),
                    (30, _("Rarely")),
                    (50, _("Somewhat")),
                    (125, _("A lot")),
                    (250, _("Like crazy")),
                ],
            )
        ],
        "surprise": [
            select_field(
                "surprise_frequency",
                _("How often"),
                surprise.surprise_frequency,
                [
                    (0, _("Never")),
                    (30, _("Rarely")),
                    (50, _("Sometimes")),
                    (125, _("Often")),
                    (250, _("Very often")),
                ],
            )
        ],
    }

    def selected_label(service, field):
        return next(
            option["label"]
            for option in fields[service][field]["options"]
            if option["selected"]
        )

    groups = [
        (
            _("Every day"),
            [
                (
                    "clock",
                    _("Clock"),
                    "alarm",
                    "orange",
                    (
                        _("Different times each day")
                        if clock.settings_per_day
                        else "{:02d}:{:02d} – {:02d}:{:02d}".format(
                            clock.wakeup_hour,
                            clock.wakeup_min,
                            clock.sleep_hour,
                            clock.sleep_min,
                        )
                    ),
                ),
                (
                    "weather",
                    _("Weather"),
                    "cloud-sun",
                    "sky",
                    "{}, {}".format(
                        weather.location_user_friendly or "—",
                        selected_label("weather", 2),
                    ),
                ),
                (
                    "air",
                    _("Air quality"),
                    "wind",
                    "lime",
                    "{}, {}".format(
                        weather.location_user_friendly or "—",
                        selected_label("air", 1),
                    ),
                ),
            ],
        ),
        (
            _("For fun"),
            [
                (
                    "taichi",
                    _("Tai chi"),
                    "yin-yang",
                    "orange",
                    selected_label("taichi", 0),
                ),
                (
                    "surprise",
                    _("Surprise"),
                    "stars",
                    "pink",
                    selected_label("surprise", 0),
                ),
                (
                    "8ball",
                    _("Magic 8 Ball"),
                    "question-circle",
                    "sky",
                    _("On") if eightball.enabled else _("Off"),
                ),
            ],
        ),
        (
            _("Connections"),
            [
                (
                    "mastodon",
                    _("Mastodon"),
                    "heart",
                    "pink",
                    mastodon.username or _("Not connected"),
                ),
                (
                    "ifttt",
                    _("If This Then That"),
                    "lightning-charge",
                    "orange",
                    _("Key saved") if ifttt.ifttt_key else _("No key yet"),
                ),
            ],
        ),
        (
            _("Set up on a tag"),
            [
                (
                    "books",
                    _("Interactive books"),
                    "book",
                    "lime",
                    _("Uses NFC tags"),
                ),
                ("radio", _("Radio"), "broadcast", "sky", _("Uses NFC tags")),
                (
                    "webhook",
                    _("Webhook"),
                    "link-45deg",
                    "lime",
                    _("Uses NFC tags"),
                ),
            ],
        ),
    ]
    grouped = [
        {
            "name": name,
            "items": [
                {
                    "id": item[0],
                    "name": item[1],
                    "icon": item[2],
                    "color": item[3],
                    "summary": item[4],
                }
                for item in items
            ],
        }
        for name, items in groups
    ]
    services = [item for group in grouped for item in group["items"]]
    chosen = request.GET.get("service", "")
    identifiers = {service["id"] for service in services}
    selected = (
        chosen if chosen in identifiers | {"location", "timezone"} else "clock"
    )
    days = []
    for label, suffix in [
        (_("Every day"), ""),
        (_("Monday"), "_monday"),
        (_("Tuesday"), "_tuesday"),
        (_("Wednesday"), "_wednesday"),
        (_("Thursday"), "_thursday"),
        (_("Friday"), "_friday"),
        (_("Saturday"), "_saturday"),
        (_("Sunday"), "_sunday"),
    ]:
        days.append(
            {
                "label": label,
                "suffix": suffix,
                "wake": "{:02d}:{:02d}".format(
                    getattr(clock, "wakeup_hour" + suffix),
                    getattr(clock, "wakeup_min" + suffix),
                ),
                "sleep": "{:02d}:{:02d}".format(
                    getattr(clock, "sleep_hour" + suffix),
                    getattr(clock, "sleep_min" + suffix),
                ),
            }
        )
    return {
        "service_groups": grouped,
        "selected": selected,
        "service_open": chosen in identifiers | {"location", "timezone"},
        "selected_service": next(
            (service for service in services if service["id"] == selected),
            None,
        ),
        "service_fields": fields.get(selected, []),
        "clock": clock,
        "clock_days": days,
        "weather": weather,
        "air": air,
        "eightball": eightball,
        "mastodon": mastodon,
        "ifttt": ifttt,
        "timezone": timezone,
        "timezones": common_timezones,
    }
