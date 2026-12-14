import argparse
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import manage_mongodb


class ImageMigrationTests(unittest.TestCase):
    def test_permission_error_is_not_retried(self):
        config = {"CLOUDINARY_CLOUD_NAME": "cloud", "CLOUDINARY_API_KEY": "key",
                  "CLOUDINARY_API_SECRET": "secret"}
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "landing.jpg"
            image.write_bytes(b"image")
            for status in (401, 403):
                with self.subTest(status=status), \
                        patch.object(manage_mongodb.urllib.request, "urlopen",
                                     side_effect=urllib.error.HTTPError("https://example.test", status, "", {}, None)) as request:
                    with self.assertRaisesRegex(manage_mongodb.CloudinaryPermissionError, f"HTTP {status}"):
                        manage_mongodb._cloudinary_upload(config, image, "listing/image")
                    self.assertEqual(request.call_count, 1)

    def test_permission_error_stops_before_updating_mongodb(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "static" / "img" / "HousesIMG" / "house"
            folder.mkdir(parents=True)
            (folder / "landing.jpg").write_bytes(b"image")
            listings = MagicMock()
            listings.find.return_value.sort.return_value = [
                {"_id": "house", "images": {"folder": "house", "landing": "landing.jpg"}},
                {"_id": "house2", "images": {"folder": "house", "landing": "landing.jpg"}},
            ]
            config = {"CLOUDINARY_CLOUD_NAME": "cloud", "CLOUDINARY_API_KEY": "key",
                      "CLOUDINARY_API_SECRET": "secret"}
            with patch.object(manage_mongodb, "ROOT", root), \
                    patch.object(manage_mongodb, "load_dotenv"), \
                    patch.object(manage_mongodb.manager_core, "load_config", return_value=config), \
                    patch.object(manage_mongodb, "connect", return_value=(None, listings, None, None, MagicMock())), \
                    patch.object(manage_mongodb, "_cloudinary_upload",
                                 side_effect=manage_mongodb.CloudinaryPermissionError("HTTP 403")) as upload:
                with self.assertRaisesRegex(manage_mongodb.CloudinaryPermissionError, "HTTP 403"):
                    manage_mongodb.upload_images(argparse.Namespace(dry_run=False))
            self.assertEqual(upload.call_count, 1)
            listings.update_one.assert_not_called()

    def test_conflicting_image_edit_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "static" / "img" / "HousesIMG" / "house"
            folder.mkdir(parents=True)
            (folder / "landing.jpg").write_bytes(b"image")
            images = {"folder": "house", "landing": "landing.jpg"}
            record = {"_id": "house", "images": images}
            listings = MagicMock()
            listings.find.return_value.sort.return_value = [record]
            listings.update_one.return_value.matched_count = 0
            config = {"CLOUDINARY_CLOUD_NAME": "cloud", "CLOUDINARY_API_KEY": "key",
                      "CLOUDINARY_API_SECRET": "secret"}
            with patch.object(manage_mongodb, "ROOT", root), \
                    patch.object(manage_mongodb, "load_dotenv"), \
                    patch.object(manage_mongodb.manager_core, "load_config", return_value=config), \
                    patch.object(manage_mongodb, "connect", return_value=(None, listings, None, None, MagicMock())), \
                    patch.object(manage_mongodb, "_cloudinary_upload", return_value="https://example.test/image"):
                with self.assertRaisesRegex(RuntimeError, "did not complete"):
                    manage_mongodb.upload_images(argparse.Namespace(dry_run=False))
            query, update = listings.update_one.call_args.args
            self.assertEqual(query, {"_id": "house", "images": images, "_deleted": {"$exists": False}})
            self.assertEqual(update["$set"]["images"]["landing"], "https://example.test/image")
            self.assertEqual(images["landing"], "landing.jpg")

    def test_public_id_changes_when_image_content_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "landing.jpg"
            image.write_bytes(b"first")
            first = manage_mongodb._image_public_id("house", image.name, image)
            image.write_bytes(b"second")
            second = manage_mongodb._image_public_id("house", image.name, image)
            self.assertNotEqual(first, second)

    def test_migration_preserves_listing_image_categories_and_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "static" / "img" / "HousesIMG" / "house"
            folder.mkdir(parents=True)
            for name in ("landing.jpg", "interior.jpg", "floor.jpg", "gallery.jpg"):
                (folder / name).write_bytes(name.encode())
            images = {
                "folder": "house",
                "landing": "landing.jpg",
                "interiors": ["interior.jpg"],
                "floorPlans": ["floor.jpg"],
                "gallery": ["landing.jpg", "gallery.jpg", "interior.jpg"],
            }
            listings = MagicMock()
            listings.find.return_value.sort.return_value = [{"_id": "house", "images": images}]
            listings.update_one.return_value.matched_count = 1
            config = {"CLOUDINARY_CLOUD_NAME": "cloud", "CLOUDINARY_API_KEY": "key",
                      "CLOUDINARY_API_SECRET": "secret"}
            with patch.object(manage_mongodb, "ROOT", root), \
                    patch.object(manage_mongodb, "load_dotenv"), \
                    patch.object(manage_mongodb.manager_core, "load_config", return_value=config), \
                    patch.object(manage_mongodb, "connect", return_value=(None, listings, None, None, MagicMock())), \
                    patch.object(manage_mongodb, "_cloudinary_upload",
                                 side_effect=lambda config, path, public_id: "https://example.test/" + path.name) as upload:
                manage_mongodb.upload_images(argparse.Namespace(dry_run=False))
            migrated = listings.update_one.call_args.args[1]["$set"]["images"]
            self.assertEqual(migrated["landing"], "https://example.test/landing.jpg")
            self.assertEqual(migrated["interiors"], ["https://example.test/interior.jpg"])
            self.assertEqual(migrated["floorPlans"], ["https://example.test/floor.jpg"])
            self.assertEqual(migrated["gallery"], [
                "https://example.test/landing.jpg",
                "https://example.test/gallery.jpg",
                "https://example.test/interior.jpg",
            ])
            self.assertEqual(upload.call_count, 4)

    def test_legacy_trash_images_remain_recoverable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "static" / "img" / "HousesIMG" / "house"
            folder.mkdir(parents=True)
            (folder / "landing.jpg").write_bytes(b"image")
            images = {"folder": "house", "landing": "landing.jpg"}
            listings, trash = MagicMock(), MagicMock()
            trash.find.return_value.sort.return_value = [{"_id": "house", "record": {
                "_id": "house", "images": images
            }}]
            trash.update_one.return_value.matched_count = 1
            config = {"CLOUDINARY_CLOUD_NAME": "cloud", "CLOUDINARY_API_KEY": "key",
                      "CLOUDINARY_API_SECRET": "secret"}
            with patch.object(manage_mongodb, "ROOT", root), \
                    patch.object(manage_mongodb, "load_dotenv"), \
                    patch.object(manage_mongodb.manager_core, "load_config", return_value=config), \
                    patch.object(manage_mongodb, "connect", return_value=(None, listings, None, None, trash)), \
                    patch.object(manage_mongodb, "_cloudinary_upload", return_value="https://example.test/image"):
                manage_mongodb.upload_images(argparse.Namespace(dry_run=False))
            query, update = trash.update_one.call_args.args
            self.assertEqual(query, {"_id": "house", "record.images": images})
            self.assertEqual(update["$set"]["record.images"]["landing"], "https://example.test/image")


if __name__ == "__main__":
    unittest.main()
