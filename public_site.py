import json
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from flask import Flask, render_template, request
from werkzeug.local import LocalProxy
import re

from site_data_source import fetch_export

app = Flask(__name__, template_folder="_templates")
SITE_URL = "https://ssproperty.sg"

NAV_ITEMS = [
    ("All Listings", "listings"),
    ("New Launches", "launches"),
    ("Services", "services"),
    ("Resources", "resources"),
    ("About Us", "about"),
    ("Contact", "contact"),
]

AGENT_WHATSAPP_NUMBERS = {
    "Gary": "6588595000",
    "Sean": "6588595000",
    "Joyce": "6588595000",
    "Lynn": "6588595000",
}

DEFAULT_SINGAPORE_DISTRICTS = [
    "D01 Raffles Place / Marina Bay",
    "D02 Shenton Way / Tanjong Pagar",
    "D03 Alexandra / Commonwealth / Tiong Bahru",
    "D04 Harbourfront / Telok Blangah",
    "D05 Buona Vista / Pasir Panjang / Clementi",
    "D06 City Hall / Clarke Quay",
    "D07 Beach Road / Bugis / Rochor",
    "D08 Farrer Park / Little India",
    "D09 Orchard / River Valley",
    "D10 Tanglin / Holland / Bukit Timah",
    "D11 Newton / Novena / Watten Estate",
    "D12 Balestier / Toa Payoh / Serangoon",
    "D13 Macpherson / Potong Pasir",
    "D14 Eunos / Geylang / Paya Lebar",
    "D15 East Coast / Marine Parade",
    "D16 Bedok / Upper East Coast",
    "D17 Loyang / Changi",
    "D18 Pasir Ris / Simei / Tampines",
    "D19 Serangoon / Kovan",
    "D20 Ang Mo Kio / Bishan / Thomson",
    "D21 Upper Bukit Timah / Clementi Park",
    "D22 Boon Lay / Jurong / Tuas",
    "D23 Hillview / Dairy Farm / Bukit Batok",
    "D24 Lim Chu Kang / Tengah",
    "D25 Admiralty / Woodlands",
    "D26 Upper Thomson / Springleaf",
    "D27 Sembawang / Yishun",
    "D28 Seletar / Yio Chu Kang",
]

PROPERTY_TYPES = [
    "Luxury Apartment",
    "Light Industrial",
    "Townhouse",
    "HDB Flat",
    "HDB Apartment",
    "Terraced House",
    "Inter-Terrace House",
    "Corner Terrace",
    "Semi-Detached House",
    "Detached House",
    "Detached Bungalow",
    "Good Class Bungalow",
    "Cluster House",
    "Strata Landed",
    "Apartment",
    "Condominium",
    "Penthouse",
    "Mixed Development",
    "Executive Condominium",
    "Service Residence",
]

# Set SITE_DATA_API_URL and BUILD_API_TOKEN to build from MongoDB via the serverless API.
_UNSET = object()
REMOTE_DATA = _UNSET
_LIVE_DATA = ContextVar("public_site_data", default=None)


@contextmanager
def live_data(data):
    token = _LIVE_DATA.set({"data": data})
    try:
        yield
    finally:
        _LIVE_DATA.reset(token)


@lru_cache(maxsize=1)
def _configured_data():
    return fetch_export()


def _current_data():
    live = _LIVE_DATA.get()
    if live is not None:
        return live["data"]
    return _configured_data() if REMOTE_DATA is _UNSET else REMOTE_DATA


def _site_json(name):
    data = _current_data()
    if data is not None:
        return data["siteData"][name]
    return json.loads((Path(app.root_path) / "static" / f"{name}.json").read_text(encoding="utf-8-sig"))


def _listing_payload():
    data = _current_data()
    if data is not None:
        return data["listings"]
    return json.loads((Path(app.root_path) / "data" / "listings.json").read_text(encoding="utf-8"))


SCHOOLS = LocalProxy(lambda: _site_json("schools"))
MRT_LINES = LocalProxy(lambda: _site_json("mrt_lines"))
PSF_BENCHMARKS = LocalProxy(lambda: _site_json("psf_benchmarks"))
SINGAPORE_DISTRICTS = LocalProxy(
    lambda: list(PSF_BENCHMARKS) if PSF_BENCHMARKS else DEFAULT_SINGAPORE_DISTRICTS
)

LANDED_TYPES = {"Terraced House", "Inter-Terrace House", "Corner Terrace", "Semi-Detached House", "Detached House", "Detached Bungalow", "Good Class Bungalow", "Cluster House", "Strata Landed"}
CONDO_TYPES = {"Condominium", "Executive Condominium", "Luxury Apartment", "Penthouse", "Service Residence"}

IMAGE_ROOT = Path(app.root_path) / "static" / "img" / "HousesIMG"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"}
IMAGE_FOLDER_PATTERN = re.compile(
    r"^d\d{1,2}-(?:\d+[a-z]?|plot-\d+|unknown)(?:-(?:\d+[a-z]?|plot-\d+|unknown))*-[a-z0-9]+(?:-[a-z0-9]+)*$",
    re.IGNORECASE,
)
HOSTED_IMAGE_PATTERN = re.compile(r"^https://res\.cloudinary\.com/[A-Za-z0-9_-]+/image/upload/[A-Za-z0-9_,./%-]+$")
IMAGE_FILENAME_PATTERNS = {
    "landing": re.compile(r"^landing\.[a-z0-9]+$", re.IGNORECASE),
    "interiors": re.compile(r"^interior \d+\.[a-z0-9]+$", re.IGNORECASE),
    "floorPlans": re.compile(r"^floor plan \d+\.[a-z0-9]+$", re.IGNORECASE),
    "gallery": re.compile(r"^gallery \d+\.[a-z0-9]+$", re.IGNORECASE),
}


