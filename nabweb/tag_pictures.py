"""
Pictures of tags: the picture byte pynab writes on a tag (0-255), grouped
by collection, and the picture matching the Karotz value of a tag's
block 7 (see nabd/rfid_st25tb.py).

Images are nabweb/static/nabweb/ztamps/<picture>.jpg.
Picture numbers are written on tags: never change an existing one.
"""

from typing import Any, Dict, List, Optional, Tuple

from django.utils.translation import gettext_lazy as _

UNKNOWN_PICTURE = 255

# Names are lazy translations (str once rendered).
Collection = Tuple[Any, List[Tuple[int, Any]]]

# (collection, [(picture, name), ...]), in the order of the web page.
COLLECTIONS: List[Collection] = [
    (
        _("NFC tags"),
        [
            (30, _("NFC Tag Blue")),
            (31, _("NFC Tag Violet")),
            (32, _("NFC Tag Red")),
            (33, _("NFC Tag Orange")),
        ],
    ),
    (
        _("Ztamps (drawings)"),
        [
            (1, _("Violet Rabbit")),
            (2, _("Blue note")),
            (3, _("Red heart")),
            (4, _("Orange apple")),
            (5, _("Orange teacup")),
            (6, _("Violet rocket")),
            (7, _("Green cabbage")),
            (8, _("Blue dog")),
            (9, _("Red flower")),
            (10, _("Green snail")),
            (11, _("Yellow smile")),
            (12, _("Yellow gift")),
            (13, _("Green bike")),
            (14, _("Violet key")),
            (15, _("Blue can")),
        ],
    ),
    (
        _("Ztamp:s (colors)"),
        [
            (16, _("Dark moderate green")),  # #60B240
            (17, _("Grayish blue")),  # #BABEC1
            (18, _("Vivid orange")),  # #F8A31C
            (19, _("Bright yellow")),  # #DDD83C
            (20, _("Dark cyan")),  # #0087AB
            (21, _("Vivid pink")),  # #DA0E83
            (22, _("Pure yellow")),  # #FFF200
            (23, _("Darker vivid orange")),  # #F36E20
        ],
    ),
    (
        _("Nano:ztags (Nabaztag:tag)"),
        [
            (40, _("Nanoztag yellow")),
            (26, _("Nanoztag black")),
            (24, _("Nanoztag kiwi")),
            (41, _("Nanoztag silver")),
            (42, _("Nanoztag red")),
            (43, _("Nanoztag pink")),
            (44, _("Nanoztag blue")),
            (45, _("Nanoztag lime")),
            (46, _("Nanoztag violet")),
            (47, _("Nanoztag orange")),
        ],
    ),
    (
        _("Nano:ztags (Karotz)"),
        [
            (50, _("Nanoztag Karotz orange")),
            (51, _("Nanoztag taupe")),
            (52, _("Nanoztag bordeaux")),
            (53, _("Nanoztag green")),
            (54, _("Nanoztag fluo yellow")),
            (25, _("Nanoztag azur")),
            (55, _("Nanoztag grenadine")),
            (56, _("Nanoztag white")),
        ],
    ),
    (
        _("Flatanoz (Karotz)"),
        [
            (60, _("Flatanoz bordeaux")),
            (61, _("Flatanoz grenadine")),
            (62, _("Flatanoz azur")),
            (63, _("Flatanoz green")),
            (64, _("Flatanoz fluo yellow")),
            (65, _("Flatanoz orange")),
            (66, _("Flatanoz taupe")),
            (67, _("Flatanoz black")),
        ],
    ),
    (
        _("Bookz (Karotz)"),
        # The same name in every language.
        [(69 + page, f"Bookz {page}") for page in range(1, 11)],
    ),
]

# Picture of a tag from the Karotz value of its block 7: "type/color", or
# "bookz/<pict>" for bookz (one picture per tag of the book).
# Several collections share a Karotz color: the most common one wins (pink
# nano:ztag: Nabaztag:tag's pink, not Karotz's grenadine).
KAROTZ_PICTURES: Dict[str, int] = {
    "flat/dark_red": 60,
    "flat/pink": 61,
    "flat/red": 61,
    "flat/blue": 62,
    "flat/green": 63,
    "flat/yellow": 64,
    "flat/orange": 65,
    "flat/grey": 66,
    "flat/black": 67,
    "nanoztag/yellow": 40,
    "nanoztag/black": 26,
    "nanoztag/dark_yellow": 24,
    "nanoztag/grey": 41,
    "nanoztag/red": 42,
    "nanoztag/pink": 43,
    "nanoztag/blue": 44,
    "nanoztag/purple": 46,
    "nanoztag/orange": 47,
    "nanoztag/dark_red": 52,
    "nanoztag/green": 53,
    "nanoztag/white": 56,
    "ztamps/green": 16,
    "ztamps/grey": 17,
    "ztamps/orange": 18,
    "ztamps/dark_yellow": 19,
    "ztamps/blue": 20,
    "ztamps/pink": 21,
    "ztamps/yellow": 22,
}
KAROTZ_PICTURES.update({f"bookz/{page}": 69 + page for page in range(1, 11)})


def picture_for_karotz(karotz: Optional[dict]) -> Optional[int]:
    """Picture of a tag from its decoded Karotz value, if one matches."""
    if not karotz:
        return None
    if karotz.get("type") == "bookz":
        key = f"bookz/{karotz.get('pict')}"
    else:
        key = f"{karotz.get('type')}/{karotz.get('color')}"
    return KAROTZ_PICTURES.get(key)


def all_pictures() -> List[int]:
    return [
        picture
        for collection, pictures in COLLECTIONS
        for picture, name in pictures
    ] + [UNKNOWN_PICTURE]


def picture_info(picture: Optional[int]) -> Optional[Tuple[str, str]]:
    """(collection, name) of a picture, or None if it is not listed."""
    for collection, pictures in COLLECTIONS:
        for number, name in pictures:
            if number == picture:
                return (str(collection), str(name))
    return None
