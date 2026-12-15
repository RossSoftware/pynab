import os
import unittest

from nabweb import tag_pictures

ZTAMPS_DIR = os.path.join(
    os.path.dirname(__file__), "..", "static", "nabweb", "ztamps"
)


class TestTagPictures(unittest.TestCase):
    def test_pictures_are_unique_bytes(self):
        pictures = tag_pictures.all_pictures()
        self.assertEqual(len(pictures), len(set(pictures)))
        for picture in pictures:
            self.assertTrue(0 < picture <= 255, picture)

    def test_existing_pictures_kept(self):
        # Picture numbers are written on tags.
        pictures = tag_pictures.all_pictures()
        for picture in list(range(1, 27)) + [30, 31, 32, 33, 255]:
            self.assertIn(picture, pictures)

    def test_every_picture_has_an_image(self):
        for picture in tag_pictures.all_pictures():
            path = os.path.join(ZTAMPS_DIR, f"{picture}.jpg")
            self.assertTrue(os.path.exists(path), path)

    def test_karotz_pictures_are_listed(self):
        pictures = tag_pictures.all_pictures()
        for key, picture in tag_pictures.KAROTZ_PICTURES.items():
            self.assertIn(picture, pictures, key)

    def test_picture_for_karotz(self):
        def karotz(type, color, pict=0):
            return {"app": 0, "type": type, "pict": pict, "color": color}

        self.assertEqual(
            tag_pictures.picture_for_karotz(karotz("flat", "dark_red")), 60
        )
        self.assertEqual(
            tag_pictures.picture_for_karotz(karotz("nanoztag", "black")), 26
        )
        self.assertEqual(
            tag_pictures.picture_for_karotz(karotz("nanoztag", "blue")), 25
        )
        self.assertEqual(
            tag_pictures.picture_for_karotz(karotz("nanoztag", "dark_yellow")),
            45,
        )
        self.assertEqual(
            tag_pictures.picture_for_karotz(karotz("bookz", "pink", 4)), 73
        )
        self.assertIsNone(
            tag_pictures.picture_for_karotz(karotz("dress", "red"))
        )
        self.assertIsNone(tag_pictures.picture_for_karotz(None))

    def test_picture_info(self):
        collection, name = tag_pictures.picture_info(60)
        self.assertEqual(collection, "Flatnanozs (Karotz)")
        self.assertEqual(name, "Flatnanoz bordeaux")
        self.assertEqual(tag_pictures.picture_info(73)[1], "Bookz 4")
        self.assertIsNone(tag_pictures.picture_info(255))
        self.assertIsNone(tag_pictures.picture_info(None))