def _format_area(value):
    if value is None or str(value).strip() == "":
        return "Available on request"
    try:
        return f"{int(float(value)):,} sq ft"
    except (TypeError, ValueError):
        return f"{value} sq ft"


def _format_price(value, fallback=""):
    if value is not None:
        return f"S${int(value):,}"
    fallback = str(fallback).strip()
    if not fallback:
        return "Price on request"
    return fallback.replace("$", "S$", 1) if fallback.startswith("$") else fallback


def _image_url(path):
    relative_path = path.relative_to(Path(app.root_path) / "static").as_posix()
    return f"{app.static_url_path}/{quote(relative_path, safe='/')}"


def _listing_images(record):
    image_manifest = record.get("images")
    empty_media = {"image": "", "gallery": [], "interior_images": [], "floor_plan_images": [], "documents": []}
    if not isinstance(image_manifest, dict):
        return empty_media

    listing_id = record.get("id", "unknown")
    image_root = IMAGE_ROOT.resolve()
    local_folder = []

    def folder_path():
        # Only resolved when a local file is referenced; hosted images need no folder.
        if not local_folder:
            folder_name = image_manifest.get("folder")
            if not isinstance(folder_name, str) or not IMAGE_FOLDER_PATTERN.fullmatch(folder_name):
                raise ValueError(f"Listing {listing_id!r} has an invalid image folder name: {folder_name!r}")
            resolved = (IMAGE_ROOT / folder_name).resolve()
            try:
                resolved.relative_to(image_root)
            except ValueError:
                raise ValueError(f"Listing {listing_id!r} image folder is outside HousesIMG: {folder_name!r}") from None
            if not resolved.is_dir():
                raise FileNotFoundError(f"Listing {listing_id!r} image folder does not exist: {resolved}")
            local_folder.append(resolved)
        return local_folder[0]

    def manifest_image_url(relative_path, category):
        if not relative_path:
            return ""
        if not isinstance(relative_path, str):
            raise ValueError(f"Listing {listing_id!r} has an invalid {category} image path: {relative_path!r}")
        if "://" in relative_path:
            if not HOSTED_IMAGE_PATTERN.fullmatch(relative_path):
                raise ValueError(f"Listing {listing_id!r} has an unsupported hosted {category} image URL: {relative_path!r}")
            return relative_path
        if _LIVE_DATA.get() is not None:
            raise ValueError(f"Listing {listing_id!r} has an image that has not been migrated to Cloudinary")
        folder = folder_path()
        filename_pattern = IMAGE_FILENAME_PATTERNS.get(category)
        filename = Path(relative_path).name
        if category == "gallery":
            is_standard_name = any(pattern.fullmatch(filename) for pattern in IMAGE_FILENAME_PATTERNS.values())
        else:
            is_standard_name = filename_pattern is None or bool(filename_pattern.fullmatch(filename))
        if not is_standard_name:
            raise ValueError(f"Listing {listing_id!r} has a non-standard {category} image name: {relative_path!r}")
        path = (folder / str(relative_path)).resolve()
        try:
            path.relative_to(folder)
        except ValueError:
            raise ValueError(f"Listing {listing_id!r} {category} image is outside its folder: {relative_path!r}") from None
        if not path.is_file() or path.suffix.casefold() not in IMAGE_SUFFIXES:
            raise FileNotFoundError(f"Listing {listing_id!r} {category} image does not exist or is unsupported: {relative_path!r}")
        return _image_url(path)

    def manifest_image_list(key):
        paths = image_manifest.get(key, [])
        if not isinstance(paths, list):
            raise ValueError(f"Listing {listing_id!r} image field {key!r} must be a list")
        return [
            url for url in (manifest_image_url(item, key) for item in paths)
            if url
        ]

    def manifest_document_list():
        paths = image_manifest.get("documents", [])
        if not isinstance(paths, list):
            raise ValueError(f"Listing {listing_id!r} image field 'documents' must be a list")
        documents = []
        for relative_path in paths:
            if not isinstance(relative_path, str):
                raise ValueError(f"Listing {listing_id!r} has an invalid document path: {relative_path!r}")
            if _LIVE_DATA.get() is not None:
                folder_name = image_manifest.get("folder")
                document = PurePosixPath(relative_path)
                if (not isinstance(folder_name, str) or not IMAGE_FOLDER_PATTERN.fullmatch(folder_name)
                        or "\\" in relative_path or document.is_absolute() or ".." in document.parts
                        or document.suffix.casefold() != ".pdf"):
                    raise ValueError(f"Listing {listing_id!r} has an invalid document path")
                documents.append(f"/static/img/HousesIMG/{quote(folder_name)}/{quote(relative_path, safe='/')}")
                continue
            folder = folder_path()
            path = (folder / relative_path).resolve()
            try:
                path.relative_to(folder)
            except ValueError:
                raise ValueError(f"Listing {listing_id!r} document is outside its folder: {relative_path!r}") from None
            if not path.is_file() or path.suffix.casefold() != ".pdf":
                raise FileNotFoundError(f"Listing {listing_id!r} PDF document does not exist: {relative_path!r}")
            documents.append(_image_url(path))
        return documents

    landing = manifest_image_url(image_manifest.get("landing"), "landing")
    interiors = manifest_image_list("interiors")
    floor_plans = manifest_image_list("floorPlans")
    gallery_paths = manifest_image_list("gallery")
    categorized_images = set(interiors) | set(floor_plans)
    if landing:
        categorized_images.add(landing)
    gallery = [landing] if landing else []
    gallery.extend(
        image for image in gallery_paths
        if image not in categorized_images and image not in gallery
    )
    return {
        "image": gallery[0] if gallery else "",
        "gallery": gallery,
        "interior_images": interiors,
        "floor_plan_images": floor_plans,
        "documents": manifest_document_list(),
    }


