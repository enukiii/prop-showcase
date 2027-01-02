import json
import re
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from app import LISTINGS, app
import build_pages
import public_site


class ListingManagerPreviewTests(unittest.TestCase):
    def test_build_publishes_immediate_pages_and_keeps_property_fallback(self):
        test_app = Flask(__name__)
        page = '<html><head><link href="/static/styles.css"></head><body><main>{}</main></body></html>'
        test_app.add_url_rule("/", "home", lambda: page.format('<div data-live-home>Home snapshot</div>'))
        test_app.add_url_rule("/all-listings", "listings", lambda: page.format("Listing snapshot"))
        test_app.add_url_rule("/services", "services", lambda: page.format("Services snapshot"))
        test_app.add_url_rule("/property/<property_name>", "property_detail",
                              lambda property_name: page.format(f"Property {property_name}"))
        test_app.add_url_rule("/listing-manager-preview", "listing_manager_preview", lambda: page.format("Manager"))

        def copy_static(_source, destination):
            destination.mkdir()
            for name in ("styles.css", "live-page-loader.css", "public-site.js", "property-fallback.js"):
                (destination / name).write_text("", encoding="utf-8")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "site"
            with patch.object(build_pages, "OUTPUT", output), patch.object(build_pages, "BASE_PATH", ""), \
                 patch.object(build_pages, "app", test_app), \
                 patch.object(build_pages, "LISTINGS", [{"id": "public-home", "is_listed": True},
                                                       {"id": "hidden-home", "is_listed": False}]), \
                 patch.object(build_pages.shutil, "copytree", side_effect=copy_static), \
                 patch.object(build_pages, "publish_root_pages"):
                build_pages.build()
                for path, text in ((Path("index.html"), "Home snapshot"),
                                   (Path("all-listings") / "index.html", "Listing snapshot"),
                                   (Path("services") / "index.html", "Services snapshot"),
                                   (Path("property") / "public-home" / "index.html", "Property public-home")):
                    html = (output / path).read_text(encoding="utf-8")
                    self.assertIn(text, html)
                    self.assertNotIn("Preparing your property page.", html)
                self.assertIn("Preparing your property page.",
                              (output / "property" / "index.html").read_text(encoding="utf-8"))
                self.assertFalse((output / "property" / "hidden-home" / "index.html").exists())

    def test_home_identifies_site_name_in_structured_data(self):
        with app.test_client() as client:
            html = client.get("/").get_data(as_text=True)
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL)
        sites = [data for data in map(json.loads, blocks) if data.get("@type") == "WebSite"]
        self.assertEqual(len(sites), 1)
        self.assertEqual(sites[0]["name"], "SS Property")
        self.assertEqual(sites[0]["url"], "https://ssproperty.sg/")

    def test_sentosa_section_shows_available_cove_drive_listings(self):
        records = [
            {"id": "cove-one", "address": "Cove Drive", "districtCode": "D04", "listed": True},
            {"id": "cove-two", "address": "Cove Drive", "districtCode": "D04", "listed": True},
            {"id": "other-d04", "address": "Telok Blangah Road", "districtCode": "D04", "listed": True},
            {"id": "other-district", "address": "Cove Drive", "districtCode": "D10", "listed": True},
            {"id": "sentosa-name", "address": "Sentosa Cove", "districtCode": "D04", "listed": True},
            {"id": "sold-cove", "address": "Cove Drive", "districtCode": "D04", "listed": True, "isSold": True},
            {"id": "rented-cove", "address": "Cove Drive", "districtCode": "D04", "listed": True, "listingType": "rent"},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            html = client.get("/").get_data(as_text=True)
        section = html.split('<section class="home-listing-section sentosa-listing-section">', 1)[1].split("</section>", 1)[0]
        self.assertIn('href="/property/cove-one"', section)
        self.assertIn('href="/property/cove-two"', section)
        self.assertIn('href="/property/sentosa-name"', section)
        self.assertNotIn('href="/property/other-d04"', section)
        self.assertNotIn('href="/property/other-district"', section)
        self.assertNotIn('href="/property/sold-cove"', section)
        self.assertNotIn('href="/property/rented-cove"', section)
        self.assertNotIn("sentosa-enquiry-listing", section)

    def test_sentosa_button_opens_only_sentosa_sale_listings(self):
        records = [
            {"id": "cove-new", "address": "Cove Drive", "districtCode": "D04", "listed": True,
             "listingType": "brand-new", "propertyType": "Detached House"},
            {"id": "sentosa-resale", "address": "Sentosa Cove", "districtCode": "D04", "listed": True,
             "listingType": "resale", "propertyType": "Detached House"},
            {"id": "other-d04", "address": "Other Road", "districtCode": "D04", "listed": True},
            {"id": "sentosa-rent", "address": "Sentosa Cove", "districtCode": "D04", "listed": True,
             "listingType": "rent"},
            {"id": "sentosa-unlisted", "address": "Sentosa Cove", "districtCode": "D04", "listed": False},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            home = client.get("/").get_data(as_text=True)
            sentosa = client.get("/all-listings", query_string={"area": "sentosa"}).get_data(as_text=True)
            resale = client.get("/all-listings", query_string={"area": "sentosa", "status": "resale"}).get_data(as_text=True)
        section = home.split('<section class="home-listing-section sentosa-listing-section">', 1)[1].split("</section>", 1)[0]
        self.assertIn('href="/all-listings?area=sentosa">View Sentosa listings', section)
        self.assertIn('name="area" value="sentosa"', sentosa)
        self.assertIn("Sentosa Cove Properties <em>For Sale.</em>", sentosa)
        for listing_id in ("cove-new", "sentosa-resale"):
            self.assertIn(f'href="/property/{listing_id}"', sentosa)
        for listing_id in ("other-d04", "sentosa-rent", "sentosa-unlisted"):
            self.assertNotIn(f'href="/property/{listing_id}"', sentosa)
        self.assertIn('href="/property/sentosa-resale"', resale)
        self.assertNotIn('href="/property/cove-new"', resale)

    def test_home_shows_at_most_four_gcb_listings(self):
        records = [
            {"id": f"gcb-{index}", "address": f"Road {index}", "listed": True,
             "propertyType": "Good Class Bungalow"}
            for index in range(5)
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            home = client.get("/").get_data(as_text=True)
            all_gcbs = client.get("/good-class-bungalows").get_data(as_text=True)
        section = home.split('<section class="home-listing-section gcb-listing-section">', 1)[1].split("</section>", 1)[0]
        for index in range(1, 5):
            self.assertIn(f'href="/property/gcb-{index}"', section)
        self.assertNotIn('href="/property/gcb-0"', section)
        self.assertIn('href="/property/gcb-4"', all_gcbs)

    def test_home_shows_newest_listings_first_in_each_section(self):
        records = []
        for index in range(5):
            records.extend([
                {"id": f"new-{index}", "address": f"New Road {index}", "listed": True,
                 "listingType": "brand-new", "propertyType": "Detached House", "isFeatured": index == 0},
                {"id": f"resale-{index}", "address": f"Resale Road {index}", "listed": True},
                {"id": f"gcb-{index}", "address": f"GCB Road {index}", "listed": True,
                 "propertyType": "Good Class Bungalow"},
                {"id": f"sentosa-{index}", "address": "Cove Drive", "districtCode": "D04", "listed": True},
            ])
        records.append({"id": "hidden", "address": "Hidden Road", "listed": False})
        records.append({"id": "sold", "address": "Sold Road", "listed": True, "isSold": True})
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            html = client.get("/").get_data(as_text=True)
        for heading, prefix, expected in (
            ("Brand-New Landed Properties", "new", [4, 3, 2, 1]),
            ("Resale Properties", "resale", [4, 3, 2, 1]),
            ("Good Class Bungalows", "gcb", [4, 3, 2, 1]),
            ("Sentosa Cove Properties", "sentosa", [4, 3, 2, 1, 0]),
        ):
            section = html.split(f"<h2>{heading}", 1)[1].split("</section>", 1)[0]
            ids = re.findall(r'href="/property/(' + prefix + r'-\d+)"', section)
            self.assertEqual(ids, [f"{prefix}-{index}" for index in expected])
        self.assertNotIn('href="/property/hidden"', html)
        self.assertNotIn('href="/property/sold"', html)

    def test_home_slideshow_starts_with_newest_eligible_home(self):
        image_base = "https://res.cloudinary.com/demo/image/upload/v1/listings/"
        records = [
            {"id": "older", "address": "Older Road", "listed": True, "listingType": "brand-new", "isFeatured": True,
             "propertyType": "Detached House", "images": {"landing": f"{image_base}older.jpg"}},
            {"id": "latest", "address": "Latest Road", "listed": True, "listingType": "brand-new", "isFeatured": True,
             "propertyType": "Detached House", "images": {"landing": f"{image_base}latest.jpg"}},
            {"id": "no-photo", "address": "No Photo Road", "listed": True, "listingType": "brand-new",
             "propertyType": "Detached House"},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            html = client.get("/").get_data(as_text=True)
        carousel = html.split('<section class="home-image-carousel"', 1)[1].split("</section>", 1)[0]
        self.assertEqual(re.findall(r'href="/property/([^"]+)"', carousel), ["latest", "older"])
        brand_new = html.split("<h2>Brand-New Landed Properties", 1)[1].split("</section>", 1)[0]
        self.assertIn('href="/property/latest"', brand_new)

    def test_home_slideshow_prioritizes_featured_then_highest_priced(self):
        image_base = "https://res.cloudinary.com/demo/image/upload/v1/listings/"
        base = {"listed": True, "listingType": "brand-new", "propertyType": "Detached House"}
        records = [
            {**base, "id": "featured-old", "address": "Featured Old", "isFeatured": True,
             "priceSgd": 1, "images": {"landing": f"{image_base}shared.jpg"}},
            {**base, "id": "low", "address": "Low Road", "priceSgd": 100,
             "images": {"landing": f"{image_base}low.jpg"}},
            {**base, "id": "high", "address": "High Road", "priceSgd": 300,
             "images": {"landing": f"{image_base}high.jpg"}},
            {**base, "id": "middle", "address": "Middle Road", "priceSgd": 200,
             "images": {"landing": f"{image_base}middle.jpg"}},
            {**base, "id": "featured-new", "address": "Featured New", "isFeatured": True,
             "priceSgd": 2, "images": {"landing": f"{image_base}shared.jpg"}},
            {**base, "id": "unknown", "address": "Unknown Price", "images": {"landing": f"{image_base}unknown.jpg"}},
            {**base, "id": "featured-sold", "address": "Sold Road", "isFeatured": True, "isSold": True,
             "images": {"landing": f"{image_base}sold.jpg"}},
            {**base, "id": "featured-sentosa", "address": "Cove Drive", "districtCode": "D04", "isFeatured": True,
             "images": {"landing": f"{image_base}sentosa.jpg"}},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            html = client.get("/").get_data(as_text=True)
        carousel = html.split('<section class="home-image-carousel"', 1)[1].split("</section>", 1)[0]
        self.assertEqual(re.findall(r'href="/property/([^"]+)"', carousel),
                         ["featured-new", "featured-old", "high", "middle"])

    def test_listing_manager_offers_featured_setting(self):
        with app.test_client() as client:
            preview = client.get("/listing-manager-preview").get_data(as_text=True)
        manager = (Path(__file__).resolve().parents[1] / "manager" / "index.html").read_text(encoding="utf-8")
        for html in (preview, manager):
            self.assertIn('name="featured"', html)

    def test_home_slideshow_limits_featured_to_four_available_homes_with_photos(self):
        image = "https://res.cloudinary.com/demo/image/upload/v1/listings/shared.jpg"
        base = {"listed": True, "listingType": "brand-new", "propertyType": "Detached House",
                "isFeatured": True, "images": {"landing": image}}
        records = [{**base, "id": f"featured-{index}", "address": f"Road {index}"}
                   for index in range(5)]
        records.extend([
            {**base, "id": "unlisted", "address": "Unlisted Road", "listed": False},
            {**base, "id": "no-photo", "address": "No Photo Road", "images": {}},
        ])
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            html = client.get("/").get_data(as_text=True)
        carousel = html.split('<section class="home-image-carousel"', 1)[1].split("</section>", 1)[0]
        self.assertEqual(re.findall(r'href="/property/([^"]+)"', carousel),
                         ["featured-4", "featured-3", "featured-2", "featured-1"])

    def test_home_keeps_gcb_and_sentosa_out_of_other_sections(self):
        image_base = "https://res.cloudinary.com/demo/image/upload/v1/listings/"
        records = [
            {"id": f"normal-{index}", "address": f"Road {index}", "districtCode": "D10",
             "listed": True, "listingType": "brand-new", "propertyType": "Detached House",
             "images": {"landing": f"{image_base}{index}.jpg"}}
            for index in range(6)
        ]
        records.extend([
            {"id": "normal-resale", "address": "Other Road", "districtCode": "D04", "listed": True},
            {"id": "gcb-new", "address": "GCB Road", "districtCode": "D10", "listed": True,
             "listingType": "brand-new", "propertyType": "Good Class Bungalow", "isFeatured": True,
             "images": {"landing": f"{image_base}gcb.jpg"}},
            {"id": "gcb-resale", "address": "GCB Lane", "districtCode": "D10", "listed": True,
             "propertyType": "Good Class Bungalow"},
            {"id": "sentosa-new", "address": "Cove Drive", "districtCode": "D04", "listed": True,
             "listingType": "brand-new", "propertyType": "Detached House", "isFeatured": True,
             "images": {"landing": f"{image_base}sentosa.jpg"}},
            {"id": "sentosa-resale", "address": "Cove Drive", "districtCode": "D04", "listed": True},
            {"id": "new-condo", "address": "Condo Road", "districtCode": "D10", "listed": True,
             "listingType": "brand-new", "propertyType": "Condominium"},
        ])
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            home = client.get("/").get_data(as_text=True)
            all_listings = client.get("/all-listings").get_data(as_text=True)
            landed_listings = client.get("/all-listings", query_string={"category": "landed", "status": "brand-new"}).get_data(as_text=True)
            new_gcbs = client.get("/all-listings", query_string={"status": "brand-new", "type": "Good Class Bungalow"}).get_data(as_text=True)
            district_listings = client.get("/all-listings", query_string={"district": "D04 Harbourfront / Telok Blangah"}).get_data(as_text=True)
        other_sections = home.split('<section class="home-listing-section sentosa-listing-section">', 1)[0]
        sentosa_section = home.split('<section class="home-listing-section sentosa-listing-section">', 1)[1].split("</section>", 1)[0]
        gcb_section = home.split('<section class="home-listing-section gcb-listing-section">', 1)[1].split("</section>", 1)[0]
        for listing_id in ("gcb-new", "gcb-resale", "sentosa-new", "sentosa-resale"):
            self.assertNotIn(f'href="/property/{listing_id}"', other_sections)
            self.assertIn(f'href="/property/{listing_id}"', all_listings)
        for listing_id in ("gcb-new", "gcb-resale"):
            self.assertIn(f'href="/property/{listing_id}"', gcb_section)
        for listing_id in ("sentosa-new", "sentosa-resale"):
            self.assertIn(f'href="/property/{listing_id}"', sentosa_section)
            self.assertIn(f'href="/property/{listing_id}"', district_listings)
        for listing_id in ("gcb-new", "sentosa-new"):
            self.assertNotIn(f'href="/property/{listing_id}"', landed_listings)
        self.assertIn('href="/property/gcb-new"', new_gcbs)
        self.assertIn('href="/property/normal-5"', landed_listings)
        self.assertNotIn('href="/property/new-condo"', landed_listings)
        brand_new_section = home.split("<h2>Brand-New Landed Properties", 1)[1].split("</section>", 1)[0]
        self.assertIn('href="/all-listings?category=landed&amp;status=brand-new"', brand_new_section)
        self.assertNotIn('href="/property/new-condo"', brand_new_section)
        self.assertIn('href="/property/normal-resale"', other_sections)
        self.assertIn('href="/property/normal-5"', other_sections)
        self.assertIn('href="/property/normal-4"', other_sections)

    def test_new_launches_has_distinct_search_metadata(self):
        with app.test_client() as client:
            html = client.get("/new-launches").get_data(as_text=True)
        self.assertIn("<title>New Launch Properties in Singapore | SS Property</title>", html)
        self.assertIn('content="Explore new launch and brand-new properties for sale in Singapore', html)
        self.assertIn('rel="canonical" href="https://ssproperty.sg/new-launches/"', html)

    def test_sitemap_excludes_property_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            pages = [output / "index.html", output / "property" / "index.html",
                     output / "property" / "example" / "index.html"]
            with patch.object(build_pages, "OUTPUT", output):
                sitemap, _ = build_pages.write_search_files(pages)
                urls = [element.text for element in ET.parse(sitemap).iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertIn("https://ssproperty.sg/property/example/", urls)
        self.assertNotIn("https://ssproperty.sg/property/", urls)

    def test_home_export_renders_landing_page_before_live_refresh(self):
        data = {"listings": {"schemaVersion": 1, "listings": [
            {"id": "public-home", "address": "Snapshot Road", "listed": True, "images": {}},
            {"id": "private-home", "address": "Private Road", "listed": False, "images": {}},
        ]}, "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(build_pages, "OUTPUT", Path(directory)), public_site.live_data(data), app.test_client() as client:
                html = build_pages.export_home_page(client).read_text(encoding="utf-8")
        self.assertIn("Snapshot Road", html)
        self.assertNotIn("Private Road", html)
        self.assertIn('data-live-home', html)
        self.assertIn('data-live-home-status', html)
        self.assertIn('public-site.js?v=6', html)
        self.assertNotIn('data-live-page-status', html)

    def test_listing_snapshot_shows_public_listings_before_refresh(self):
        data = {"listings": {"schemaVersion": 1, "listings": [
            {"id": "public-home", "address": "Snapshot Road", "listed": True, "images": {}},
            {"id": "private-home", "address": "Private Road", "listed": False, "images": {}},
        ]}, "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(build_pages, "OUTPUT", Path(directory)), public_site.live_data(data), app.test_client() as client:
                html = build_pages.export_snapshot_page(client, "/all-listings", refresh=True).read_text(encoding="utf-8")
        self.assertIn("Snapshot Road", html)
        self.assertNotIn("Private Road", html)
        self.assertIn('data-listing-card', html)
        self.assertIn('data-live-snapshot-status', html)
        self.assertIn('public-site.js?v=6', html)
        self.assertNotIn("Preparing your property page.", html)

    def test_static_page_does_not_wait_for_live_api(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(build_pages, "OUTPUT", Path(directory)), app.test_client() as client:
                html = build_pages.export_snapshot_page(client, "/contact").read_text(encoding="utf-8")
        self.assertIn("<main>", html)
        self.assertNotIn("Preparing your property page.", html)
        self.assertNotIn("public-site.js", html)

    def test_property_snapshot_contains_details_and_refresh_hook(self):
        data = {"listings": {"schemaVersion": 1, "listings": [
            {"id": "public-home", "address": "Snapshot Road", "listed": True, "images": {}},
        ]}, "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(build_pages, "OUTPUT", Path(directory)), public_site.live_data(data), app.test_client() as client:
                html = build_pages.export_snapshot_page(client, "/property/public-home", refresh=True).read_text(encoding="utf-8")
        self.assertIn("Snapshot Road", html)
        self.assertIn('data-live-snapshot-status', html)
        self.assertIn('data-live-snapshot', html)
        self.assertNotIn("Preparing your property page.", html)

    def test_property_photos_are_separate_from_cover(self):
        base = "https://res.cloudinary.com/demo/image/upload/v1/listings/home/"
        cover, extra, interior, floor = [base + name + ".jpg" for name in ("cover", "extra", "interior", "floor")]
        document = {"id": "home", "address": "Example Road", "listed": True,
                    "images": {"landing": cover, "gallery": [cover, extra, interior],
                               "interiors": [interior], "floorPlans": [floor]}}
        data = {"listings": {"schemaVersion": 1, "listings": [document]},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with app.test_client() as client:
            def render():
                with public_site.live_data(data):
                    return client.get("/property/home").get_data(as_text=True)

            html = render()
            cover_section = html.split('<div class="property-gallery">', 1)[1].split('property-share-status', 1)[0]
            photos = html.split('<section class="property-interior-carousel"', 1)[1].split("</section>", 1)[0]
            self.assertIn(cover, cover_section)
            self.assertNotIn(extra, cover_section)
            self.assertNotIn("gallery-next", cover_section)
            self.assertNotIn(cover, photos)
            self.assertEqual(photos.count(extra), 1)
            self.assertEqual(photos.count(interior), 1)
            self.assertNotIn(floor, photos)
            self.assertLess(photos.index(extra), photos.index(interior))

            document["images"]["interiors"] = []
            document["images"]["gallery"] = [cover, extra]
            html = render()
            photos = html.split('<section class="property-interior-carousel"', 1)[1].split("</section>", 1)[0]
            self.assertIn(extra, photos)
            self.assertNotIn("interior-carousel-next", photos)

            document["images"]["gallery"] = [cover]
            html = render()
            self.assertNotIn('<section class="property-interior-carousel"', html)

    def test_build_exports_manager_with_public_api_origin(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            settings = {"SITE_DATA_API_URL": "https://example.vercel.app/api/export", "BUILD_API_TOKEN": "private-token"}
            with patch.object(build_pages, "OUTPUT", output), patch.dict("os.environ", settings), app.test_client() as client:
                pages = build_pages.export_manager(client)
                self.assertEqual({page.name for page in pages}, {"index.html", "config.js"})
                config = (output / "manager" / "config.js").read_text(encoding="utf-8")
                self.assertIn("https://example.vercel.app", config)
                self.assertNotIn("private-token", config)
                html = (output / "manager" / "index.html").read_text(encoding="utf-8")
                self.assertIn('data-login-form', html)
                self.assertIn('data-login-code hidden', html)
                self.assertIn('data-password-reset-request hidden', html)
                self.assertIn('data-password-reset-confirm hidden', html)
                self.assertIn('data-message role="status"', html)
                self.assertIn('listing-manager-preview.js', html)
                self.assertIn('password-reset.js', html)
                sitemap, _ = build_pages.write_search_files(pages)
                self.assertNotIn("/manager/", sitemap.read_text(encoding="utf-8"))

    def test_manager_does_not_embed_listing_data(self):
        with app.test_client() as client:
            response = client.get("/listing-manager-preview")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertNotIn('id="preview-listings"', html)
        self.assertIn('data-login-form', html)
        self.assertIn('data-password-reset-open', html)
        self.assertIn('data-password-reset-request hidden', html)
        self.assertIn('data-password-reset-confirm hidden', html)
        self.assertIn('data-workspace hidden', html)
        self.assertIn('data-manager-loading', html)
        self.assertIn('data-login hidden', html)
        self.assertIn('data-district-filter', html)
        self.assertIn('option value="D01"', html)
        self.assertIn('data-visibility-filter', html)
        self.assertIn('value="unlisted"', html)
        self.assertIn('data-market-filter', html)
        self.assertIn('value="brand-new"', html)
        self.assertIn('value="resale"', html)
        self.assertIn('name="listingType" required', html)
        self.assertIn('value="rent"', html)
        self.assertIn('data-availability-filter', html)
        self.assertIn('Listing agent <small>Optional</small>', html)
        agent_options = re.search(r'<select name="lister">(.*?)</select>', html).group(1)
        self.assertEqual(re.findall(r'<option(?: value="[^"]*")?>([^<]+)</option>', agent_options),
                         ["TBC", "Gary", "Joyce", "Sean", "Lynn"])
        self.assertNotIn('data-publish', html)
        self.assertIn('placeholder="e.g. Coronation Road, Singapore"', html)
        self.assertNotIn('name="condition"', html)
        self.assertNotIn('name="top"', html)
        self.assertNotIn('name="floorPlanDescription"', html)
        self.assertIn('listing-manager-preview.js?v=20', html)
        self.assertIn('listing-manager-preview.css?v=11', html)
        self.assertIn('data-filter-form', html)
        self.assertIn('data-reference-rows', html)
        self.assertNotIn('Status not set', html)
        self.assertNotRegex(html, r'<select name="lister" required')

    def test_manager_restores_saved_cross_origin_session(self):
        script = (Path(__file__).resolve().parents[1] / "static" / "listing-manager-preview.js").read_text(encoding="utf-8")
        self.assertIn("sessionStorage.getItem(tokenStorageKey)", script)
        self.assertIn("apiOrigin !== window.location.origin && !token", script)
        self.assertIn("api('GET', '/api/session')", script)

    def test_manager_waits_for_listings_before_showing_workspace(self):
        script = (Path(__file__).resolve().parents[1] / "static" / "listing-manager-preview.js").read_text(encoding="utf-8")
        self.assertIn("await loadListings();\n            workspace.hidden = false;", script)

    def test_manager_filters_by_district_and_search_together(self):
        script = (Path(__file__).resolve().parents[1] / "static" / "listing-manager-preview.js").read_text(encoding="utf-8")
        self.assertIn("district: districtFilter.value", script)
        self.assertIn("$('[data-filter-form]').addEventListener('submit'", script)
        self.assertIn("String(record.districtCode || '').toUpperCase() === district", script)
        self.assertIn("visibility(record) === selectedVisibility", script)
        self.assertIn("saleType(record) === selectedMarket", script)
        self.assertIn("status(record) === selectedAvailability", script)

    def test_public_shell_has_no_stale_listing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(build_pages, "OUTPUT", Path(directory)):
                for path in ("/", "/all-listings", "/property/example"):
                    html = build_pages.export_live_shell(path).read_text(encoding="utf-8")
                    self.assertIn('data-live-page-status', html)
                    self.assertNotIn('data-listing-card', html)
                    self.assertNotIn('data-live-snapshot', html)

    def test_build_uses_live_pages_instead_of_listing_snapshots(self):
        original_copytree = shutil.copytree

        def copy_without_houses(*args, **kwargs):
            if len(args) == 2 and "ignore" not in kwargs:
                kwargs["ignore"] = shutil.ignore_patterns("HousesIMG")
            return original_copytree(*args, **kwargs)

        listings = [{"id": "public-home", "is_listed": True}, {"id": "private-home", "is_listed": False}]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "site"
            with patch.object(build_pages, "OUTPUT", output), patch.object(build_pages, "LISTINGS", listings), \
                    patch.object(build_pages, "publish_root_pages"), \
                    patch.object(build_pages.shutil, "copytree", side_effect=copy_without_houses), \
                    patch("builtins.print"):
                build_pages.build()
            for path in ("index.html", "all-listings/index.html", "property/public-home/index.html"):
                html = (output / path).read_text(encoding="utf-8")
                self.assertIn('data-live-page-status', html)
                self.assertNotIn('data-listing-card', html)
            self.assertFalse((output / "property" / "private-home" / "index.html").exists())
            self.assertNotIn("/property/public-home/", (output / "sitemap.xml").read_text(encoding="utf-8"))

    def test_district_names_follow_current_benchmarks(self):
        data = {"listings": {"schemaVersion": 1, "listings": []},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {
                    "D19 Example district": {"landed": 10, "condo": 20, "hdb": 30},
                }}}
        with public_site.live_data(data), app.test_client() as client:
            html = client.get("/resources/property-value-calculator").get_data(as_text=True)
        self.assertIn("D19 Example district", html)

    def test_footer_links_to_exported_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with patch.object(build_pages, "OUTPUT", output), app.test_client() as client:
                home = client.get("/").get_data(as_text=True)
                self.assertIn("<h2>Accounts</h2>", home)
                self.assertIn('href="/listing-manager-preview">Listing manager</a>', home)
                page = build_pages.export_page(client, "/listing-manager-preview")
                self.assertTrue(page.is_file())
                self.assertIn('name="robots" content="noindex, nofollow"', page.read_text(encoding="utf-8"))
                sitemap, _ = build_pages.write_search_files([page])
                self.assertNotIn("listing-manager-preview", sitemap.read_text(encoding="utf-8"))


class ListingCategoryTests(unittest.TestCase):
    def test_home_resale_button_opens_only_resale_listings(self):
        records = [
            {"id": "resale", "address": "Resale Road", "listed": True, "listingType": "resale"},
            {"id": "sentosa", "address": "Cove Drive", "districtCode": "D04", "listed": True, "listingType": "resale"},
            {"id": "new", "address": "New Road", "listed": True, "listingType": "brand-new"},
            {"id": "rent", "address": "Rental Road", "listed": True, "listingType": "rent"},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            home = client.get("/").get_data(as_text=True)
            section = home.split("<h2>Resale Properties", 1)[1].split("</section>", 1)[0]
            link = re.search(r'<a class="button button-dark" href="([^"]+)"', section).group(1)
            self.assertEqual(link, "/all-listings?status=resale")
            page = client.get(link).get_data(as_text=True)
        self.assertIn('href="/property/resale"', page)
        self.assertIn('href="/property/sentosa"', page)
        self.assertNotIn('href="/property/new"', page)
        self.assertNotIn('href="/property/rent"', page)

    def test_categories_route_listings_and_preserve_legacy_tags(self):
        base = {"districtCode": "D10", "propertyType": "Good Class Bungalow", "listed": True, "images": {}}
        records = [
            {**base, "id": "new", "address": "New Road", "listingType": "brand-new"},
            {**base, "id": "legacy", "address": "Legacy Road", "tag": "Brand new"},
            {**base, "id": "resale", "address": "Resale Road", "listingType": "resale", "tag": "Brand new", "isLaunch": True},
            {**base, "id": "rent", "address": "Rental Road", "listingType": "rent", "tag": "Brand new", "isLaunch": True, "priceSgd": 5000, "landSizeSqft": 1000},
            {**base, "id": "rented", "address": "Rented Road", "listingType": "rent", "isSold": True},
            {**base, "id": "hidden", "address": "Hidden Road", "listingType": "rent", "listed": False},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        with public_site.live_data(data), app.test_client() as client:
            sale = client.get("/all-listings").get_data(as_text=True)
            new = client.get("/all-listings?status=brand-new").get_data(as_text=True)
            resale = client.get("/all-listings?status=resale").get_data(as_text=True)
            rent = client.get("/for-rent").get_data(as_text=True)
            detail = client.get("/property/rented").get_data(as_text=True)
            for path in ("/", "/landed-properties-for-sale", "/good-class-bungalows", "/new-launches",
                         "/resources/property-value-calculator"):
                with self.subTest(path=path):
                    self.assertNotIn("/property/rent", client.get(path).get_data(as_text=True))
            self.assertNotIn("Rental Road", client.get("/for-rent?type=Condominium").get_data(as_text=True))
            self.assertNotIn("/property/resale", client.get("/new-launches").get_data(as_text=True))
            self.assertNotIn("Rental Road", client.get("/resources/property-value-calculator").get_data(as_text=True))
            normalized = {item["id"]: item for item in public_site.LISTINGS}

        self.assertIn("/property/new", sale)
        self.assertNotIn("/property/rent", sale)
        self.assertIn("/property/new", new)
        self.assertIn("/property/legacy", new)
        self.assertNotIn("/property/resale", new)
        self.assertIn("/property/resale", resale)
        self.assertIn("/property/rent", rent)
        self.assertNotIn("/property/hidden", rent)
        self.assertIn('<span class="tag">For rent</span>', rent)
        self.assertIn('<span class="sold-stamp">Rented</span>', rent)
        self.assertIn("<span>Rented</span>", detail)
        self.assertIn('href="/for-rent"', detail)
        self.assertIsNone(normalized["rent"]["price_psf"])
        self.assertEqual(normalized["resale"]["tag"], "")


class SoldListingTests(unittest.TestCase):
    def test_sold_listing_keeps_its_classification_and_visibility(self):
        sold = next(listing for listing in LISTINGS if listing["id"] == "d10-7-coronation-road")
        self.assertTrue(sold["is_sold"])
        self.assertEqual(sold["price_sgd"], 13200000)
        self.assertTrue(sold["is_listed"])
        self.assertTrue(sold["is_brand_new"])
        self.assertEqual(sold["tag"], "Brand new")

    def test_public_listing_pages_alphabetize_with_sold_last(self):
        pages = ["/all-listings", "/all-listings?status=brand-new", "/landed-properties-for-sale", "/new-launches"]
        with app.test_client() as client:
            for page in pages:
                with self.subTest(page=page):
                    html = client.get(page).get_data(as_text=True)
                    cards = re.findall(r'<article class="listing-card" data-listing-card\b.*?</article>', html, re.DOTALL)
                    ids = [re.search(r'href="/property/([^"]+)"', card).group(1) for card in cards]
                    sold_ids = {listing["id"] for listing in LISTINGS if listing["is_sold"]}
                    self.assertIn("d10-7-coronation-road", ids)
                    self.assertEqual(
                        ids,
                        [listing["id"] for listing in sorted(
                            (listing for listing in LISTINGS if listing["id"] in ids),
                            key=lambda listing: (listing["is_sold"], listing["name"].lower()),
                        )],
                    )
                    for listing_id, card in zip(ids, cards):
                        if listing_id in sold_ids:
                            self.assertIn('<span class="sold-stamp">Sold</span>', card)

    def test_live_listing_pages_sort_names_case_insensitively_with_sold_last(self):
        base = {"districtCode": "D10", "propertyType": "Good Class Bungalow", "listed": True, "images": {}}
        records = [
            {**base, "id": "zebra", "address": "Zebra Road", "listingType": "brand-new"},
            {**base, "id": "sold-z", "address": "zulu Road", "listingType": "brand-new", "isSold": True},
            {**base, "id": "alpha", "address": "alpha Road", "listingType": "brand-new"},
            {**base, "id": "sold-a", "address": "Amber Road", "listingType": "brand-new", "isSold": True},
            {**base, "id": "rent-z", "address": "Zebra Rental", "listingType": "rent"},
            {**base, "id": "rent-a", "address": "alpha Rental", "listingType": "rent"},
            {**base, "id": "rented", "address": "Amber Rental", "listingType": "rent", "isSold": True},
        ]
        data = {"listings": {"schemaVersion": 1, "listings": records},
                "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
        pages = {
            "/all-listings": ["alpha", "zebra", "sold-a", "sold-z"],
            "/all-listings?status=brand-new": ["alpha", "zebra", "sold-a", "sold-z"],
            "/landed-properties-for-sale": ["alpha", "zebra", "sold-a", "sold-z"],
            "/good-class-bungalows": ["alpha", "zebra", "sold-a", "sold-z"],
            "/new-launches": ["alpha", "zebra", "sold-a", "sold-z"],
            "/for-rent": ["rent-a", "rent-z", "rented"],
        }
        with public_site.live_data(data), app.test_client() as client:
            for page, expected in pages.items():
                with self.subTest(page=page):
                    html = client.get(page).get_data(as_text=True)
                    cards = re.findall(r'<article class="listing-card" data-listing-card\b.*?</article>', html, re.DOTALL)
                    ids = [re.search(r'href="/property/([^"]+)"', card).group(1) for card in cards]
                    self.assertEqual(ids, expected)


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
                sold_card = next(card for card in cards if "d10-7-coronation-road" in card)
                self.assertIn('<span class="sold-stamp">Sold</span>', sold_card)
                self.assertIn("<span>Sold</span>", detail_page.read_text(encoding="utf-8"))


class UnassignedListingTests(unittest.TestCase):
    def test_unassigned_listing_uses_email_enquiry_without_default_agent(self):
        record = {
            "id": "d19-210b-ponggol-seventeenth-avenue",
            "address": "210B Ponggol Seventeenth Avenue",
            "districtCode": "D19",
            "propertyType": "Detached House",
            "lister": "",
            "listed": True,
            "images": {},
        }
        data = {
            "listings": {"schemaVersion": 1, "listings": [record]},
            "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": []},
        }
        with public_site.live_data(data), app.test_client() as client:
            response = client.get(f"/property/{record['id']}")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('<form class="property-enquiry-form"', html)
        self.assertNotIn("property-whatsapp-button", html)
        self.assertNotIn("wa.me/6588595000", html)


if __name__ == "__main__":
    unittest.main()
