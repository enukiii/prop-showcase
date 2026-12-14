import io
import json
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import image_trash


NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
URL = "https://res.cloudinary.com/demo/image/upload/f_auto,q_auto/v123/listings/house/photo.jpg"
ALIAS = "https://res.cloudinary.com/demo/image/upload/v456/listings/house/photo.jpg"
PUBLIC_ID = "listings/house/photo"


class ImageTrashTests(unittest.TestCase):
    def setUp(self):
        self.client, self.listings, self.legacy, self.state = (MagicMock() for _ in range(4))
        self.state.find_one.return_value = None
        self.config = {
            "CLOUDINARY_CLOUD_NAME": "demo", "CLOUDINARY_API_KEY": "key",
            "CLOUDINARY_API_SECRET": "secret",
        }
        self.trash = image_trash.ImageTrash(
            self.client, self.listings, self.legacy, self.state, self.config
        )
        self.session = self.client.start_session.return_value.__enter__.return_value
        self.session.with_transaction.side_effect = lambda callback: callback(self.session)

    def item(self, expires=NOW - timedelta(seconds=1)):
        return {
            "id": "removed", "url": URL, "public_id": PUBLIC_ID, "cloud_name": "demo",
            "positions": [{"field": "landing", "index": 0}],
            "deleted_at": expires - timedelta(days=30), "expires_at": expires,
        }

    def test_asset_identity_recognizes_aliases_and_rejects_other_accounts(self):
        self.assertEqual(image_trash.asset_id(URL, "demo"), PUBLIC_ID)
        self.assertEqual(image_trash.asset_id(ALIAS, "demo"), PUBLIC_ID)
        for bad in (URL.replace("/demo/", "/other/"), URL.replace("res.cloudinary.com", "example.test"),
                    URL.replace("/listings/", "/other/"), URL + "?x=1"):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                image_trash.asset_id(bad, "demo")

    def test_removal_preserves_positions_and_restore_expires_after_30_days(self):
        record = {"images": {"landing": URL, "gallery": [URL], "floorPlans": [URL]}}
        removed = self.trash.update_images(record, {"images": {}}, self.session, NOW)
        self.assertEqual(len(removed), 1)
        self.assertEqual(removed[0]["expires_at"], NOW + timedelta(days=30))
        self.assertEqual([p["field"] for p in removed[0]["positions"]], ["landing", "floorPlans", "gallery"])
        record = {"images": {}, "_image_trash": removed}
        self.assertEqual(self.trash.update_images(record, {"images": {"landing": URL}}, self.session, NOW), [])
        with self.assertRaisesRegex(ValueError, "recovery period has expired"):
            self.trash.update_images(record, {"images": {"landing": URL}}, self.session, NOW + timedelta(days=30))

    def test_image_still_used_in_another_category_is_not_trashed(self):
        record = {"images": {"landing": URL, "floorPlans": [ALIAS]}}
        self.assertEqual(self.trash.update_images(record, {"images": {"landing": URL}}, self.session, NOW), [])

    def test_expired_image_shared_with_another_listing_is_not_claimed(self):
        removed = {"_id": "one", "images": {}, "_image_trash": [self.item()]}
        shared = {"_id": "two", "images": {"landing": ALIAS}}
        self.listings.find.return_value = [removed, shared]
        self.legacy.find.return_value = []
        self.assertEqual(self.trash.claim(NOW), {"protected": True})
        self.listings.update_one.assert_called_once()
        self.assertFalse(any(call.kwargs.get("upsert") and call.args[0].get("_id") != "image-reference-coordinator"
                             for call in self.state.update_one.call_args_list))

    def test_unexpired_image_trash_protects_shared_image(self):
        self.listings.find.return_value = [
            {"_id": "one", "images": {}, "_image_trash": [self.item()]},
            {"_id": "two", "images": {}, "_image_trash": [self.item(NOW + timedelta(days=1))]},
        ]
        self.legacy.find.return_value = []
        self.assertEqual(self.trash.claim(NOW), {"protected": True})
        self.assertEqual(self.listings.update_one.call_count, 1)

    def test_unreferenced_expired_image_is_claimed_before_deletion(self):
        self.listings.find.return_value = [{"_id": "one", "images": {}, "_image_trash": [self.item()]}]
        self.legacy.find.return_value = []
        self.assertEqual(self.trash.claim(NOW), {"public_id": PUBLIC_ID})
        claim = self.state.update_one.call_args
        self.assertEqual(claim.args[0]["_id"], image_trash.asset_key(PUBLIC_ID))
        self.assertEqual(claim.args[1]["$setOnInsert"]["status"], "pending")
        self.assertEqual(claim.kwargs["session"], self.session)

    def test_expired_listing_images_enter_cleanup_without_extending_retention(self):
        expiry = NOW - timedelta(seconds=1)
        entry = {"_id": "one", "images": {"landing": URL},
                 "_deleted": {"expires_at": expiry}}
        self.trash.expire_listing(self.listings, entry, False, self.session)
        update = self.listings.update_one.call_args.args[1]["$set"]
        self.assertEqual(update["images"], {})
        self.assertEqual(update["_image_trash"][0]["expires_at"], expiry)
        self.assertEqual(update["_image_trash"][0]["public_id"], PUBLIC_ID)

    def test_same_asset_aliases_keep_all_original_positions(self):
        record = {"images": {"landing": URL, "floorPlans": [ALIAS]}}
        removed = self.trash.update_images(record, {"images": {}}, self.session, NOW)
        self.assertEqual(len(removed), 1)
        self.assertEqual([item["field"] for item in removed[0]["positions"]], ["landing", "floorPlans"])

    def test_claimed_or_deleted_image_cannot_be_referenced(self):
        self.state.find_one.return_value = {"kind": "image-deletion", "status": "pending"}
        with self.assertRaisesRegex(ValueError, "being deleted"):
            self.trash.validate_references({"landing": ALIAS}, self.session)

    def test_failed_destroy_stays_pending_and_success_marks_deleted(self):
        job = {"_id": image_trash.asset_key(PUBLIC_ID), "kind": "image-deletion",
               "public_id": PUBLIC_ID, "cloud_name": "demo", "status": "pending"}
        self.state.find_one.return_value = job
        with patch.object(image_trash, "destroy_image", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                self.trash.finish_pending()
        self.state.update_one.assert_not_called()
        with patch.object(image_trash, "destroy_image") as destroy:
            self.assertTrue(self.trash.finish_pending())
        destroy.assert_called_once_with(self.config, PUBLIC_ID)
        self.assertEqual(self.state.update_one.call_args.args[1], {"$set": {"status": "deleted"}})

    def test_destroy_validates_cloudinary_response(self):
        response = MagicMock()
        response.__enter__.return_value = io.BytesIO(json.dumps({"result": "not found"}).encode())
        with patch.object(image_trash.urllib.request, "urlopen", return_value=response):
            self.assertEqual(image_trash.destroy_image(self.config, PUBLIC_ID), "not found")
        with patch.object(image_trash.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaisesRegex(RuntimeError, "deletion failed"):
                image_trash.destroy_image(self.config, PUBLIC_ID)


if __name__ == "__main__":
    unittest.main()