def _display_count(value):
    return "" if value is None or str(value).strip() == "" else str(value)


def load_listings():
    payload = _listing_payload()
    if payload.get("schemaVersion") != 1 or not isinstance(payload.get("listings"), list):
        raise ValueError("Unsupported listing data format")

    district_names = {
        district.split(" ", 1)[0]: district
        for district in SINGAPORE_DISTRICTS
    }
    listings = []
    listing_ids = set()

    for record in payload["listings"]:
        listing_id = record["id"]
        if listing_id in listing_ids:
            raise ValueError(f"Duplicate listing id: {listing_id}")
        listing_ids.add(listing_id)

        editorial = record.get("editorial") or {}
        editorial_is_verified = editorial.get("verified") is True
        has_editorial_content = bool(editorial)
        house_number = str(record.get("houseNumber", "")).strip()
        address = str(record.get("address", "")).strip()
        property_type = editorial.get("propertyType") or record.get("propertyType", "")
        condition = str(record.get("condition", "")).strip()
        tag = str(record.get("tag", "")).strip()
        listing_type = record.get("listingType")
        if listing_type == "rent":
            tag = "For rent"
        elif listing_type == "brand-new":
            tag = "Brand new"
        elif listing_type == "resale" and tag.casefold() == "brand new":
            tag = ""
        elif listing_type not in ("brand-new", "resale", "rent"):
            listing_type = "brand-new" if tag.casefold() == "brand new" else "resale"
        lister = str(record.get("lister") or "").strip()
        agent_name = lister if lister in AGENT_WHATSAPP_NUMBERS else ""
        is_launch = bool(record.get("isLaunch", False)) and record.get("listingType") not in ("resale", "rent")
        is_brand_new = listing_type == "brand-new"
        bedrooms = _display_count(record.get("bedrooms"))
        bathrooms = _display_count(record.get("bathrooms"))
        land_size = _format_area(record.get("landSizeSqft"))
        built_up = _format_area(record.get("builtUpSqft"))
        district_code = str(record.get("districtCode", "")).upper()
        location = district_names.get(district_code, district_code)
        name = record.get("address", "").strip() or record.get("displayName") or f"{house_number} {address}".strip()
        is_sentosa = (
            "sentosa" in f"{name} {location}".casefold()
            or (district_code == "D04" and address.casefold() == "cove drive")
        )
        price = _format_price(record.get("priceSgd"), record.get("priceText", ""))
        description = editorial.get("description", "")
        if not description:
            description = f"A {condition.lower()} {str(property_type).lower()} at {address}." if condition else f"A {str(property_type).lower()} at {address}."
        description_paragraphs = editorial.get("descriptionParagraphs") or [description]
        highlights = editorial.get("highlights", [])
        schools = editorial.get("schools", [])
        transport = editorial.get("transport", [])
        image_manifest = record.get("images")
        if record.get("listed") is not True and (
            not isinstance(image_manifest, dict)
            or not any(image_manifest.get(key) for key in ("landing", "interiors", "floorPlans", "gallery"))
        ):
            continue
        media = _listing_images(record)
        if not (media["image"] or media["gallery"] or media["interior_images"] or media["floor_plan_images"]) and record.get("listed") is not True:
            continue

        listings.append({
            "id": listing_id,
            "name": name,
            "location": location,
            "district_code": district_code,
            "address": address,
            "is_sentosa": is_sentosa,
            "type": property_type,
            "condition": condition,
            "tenure": record.get("tenure", ""),
            "price": price,
            "price_sgd": record.get("priceSgd"),
            "price_psf": None if listing_type == "rent" else record.get("pricePerSqft") if record.get("pricePerSqft") is not None else round(record["priceSgd"] / record["landSizeSqft"]) if record.get("priceSgd") and record.get("landSizeSqft") else None,
            "details": f"{bedrooms or '—'} beds  ·  {bathrooms or '—'} baths  ·  Land {land_size}",
            "description": description,
            "description_paragraphs": description_paragraphs,
            "land_size": land_size,
            "built_up": built_up,
            "top": record.get("top", ""),
            "features": ", ".join(highlights),
            "highlights": highlights,
            "schools": schools,
            "schools_list": "|".join(school.get("name", "") for school in schools),
            "transport": transport,
            "mrt": next((item.get("destination", "") for item in transport if "mrt" in item.get("destination", "").casefold()), ""),
            "facing": record.get("facing", ""),
            "developer": record.get("developer", ""),
            "lister": lister,
            "agent_name": agent_name,
            "agent_whatsapp_number": AGENT_WHATSAPP_NUMBERS.get(agent_name, ""),
            "collection": editorial.get("collection", ""),
            "note": editorial.get("note", ""),
            "floor_plan_description": editorial.get("floorPlanDescription", ""),
            "floors": editorial.get("floors"),
            "has_mezzanine": editorial.get("mezzanine", False),
            "frontage_meters": editorial.get("frontageMeters"),
            "width_meters": editorial.get("widthMeters"),
            "depth_meters": editorial.get("depthMeters"),
            "editorial_status": "verified" if editorial_is_verified else "draft" if has_editorial_content else "",
            "verification_notes": editorial.get("verificationNotes", []),
            "floor_plan": "",
            "video_url": editorial.get("videoUrl", ""),
            "is_launch": is_launch,
            "is_brand_new": is_brand_new,
            "is_rental": listing_type == "rent",
            "is_sold": record.get("isSold") is True,
            "is_listed": record.get("listed", True) is not False,
            "image": media["image"],
            "gallery": media["gallery"],
            "interior_images": media["interior_images"],
            "floor_plan_images": media["floor_plan_images"],
            "documents": media["documents"],
            "tag": tag,
            "is_featured": bool(record.get("isFeatured", False)),
        })

    return listings


