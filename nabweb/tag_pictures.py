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
            (1, _("Ztamps violet rabbit")),
            (2, _("Ztamps blue note")),
            (3, _("Ztamps red heart")),
            (4, _("Ztamps orange apple")),
            (5, _("Ztamps orange teacup")),
            (6, _("Ztamps violet rocket")),
            (7, _("Ztamps green cabbage")),
            (8, _("Ztamps blue dog")),
            (9, _("Ztamps red flower")),
            (10, _("Ztamps green snail")),
            (11, _("Ztamps yellow smile")),
            (12, _("Ztamps yellow gift")),
            (13, _("Ztamps orange bike")),
            (14, _("Ztamps violet key")),
            (15, _("Ztamps blue can")),
        ],
    ),
    (
        _("Ztamp:s (colors)"),
        [
            (16, _("Ztamps green")),  # #60B240
            (17, _("Ztamps grey")),  # #BABEC1
            (18, _("Ztamps orange")),  # #F8A31C
            (19, _("Ztamps lime")),  # #DDD83C
            (20, _("Ztamps blue")),  # #0087AB
            (21, _("Ztamps pink")),  # #DA0E83
            (22, _("Ztamps yellow")),  # #FFF200
            (23, _("Ztamps dark orange")),  # #F36E20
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
            # Upstream pynab named 25 "azur", but its image is this blue.
            (25, _("Nanoztag blue")),
            (45, _("Nanoztag lime")),
            (46, _("Nanoztag violet")),
            (47, _("Nanoztag orange")),
        ],
    ),
    (
        _("Nano:ztags (Karotz)"),
        [
            (56, _("Nanoztag white")),
            (50, _("Nanoztag orange")),
            (51, _("Nanoztag taupe")),
            (52, _("Nanoztag bordeaux")),
            (53, _("Nanoztag green")),
            (54, _("Nanoztag fluo yellow")),
            (44, _("Nanoztag azur")),
            (55, _("Nanoztag grenadine")),
            (57, _("Nanoztag black")),
        ],
    ),
    (
        # Same color order as the Karotz nano:ztags.
        _("Flatnanozs (Karotz)"),
        [
            (65, _("Flatnanoz orange")),
            (66, _("Flatnanoz taupe")),
            (60, _("Flatnanoz bordeaux")),
            (63, _("Flatnanoz green")),
            (64, _("Flatnanoz fluo yellow")),
            (62, _("Flatnanoz azur")),
            (61, _("Flatnanoz grenadine")),
            (67, _("Flatnanoz black")),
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
    "nanoztag/dark_yellow": 45,  # Read on a lime nano:ztag
    "nanoztag/grey": 41,
    "nanoztag/red": 42,
    "nanoztag/pink": 43,
    "nanoztag/blue": 25,  # Read on a Nabaztag:tag blue nano:ztag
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
