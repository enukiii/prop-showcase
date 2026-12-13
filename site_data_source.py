"""Optional build-time source of site data: the serverless API instead of local JSON files."""

import json
import os
import urllib.request
from urllib.parse import urlsplit

SITE_DATA_NAMES = ("schools", "mrt_lines", "psf_benchmarks")


def fetch_export():
    url = os.environ.get("SITE_DATA_API_URL", "").strip()
    if not url:
        return None
    token = os.environ.get("BUILD_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BUILD_API_TOKEN must be set when SITE_DATA_API_URL is set")
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
        raise RuntimeError("SITE_DATA_API_URL must use https")
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))
    listings = data.get("listings") if isinstance(data, dict) else None
    if (
        not isinstance(listings, dict)
        or listings.get("schemaVersion") != 1
        or not isinstance(listings.get("listings"), list)
        or not listings["listings"]
    ):
        raise RuntimeError("The site data API returned no listings; refusing to build from it")
    site_data = data.get("siteData")
    if not isinstance(site_data, dict) or any(name not in site_data for name in SITE_DATA_NAMES):
        raise RuntimeError("The site data API did not return all reference data sets")
    return data