@lru_cache(maxsize=1)
def _default_listings():
    return load_listings()


def _active_listings():
    live = _LIVE_DATA.get()
    if live is None:
        return _default_listings()
    if "normalized" not in live:
        live["normalized"] = load_listings()
    return live["normalized"]


LISTINGS = LocalProxy(_active_listings)

# LISTINGS = [
#     {
#         "name": "96 Farrer Road",
#         "location": "D10 Tanglin / Holland / Bukit Timah",
#         "type": "Detached House",
#         "tenure": "Freehold",
#         "price": "S$17,500,000",
#         "details": "5 ensuite bedrooms  ·  5 baths  ·  Land 4,224 sq ft",
#         "description": "A brand-new 2.5-storey detached home in Gallop Park Road with a private swimming pool, home lift and generous built-up space.",
#         "land_size": "4,224 sq ft",
#         "built_up": "7,250 sq ft",
#         "top": "June 2026",
#         "features": "5 ensuite bedrooms, home lift, swimming pool",
#         "parking": "3 cars on site; outside street parking available",
#         "schools": "Nanyang Primary within 1km; Raffles Girls' Primary and Singapore Chinese Girls within 1-2km",
#         "mrt": "550m to Botanic Gardens MRT",
#         "collection": "Gallop Park Road Collection: Plot 2 Semi-Detached House, Land 2,583 sq ft / Built-up approx. 5,231 sq ft, S$12.5 million.",
#         "note": "Information and measurements are approximate and subject to final survey; they do not form part of any offer, contract, or warranty.",
#         "image": "https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Featured",
#     },
#     {
#         "name": "Aster Penthouse",
#         "location": "D03 Alexandra / Commonwealth / Tiong Bahru",
#         "type": "Penthouse",
#         "price": "S$2,100,000",
#         "details": "3 beds  ·  2 baths  ·  1,840 sq ft",
#         "image": "https://images.unsplash.com/photo-1600607687920-4e2a09cf159d?auto=format&fit=crop&w=1200&q=85",
#         "tag": "New",
#     },
#     {
#         "name": "Cedar Ridge",
#         "location": "D28 Seletar / Yio Chu Kang",
#         "type": "Detached Bungalow",
#         "price": "S$1,750,000",
#         "details": "5 beds  ·  4 baths  ·  3,110 sq ft",
#         "image": "https://images.unsplash.com/photo-1600566753086-00f18fb6b3ea?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Private",
#     },
#     {
#         "name": "Maple Grove House",
#         "location": "D11 Newton / Novena / Watten Estate",
#         "type": "Detached House",
#         "tenure": "Freehold",
#         "price": "S$2,950,000",
#         "details": "4 beds  ·  3 baths  ·  2,680 sq ft",
#         "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Just listed",
#     },
#     {
#         "name": "Willow Lane",
#         "location": "D15 East Coast / Marine Parade",
#         "type": "Semi-Detached House",
#         "tenure": "Freehold",
#         "price": "S$1,980,000",
#         "details": "4 beds  ·  2 baths  ·  2,110 sq ft",
#         "image": "https://images.unsplash.com/photo-1600047509807-ba8f99d2cdde?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Just listed",
#     },
#     {
#         "name": "The Orchard",
#         "location": "D19 Serangoon / Kovan",
#         "type": "Terraced House",
#         "tenure": "Freehold",
#         "price": "S$895,000",
#         "details": "3 beds  ·  2 baths  ·  1,540 sq ft",
#         "image": "https://images.unsplash.com/photo-1600566753190-17f0baa2a6c3?auto=format&fit=crop&w=1200&q=85",
#         "tag": "New",
#     },
#     {
#         "name": "Ashwood Place",
#         "location": "D16 Bedok / Upper East Coast",
#         "type": "Detached Bungalow",
#         "tenure": "Freehold",
#         "price": "S$1,425,000",
#         "details": "5 beds  ·  3 baths  ·  2,940 sq ft",
#         "image": "https://images.unsplash.com/photo-1600585154526-990dced4db0d?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Just listed",
#     },
#     {
#         "name": "Linden Mews",
#         "location": "D20 Ang Mo Kio / Bishan / Thomson",
#         "type": "Townhouse",
#         "tenure": "Freehold",
#         "price": "S$1,675,000",
#         "details": "3 beds  ·  2 baths  ·  1,720 sq ft",
#         "image": "https://images.unsplash.com/photo-1600607687920-4e2a09cf159d?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Featured",
#     },
#     {
#         "name": "Rosewood Court",
#         "location": "D09 Orchard / River Valley",
#         "type": "Corner Terrace",
#         "tenure": "Freehold",
#         "price": "S$2,250,000",
#         "details": "4 beds  ·  3 baths  ·  2,280 sq ft",
#         "image": "https://images.unsplash.com/photo-1605146769289-440113cc3d00?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Featured",
#     },
#     {
#         "name": "Oakfield Manor",
#         "location": "D21 Upper Bukit Timah / Clementi Park",
#         "type": "Good Class Bungalow",
#         "tenure": "Freehold",
#         "price": "S$3,200,000",
#         "details": "6 beds  ·  4 baths  ·  3,680 sq ft",
#         "image": "https://images.unsplash.com/photo-1600607687920-4e2a09cf159d?auto=format&fit=crop&w=1200&q=85",
#         "tag": "New",
#     },
#     {
#         "name": "Elm Park House",
#         "location": "D14 Eunos / Geylang / Paya Lebar",
#         "type": "Terraced House",
#         "tenure": "Freehold",
#         "price": "S$1,350,000",
#         "details": "3 beds  ·  2 baths  ·  1,690 sq ft",
#         "image": "https://images.unsplash.com/photo-1600047509807-ba8f99d2cdde?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Featured",
#     },
#     {
#         "name": "Meadow View",
#         "location": "D23 Hillview / Dairy Farm / Bukit Batok",
#         "type": "Cluster House",
#         "tenure": "Freehold",
#         "price": "S$2,700,000",
#         "details": "5 beds  ·  4 baths  ·  3,250 sq ft",
#         "image": "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=1200&q=85",
#         "tag": "Featured",
#     },
#     {
#         "name": "Marina One Residence",
#         "location": "D01 Raffles Place / Marina Bay",
#         "type": "Luxury Apartment",
#         "tenure": "99-year Leasehold",
#         "price": "S$2,480,000",
#         "details": "2 beds  ·  2 baths  ·  1,120 sq ft",
#         "image": "https://images.unsplash.com/photo-1600607687939-ce8a6c25118c?auto=format&fit=crop&w=1200&q=85",
#         "tag": "New",
#     },
# ]


