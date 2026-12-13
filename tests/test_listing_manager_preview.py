import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import LISTINGS, app
import build_pages


class ListingManagerPreviewTests(unittest.TestCase):
    def test_preview_only_contains_public_listings(self):
        with app.test_client() as client:
            response = client.get("/listing-manager-preview")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        data_match = re.search(
            r'<script id="preview-listings" type="application/json">(.*?)</script>',
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(data_match)
        records = json.loads(data_match.group(1))
        public_ids = {listing["id"] for listing in LISTINGS if listing["is_listed"]}
        self.assertEqual({record["id"] for record in records}, public_ids)
        statuses = {record["id"]: record["status"] for record in records}
        self.assertEqual(statuses["d10-7-coronation-road"], "sold")
        self.assertTrue(all(status == "unknown" for listing_id, status in statuses.items() if listing_id != "d10-7-coronation-road"))
        self.assertIn("Nothing is saved, uploaded or published", html)

    def test_footer_links_to_exported_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(build_pages, "OUTPUT", output), app.test_client() as client:
                home = client.get("/").get_data(as_text=True)
                self.assertIn("<h2>Accounts</h2>", home)
                self.assertIn('href="/listing-manager-preview">Listing manager (preview)</a>', home)
                page = build_pages.export_page(client, "/listing-manager-preview")
                self.assertTrue(page.is_file())
                self.assertIn('name="robots" content="noindex, nofollow"', page.read_text(encoding="utf-8"))
                sitemap, _ = build_pages.write_search_files([page])
                self.assertNotIn("listing-manager-preview", sitemap.read_text(encoding="utf-8"))


class SoldListingTests(unittest.TestCase):
    def test_sold_listing_keeps_its_classification_and_visibility(self):
        sold = [listing for listing in LISTINGS if listing["is_sold"]]
        self.assertEqual([listing["id"] for listing in sold], ["d10-7-coronation-road"])
        self.assertEqual(sold[0]["price_sgd"], 13200000)
        self.assertTrue(sold[0]["is_listed"])
        self.assertTrue(sold[0]["is_brand_new"])
        self.assertEqual(sold[0]["tag"], "Brand new")

    def test_public_listing_pages_put_sold_last_without_changing_other_order(self):
        pages = ["/all-listings", "/all-listings?status=brand-new", "/landed-properties-for-sale", "/new-launches"]
        with app.test_client() as client:
            for page in pages:
                with self.subTest(page=page):
                    html = client.get(page).get_data(as_text=True)
                    cards = re.findall(r'<article class="listing-card" data-listing-card\b.*?</article>', html, re.DOTALL)
                    ids = [re.search(r'href="/property/([^"]+)"', card).group(1) for card in cards]
                    self.assertEqual(ids[-1], "d10-7-coronation-road")
                    self.assertIn('<span class="sold-stamp">Sold</span>', cards[-1])
                    self.assertEqual(
                        ids[:-1],
                        [listing["id"] for listing in LISTINGS if listing["id"] in ids and not listing["is_sold"]],
                    )

    def test_sold_detail_and_homepage_do_not_promote_it_for_sale(self):
        with app.test_client() as client:
            detail = client.get("/property/d10-7-coronation-road").get_data(as_text=True)
            self.assertIn("<span>Sold</span>", detail)
            self.assertNotIn('<form class="property-enquiry-form"', detail)
            home = client.get("/").get_data(as_text=True)
            self.assertNotIn("/property/d10-7-coronation-road", home)
            available_id = next(listing["id"] for listing in LISTINGS if listing["is_listed"] and not listing["is_sold"])
            available = client.get(f"/property/{available_id}").get_data(as_text=True)
            self.assertIn('<form class="property-enquiry-form"', available)

    def test_static_export_keeps_sold_label(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(build_pages, "OUTPUT", Path(directory)), app.test_client() as client:
                listing_page = build_pages.export_page(client, "/all-listings")
                detail_page = build_pages.export_page(client, "/property/d10-7-coronation-road")
                cards = re.findall(
                    r'<article class="listing-card" data-listing-card\b.*?</article>',
                    listing_page.read_text(encoding="utf-8"),
                    re.DOTALL,
                )
                self.assertIn("d10-7-coronation-road", cards[-1])
                self.assertIn('<span class="sold-stamp">Sold</span>', cards[-1])
                self.assertIn("<span>Sold</span>", detail_page.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