def page_context(active_page, **extra):
    path = request.path
    if path != "/" and not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        path += "/"
    return {
        "active_page": active_page,
        "nav_items": NAV_ITEMS,
        "site_url": SITE_URL,
        "canonical_url": f"{SITE_URL}{path}",
        **extra,
    }

@app.context_processor
def shared_property_context():
    listed_properties = [listing for listing in LISTINGS if listing.get("is_listed") and not listing.get("is_sold") and not listing.get("is_rental")]
    featured_property_image = next((listing["image"] for listing in listed_properties if listing["image"]), "")
    return {"featured_listings": listed_properties, "featured_property_image": featured_property_image}


@app.route("/listing-manager-preview")
def listing_manager_preview():
    return render_template(
        "listing_manager_preview.html",
        **page_context(
            "accounts",
            districts=SINGAPORE_DISTRICTS,
            property_types=PROPERTY_TYPES,
        ),
    )


@app.route("/")
def home():
    available_listings = [listing for listing in reversed(LISTINGS) if listing.get("is_listed") and not listing.get("is_sold") and not listing.get("is_rental")]
    gcb_listings = [listing for listing in available_listings if listing["type"] == "Good Class Bungalow"]
    sentosa_listings = [listing for listing in available_listings if listing["is_sentosa"]]
    dedicated_listing_ids = {listing["id"] for listing in gcb_listings + sentosa_listings}
    general_listings = [listing for listing in available_listings if listing["id"] not in dedicated_listing_ids]
    launch_listings = [listing for listing in general_listings if listing.get("is_launch")]
    brand_new_listings = [
        listing for listing in general_listings
        if listing.get("is_brand_new") and listing["type"] in LANDED_TYPES
    ]
    carousel_candidates = [listing for listing in brand_new_listings if listing.get("image")]
    featured = [listing for listing in carousel_candidates if listing.get("is_featured")]
    fallback = sorted(
        (listing for listing in carousel_candidates
         if not listing.get("is_featured") and listing["price_sgd"] is not None),
        key=lambda listing: int(listing["price_sgd"]),
        reverse=True,
    )
    carousel_listings = (featured + fallback)[:4]
    just_listed = [
        listing for listing in general_listings
        if not listing.get("is_brand_new")
    ][:4]
    return render_template(
        "index.html",
        **page_context("home", launch_listings=launch_listings, brand_new_listings=brand_new_listings, carousel_listings=carousel_listings, just_listed_listings=just_listed, gcb_listings=gcb_listings, sentosa_listings=sentosa_listings),
    )


@app.route("/all-listings")
def listings():
    districts = SINGAPORE_DISTRICTS
    property_types = PROPERTY_TYPES
    selected_districts = request.args.getlist("district")
    selected_category = request.args.get("category", "").strip().casefold()
    selected_area = request.args.get("area", "").strip().casefold()
    selected_types = request.args.getlist("type")
    if selected_category == "condo" and not selected_types:
        selected_types = ["Condominium"]
    sale_status = request.args.get("status", "").strip().casefold()
    query = request.args.get("q", "").strip()
    selected_school = request.args.get("school", "").strip()
    selected_mrt = request.args.get("mrt", "").strip()
    category_types = LANDED_TYPES if selected_category == "landed" else CONDO_TYPES if selected_category == "condo" else None
    filtered_listings = [listing for listing in LISTINGS if listing.get("is_listed") and not listing.get("is_rental") and (not selected_districts or listing["location"] in selected_districts) and (not selected_types or listing["type"] in selected_types) and (not category_types or listing["type"] in category_types) and (sale_status != "resale" or not listing.get("is_brand_new")) and (sale_status != "brand-new" or listing.get("is_brand_new")) and (not query or query.casefold() in " ".join(str(value) for value in listing.values()).casefold()) and (not selected_school or selected_school.casefold() in [school.casefold() for school in listing.get("schools_list", "").split("|")]) and (not selected_mrt or selected_mrt.casefold() in listing.get("mrt", "").casefold())]
    if selected_area == "sentosa":
        filtered_listings = [listing for listing in filtered_listings if listing["is_sentosa"]]
    if selected_category == "landed" and sale_status == "brand-new":
        filtered_listings = [listing for listing in filtered_listings
                             if listing["type"] != "Good Class Bungalow" and not listing["is_sentosa"]]
    return render_template("listings.html", **page_context("listings", listings=filtered_listings, districts=districts, property_types=property_types, selected_districts=selected_districts, selected_types=selected_types, selected_category=selected_category, selected_area=selected_area, query=query, selected_school=selected_school, selected_mrt=selected_mrt, sale_status=sale_status))


@app.route("/landed-properties-for-sale")
def landed_properties():
    landed_listings = [
        listing for listing in LISTINGS
        if listing.get("is_listed") and not listing.get("is_rental") and listing["type"] in LANDED_TYPES
    ]
    return render_template(
        "listings.html",
        **page_context(
            "listings",
            listings=landed_listings,
            districts=SINGAPORE_DISTRICTS,
            property_types=PROPERTY_TYPES,
            selected_districts=[],
            selected_types=sorted(LANDED_TYPES),
            selected_category="landed",
            query="",
            selected_school="",
            selected_mrt="",
            sale_status="",
            seo_landing=True,
            seo_title="Landed Property for Sale in Singapore | SS Property",
            seo_description="Browse landed homes for sale in Singapore, including terrace houses, semi-detached homes, detached houses and Good Class Bungalows.",
            seo_heading="Landed Property for Sale in Singapore",
            seo_intro="Explore Singapore landed homes for sale, from terrace and semi-detached houses to detached homes and Good Class Bungalows. Browse current listings by district, property type and asking price.",
        ),
    )


@app.route("/good-class-bungalows")
def good_class_bungalows():
    gcb_listings = [
        listing for listing in LISTINGS
        if listing.get("is_listed") and not listing.get("is_rental") and listing["type"] == "Good Class Bungalow"
    ]
    return render_template(
        "listings.html",
        **page_context(
            "listings",
            listings=gcb_listings,
            districts=SINGAPORE_DISTRICTS,
            property_types=PROPERTY_TYPES,
            selected_districts=[],
            selected_types=["Good Class Bungalow"],
            selected_category="gcb",
            query="",
            selected_school="",
            selected_mrt="",
            sale_status="",
            seo_landing=True,
            seo_title="Good Class Bungalows for Sale in Singapore | SS Property",
            seo_description="Explore current Good Class Bungalow (GCB) listings in Singapore. Contact SS Property for details on exclusive landed homes and private viewings.",
            seo_heading="Good Class Bungalows for Sale in Singapore",
            seo_intro="Explore Good Class Bungalow (GCB) listings in Singapore, with property details and viewing enquiries. Speak with SS Property about buying or selling an exclusive landed home.",
        ),
    )


@app.route("/new-launches")
def launches():
    launch_listings = [
        listing for listing in LISTINGS
        if listing.get("is_listed") and not listing.get("is_rental") and (listing.get("is_launch") or listing.get("is_brand_new"))
    ]
    districts = SINGAPORE_DISTRICTS
    property_types = PROPERTY_TYPES
    selected_districts = request.args.getlist("district")
    launch_category = request.args.get("category", "").strip().casefold()
    selected_types = request.args.getlist("type")
    if launch_category == "condo" and not selected_types:
        selected_types = ["Condominium"]
    query = request.args.get("q", "").strip()
    category_types = LANDED_TYPES if launch_category == "landed" else CONDO_TYPES if launch_category == "condo" else None
    filtered_listings = [listing for listing in launch_listings if (not selected_districts or listing["location"] in selected_districts) and (not selected_types or listing["type"] in selected_types) and (not category_types or listing["type"] in category_types) and (not query or query.casefold() in " ".join(str(value) for value in listing.values()).casefold())]
    return render_template("listings.html", **page_context("launches", listings=filtered_listings, districts=districts, property_types=property_types, selected_districts=selected_districts, selected_types=selected_types, query=query, launch_category=launch_category))


@app.route("/for-rent")
def for_rent():
    selected_districts = request.args.getlist("district")
    selected_types = request.args.getlist("type")
    query = request.args.get("q", "").strip()
    rentals = [
        listing for listing in LISTINGS
        if listing.get("is_listed") and listing.get("is_rental")
        and (not selected_districts or listing["location"] in selected_districts)
        and (not selected_types or listing["type"] in selected_types)
        and (not query or query.casefold() in " ".join(str(value) for value in listing.values()).casefold())
    ]
    return render_template("listings.html", **page_context("rent", listings=rentals, districts=SINGAPORE_DISTRICTS, property_types=PROPERTY_TYPES, selected_districts=selected_districts, selected_types=selected_types, query=query))


@app.route("/search-by-school")
def search_by_school():
    query = request.args.get("q", "").strip()
    schools = [school for school in SCHOOLS if not query or query.casefold() in school.casefold()]
    return render_template("school_search.html", **page_context("school-search", schools=schools, query=query))


@app.route("/search-by-mrt")
def search_by_mrt():
    query = request.args.get("q", "").strip()
    lines = []
    for line in MRT_LINES:
        stations = [station for station in line["stations"] if not query or query.casefold() in station.casefold()]
        if stations:
            lines.append({**line, "stations": stations})
    total_stations = sum(len(line["stations"]) for line in lines)
    return render_template("mrt_search.html", **page_context("mrt-search", lines=lines, query=query, total_stations=total_stations))


@app.route("/property/<path:property_name>")
def property_detail(property_name):
    listing = next((item for item in LISTINGS if item.get("is_listed") and (item["id"] == property_name or item["name"] == property_name)), None)
    if listing is None:
        return "Property not found", 404
    photos = list(dict.fromkeys(
        image for image in [*listing.get("gallery", []), *listing.get("interior_images", [])]
        if image != listing.get("image")
    ))
    listing_url = f"{SITE_URL}/property/{quote(listing['id'], safe='')}/"
    absolute_image = ""
    if listing.get("image"):
        absolute_image = listing["image"] if listing["image"].startswith(("http://", "https://")) else f"{SITE_URL}{listing['image']}"
    return render_template(
        "property_detail.html",
        **page_context(
            "listings",
            listing=listing,
            photos=photos,
            listing_url=listing_url,
            absolute_image=absolute_image,
        ),
    )


@app.route("/services")
def services():
    return render_template("services.html", **page_context("services", services=[
        {"number": "01", "eyebrow": "For buyers", "title": "Find a home that fits your life.", "text": "A focused search shaped around your priorities. Compare suitable homes, understand the market and make your next move with a clear plan.", "link_endpoint": "buy_with_us", "link_label": "Explore buying"},
        {"number": "02", "eyebrow": "For sellers", "title": "Bring your property to the right people.", "text": "Thoughtful pricing, considered presentation and purposeful marketing—supported by clear advice from the first conversation to completion.", "link_endpoint": "sell_with_us", "link_label": "Explore selling"},
        {"number": "03", "eyebrow": "For landlords", "title": "Make leasing feel simpler.", "text": "Practical support to help you prepare, market and lease your property, while finding tenants who are the right fit.", "link_endpoint": "contact", "link_label": "Talk to our team"},
    ]))


@app.route("/buy-with-us")
def buy_with_us():
    return render_template("buy_with_us.html", **page_context("services"))


@app.route("/sell-with-us")
def sell_with_us():
    return render_template("sell_with_us.html", **page_context("services"))


@app.route("/home-valuation")
def home_valuation():
    return render_template("home_valuation.html", **page_context("services", property_types=PROPERTY_TYPES))


@app.route("/resources")
def resources():
    return render_template("resources.html", **page_context("resources"))


@app.route("/resources/market-trends")
def market_trends():
    return render_template("resource_collection.html", **page_context("market-trends", eyebrow="SS Property / Resources", heading="Market <em>trends.</em>", intro="A practical view of the signals buyers and sellers watch when assessing Singapore property.", articles=[
        {"title": "Private residential property index", "text": "Official data on prices, rentals, vacancy and supply in Singapore's private residential market.", "source": "Urban Redevelopment Authority", "image_credit": "Image: Urban Redevelopment Authority", "image": "https://isomer-user-content.by.gov.sg/467/eb9d7819-ed32-43b2-897d-2a11a9d19158/IMG01.jpg", "url": "https://www.ura.gov.sg/property-data/private-residential-properties/"},
        {"title": "Prices and rentals", "text": "URA's latest quarterly chart for private residential prices and rentals.", "source": "Urban Redevelopment Authority", "image_credit": "Chart: Urban Redevelopment Authority", "image": "https://isomer-user-content.by.gov.sg/467/76d9451c-8062-43c7-aef1-1de9a6908575/IMG02.jpg", "url": "https://www.ura.gov.sg/news/media/pr26-57/"},
        {"title": "New launches and take-up", "text": "Official data on developer launches and sales of private residential homes.", "source": "Urban Redevelopment Authority", "image_credit": "Chart: Urban Redevelopment Authority", "image": "https://isomer-user-content.by.gov.sg/467/5b462fce-0162-446b-8da9-15553173ec18/IMG04.jpg", "url": "https://www.ura.gov.sg/news/media/pr26-57/"},
    ]))


@app.route("/resources/news-articles")
def news_articles():
    return render_template("resource_collection.html", **page_context("news-articles", eyebrow="SS Property / Resources", heading="News <em>articles.</em>", intro="Property news and explainers to help you follow developments that may affect your next move.", articles=[
        {"title": "Release of Q2 2026 real estate statistics", "text": "URA's official release covering prices, rentals, supply and private residential transactions.", "source": "Urban Redevelopment Authority", "image_credit": "Chart: Urban Redevelopment Authority", "image": "https://isomer-user-content.by.gov.sg/467/ffc0ec55-8891-48e3-b858-70f9404448b8/IMG05.jpg", "url": "https://www.ura.gov.sg/news/media/pr26-57/"},
        {"title": "URA media releases", "text": "Official planning, development and property-market announcements from URA.", "source": "Urban Redevelopment Authority", "image_credit": "Image: Urban Redevelopment Authority", "image": "https://isomer-user-content.by.gov.sg/467/eb9d7819-ed32-43b2-897d-2a11a9d19158/IMG01.jpg", "url": "https://www.ura.gov.sg/news/media/"},
        {"title": "Shorter waiting times for Toa Payoh and Sin Ming BTO flats", "text": "CNA reporting on planned BTO projects with waiting times under three years.", "source": "CNA", "image_credit": "Image: CNA", "image": "https://dam.mediacorp.sg/image/upload/s--LABtXPfr--/f_auto,q_auto/c_fill,g_center,h_598,w_747/v1/mediacorp/cna/image/2026/08/30/tp.png?itok=fKm7PqzE", "url": "https://www.channelnewsasia.com/singapore/1200-bto-flats-toay-payoh-sin-ming-shorter-waiting-times-6350066"},
    ]))


@app.route("/resources/postal-districts")
def postal_districts():
    return render_template("postal_districts.html", **page_context("resources", districts=SINGAPORE_DISTRICTS))


@app.route("/resources/loan-calculator")
def loan_calculator():
    return render_template("loan_calculator.html", **page_context("loan-calculator"))


def parse_price(price_text):
    digits = "".join(char for char in price_text if char.isdigit())
    return int(digits) if digits else None


def listing_category(property_type):
    if property_type in LANDED_TYPES:
        return "landed"
    if property_type in CONDO_TYPES:
        return "condo"
    return "hdb"


@app.route("/resources/property-value-calculator")
def property_value_calculator():
    priced_listings = [
        {**listing, "category": listing_category(listing["type"])}
        for listing in sorted(LISTINGS, key=lambda listing: parse_price(listing["price"]) or 0)
        if parse_price(listing["price"]) and not listing.get("is_sold") and not listing.get("is_rental")
    ]
    return render_template("property_value_calculator.html", **page_context("resources", districts=SINGAPORE_DISTRICTS, psf_benchmarks=_site_json("psf_benchmarks"), listings=priced_listings, parse_price=parse_price))


@app.route("/resources/property-types")
def property_types_resource():
    property_groups = [
        {"title": "Landed properties", "description": "Private homes with their own land, offering more space and independence.", "types": [
            {"name": "Terraced House", "description": "A landed home joined to neighbouring houses on both sides."},
            {"name": "Inter-Terrace House", "description": "A terrace home positioned between two neighbouring houses."},
            {"name": "Corner Terrace", "description": "An end-unit terrace with more land and additional natural light."},
            {"name": "Semi-Detached House", "description": "A landed home joined to one neighbouring house only."},
            {"name": "Detached House", "description": "A standalone landed home with space on all sides."},
            {"name": "Detached Bungalow", "description": "A larger standalone home on its own plot of land."},
            {"name": "Good Class Bungalow", "description": "Singapore's most exclusive bungalow category, subject to planning rules."},
            {"name": "Cluster House", "description": "A landed-style home within a shared private development."},
            {"name": "Strata Landed", "description": "A landed-style property held under strata ownership."},
        ]},
        {"title": "Apartments & condominiums", "description": "Private residences in shared developments, often with facilities and security.", "types": [
            {"name": "Apartment", "description": "A private home in a low- or mid-rise residential building."},
            {"name": "Condominium", "description": "A private development that commonly includes shared facilities."},
            {"name": "Luxury Apartment", "description": "A premium apartment with higher-end finishes and location."},
            {"name": "Penthouse", "description": "A larger, often top-floor apartment with elevated views."},
            {"name": "Serviced Residence", "description": "A furnished residence with hotel-style services and conveniences."},
        ]},
        {"title": "HDB homes", "description": "Singapore's public-housing options for eligible buyers and households.", "types": [
            {"name": "HDB Flat", "description": "A public-housing home built by the Housing & Development Board."},
            {"name": "HDB Apartment", "description": "An HDB home with an apartment-style layout in a public estate."},
            {"name": "Executive Condominium", "description": "A hybrid housing option with private-condominium features."},
        ]},
    ]
    return render_template("property_types.html", **page_context("resources", property_groups=property_groups))


@app.route("/about-us")
def about():
    return render_template("about.html", **page_context("about"))


@app.route("/our-people")
def our_people():
    return render_template("about.html", **page_context("our-people"))


@app.route("/contact")
def contact():
    return render_template("contact.html", **page_context("contact"))


LEGAL_PAGES = {
    "disclaimer": {
        "eyebrow": "Legal information",
        "title": "Disclaimer",
        "intro": "Please read these terms before relying on information published on this website.",
        "sections": [
            {"title": "General information", "text": "The information on this website is provided for general reference only. It is not legal, financial, tax, property or investment advice, and should not be relied on as a substitute for independent professional advice."},
            {"title": "Property details", "text": "Property descriptions, measurements, prices, availability, images and other details are believed to be accurate when published, but may change without notice. They are subject to contract, final verification and the seller's approval."},
            {"title": "No offer or warranty", "text": "Nothing on this website constitutes an offer, representation or warranty. Prospective purchasers and tenants should carry out their own inspections, enquiries and due diligence before making any decision."},
            {"title": "External content", "text": "Links and embedded content from third-party websites are provided for convenience. We are not responsible for their availability, content, privacy practices or accuracy."},
        ],
    },
    "privacy_policy": {
        "eyebrow": "Legal information",
        "title": "Privacy Policy",
        "intro": "This policy explains how personal information provided through this website is handled.",
        "sections": [
            {"title": "Information we collect", "text": "We may collect your name, email address, telephone number, property preferences and the contents of enquiries you send through the website."},
            {"title": "How we use information", "text": "We use this information to respond to enquiries, provide requested property services, communicate relevant updates and improve our website and services."},
            {"title": "Sharing and retention", "text": "Information is shared only where reasonably necessary to provide our services, meet legal obligations or work with trusted service providers. We retain it only for as long as necessary for these purposes or as required by law."},
            {"title": "Cookies and external services", "text": "This website may use cookies and embedded third-party services. Those providers may collect information under their own privacy policies."},
        ],
    },
    "data_protection": {
        "eyebrow": "Legal information",
        "title": "Data Protection",
        "intro": "We take reasonable steps to protect personal data entrusted to us.",
        "sections": [
            {"title": "Safeguarding personal data", "text": "We use reasonable administrative, technical and physical safeguards to protect personal data from unauthorised access, collection, use, disclosure, copying, modification or disposal."},
            {"title": "Your choices", "text": "You may ask about the personal data we hold about you, request correction of inaccurate information or withdraw consent for certain uses, subject to applicable legal and contractual requirements."},
            {"title": "Marketing communications", "text": "You may opt out of marketing communications at any time by contacting us through the Contact page or using any unsubscribe option provided in the communication."},
            {"title": "Policy updates", "text": "We may update these notices from time to time. The version published on this website applies from its publication date."},
        ],
    },
}


def render_legal_page(page_name):
    return render_template("legal_page.html", **page_context("", **LEGAL_PAGES[page_name]))


@app.route("/disclaimer")
def disclaimer():
    return render_legal_page("disclaimer")


@app.route("/privacy-policy")
def privacy_policy():
    return render_legal_page("privacy_policy")


@app.route("/data-protection")
def data_protection():
    return render_legal_page("data_protection")


if __name__ == "__main__":
    app.run(debug=True)
