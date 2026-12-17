import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from app import LISTINGS, SITE_URL, app
from public_site import live_data


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "site"
BASE_PATH = "" if (ROOT / "CNAME").is_file() else "/prop-showcase"
PAGES_MANIFEST = ROOT / ".github" / "pages-generated-files.txt"


def output_path(route_path):
    if route_path == "/":
        return OUTPUT / "index.html"
    return OUTPUT / route_path.strip("/") / "index.html"


def add_base_path(html):
    html = re.sub(
        r"""(?P<prefix>\b(?:href|src|action|poster)\s*=\s*["'])/(?!/|prop-showcase/)""",
        rf"\g<prefix>{BASE_PATH}/",
        html,
        flags=re.IGNORECASE,
    )
    html = re.sub(
        r"""url\((?P<quote>["'])/(?!/|prop-showcase/)""",
        rf"url(\g<quote>{BASE_PATH}/",
        html,
        flags=re.IGNORECASE,
    )

    def add_route_slash(match):
        url = match.group("url")
        last_segment = url.rsplit("/", 1)[-1]
        if (
            url.startswith(f"{BASE_PATH}/static/")
            or url.endswith("/")
            or "." in last_segment
        ):
            return match.group(0)
        return f"{match.group('prefix')}{url}/{match.group('suffix') or ''}"

    route_pattern = (
        rf"""(?P<prefix>\b(?:href|action)\s*=\s*["'])(?P<url>{re.escape(BASE_PATH)}/[^"'?#]*)"""
        if BASE_PATH
        else r"""(?P<prefix>\b(?:href|action)\s*=\s*["'])(?P<url>/(?!/)[^"'?#]*)"""
    )
    return re.sub(
        route_pattern + r"""(?P<suffix>[?#][^"']*)?""",
        add_route_slash,
        html,
        flags=re.IGNORECASE,
    )


def export_page(client, route_path, request_path=None):
    response = client.get(request_path or route_path)
    if response.status_code != 200:
        raise RuntimeError(
            f"Could not render {request_path or route_path}: HTTP {response.status_code}"
        )
    destination = output_path(route_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    rendered = add_base_path(response.get_data(as_text=True))
    destination.write_text(rendered, encoding="utf-8")
    return destination


def export_snapshot_page(client, route_path, refresh=False):
    destination = export_page(client, route_path)
    if not refresh:
        return destination
    html = destination.read_text(encoding="utf-8")
    scripts = add_base_path(
        '<script src="/manager/config.js" defer></script>\n'
        '<script src="/static/public-site.js?v=6" defer></script>\n'
    )
    if route_path != "/":
        html = html.replace(
            "<main>",
            '<main><div class="home-live-status" data-live-snapshot-status role="status" hidden>'
            '<span>Live listings could not be refreshed. Showing the last published version.</span>'
            ' <a href="">Try again</a></div>',
            1,
        )
        html = html.replace("<main>", '<main data-live-snapshot>', 1)
    html = html.replace("</head>", scripts + "</head>", 1)
    html = re.sub(r"^[ \t]+$", "", html, flags=re.MULTILINE)
    destination.write_text(html, encoding="utf-8")
    return destination


def export_home_page(client):
    return export_snapshot_page(client, "/", refresh=True)


def export_live_shell(route_path):
    destination = output_path(route_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#151515">
<title>SS Property | Property listings</title>
<link rel="stylesheet" href="/static/styles.css">
<link rel="stylesheet" href="/static/live-page-loader.css?v=2">
<script src="/manager/config.js" defer></script>
<script src="/static/public-site.js?v=6" defer></script>
</head><body class="live-page-loading"><main class="live-loader-page">
<section class="live-loader-card" data-live-page-status data-state="loading" role="status" aria-live="polite" aria-busy="true">
<div class="live-loader-brand"><span class="live-loader-monogram" aria-hidden="true">SS</span><span>SS PROPERTY</span></div>
<span class="live-loader-spinner" aria-hidden="true"></span>
<p class="live-loader-eyebrow">LIVE PROPERTY COLLECTION</p>
<h1>Preparing your property page.</h1>
<p class="live-loader-message" data-live-page-message>Loading the latest listings, images and details...</p>
<div class="live-loader-skeleton" aria-hidden="true"><span></span><span></span><span></span></div>
<a class="live-loader-retry" data-live-page-retry href="" hidden>Try again</a>
</section>
<noscript><p class="live-loader-noscript">JavaScript is required to display live property information.</p></noscript>
</main></body></html>"""
    destination.write_text(add_base_path(html), encoding="utf-8")
    return destination


def publish_root_pages(pages):
    previous_pages = []
    if PAGES_MANIFEST.exists():
        previous_pages = [
            line.strip()
            for line in PAGES_MANIFEST.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    root = ROOT.resolve()
    for relative_path in previous_pages:
        destination = (ROOT / relative_path).resolve()
        try:
            destination.relative_to(root)
        except ValueError:
            raise ValueError(f"Generated page path escapes the repository: {relative_path}") from None
        if destination.is_file():
            destination.unlink()
        parent = destination.parent
        while parent != root:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    current_pages = []
    for page in pages:
        relative_path = page.relative_to(OUTPUT)
        destination = ROOT / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(page, destination)
        current_pages.append(relative_path.as_posix())

    PAGES_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    PAGES_MANIFEST.write_text(
        "\n".join(sorted(current_pages)) + "\n",
        encoding="utf-8",
    )


def write_search_files(pages):
    namespace = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", namespace)
    sitemap = ET.Element(f"{{{namespace}}}urlset")
    for page in pages:
        relative_path = page.relative_to(OUTPUT).as_posix()
        if relative_path in ("listing-manager-preview/index.html", "manager/index.html", "property/index.html"):
            continue
        if relative_path == "index.html":
            route = "/"
        elif relative_path.endswith("/index.html"):
            route = f"/{relative_path[:-len('index.html')]}"
        else:
            continue
        url = ET.SubElement(sitemap, f"{{{namespace}}}url")
        ET.SubElement(url, f"{{{namespace}}}loc").text = f"{SITE_URL}{route}"

    sitemap_path = OUTPUT / "sitemap.xml"
    ET.ElementTree(sitemap).write(sitemap_path, encoding="utf-8", xml_declaration=True)
    robots_path = OUTPUT / "robots.txt"
    robots_path.write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )
    return [sitemap_path, robots_path]


def export_manager(client):
    destination = OUTPUT / "manager"
    destination.mkdir(parents=True, exist_ok=True)
    empty = {"listings": {"schemaVersion": 1, "listings": []},
             "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
    with live_data(empty):
        pages = [export_page(client, "/manager", "/listing-manager-preview")]
    url = os.environ.get("SITE_DATA_API_URL", "").strip()
    origin = ""
    if url:
        parts = urlsplit(url)
        if (not parts.hostname or parts.username or parts.password
                or (parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")))):
            raise ValueError("SITE_DATA_API_URL must use HTTPS and must not contain credentials")
        origin = f"{parts.scheme}://{parts.netloc}"
    config = destination / "config.js"
    config.write_text(
        f"window.MANAGER_API_ORIGIN = {json.dumps(origin)};\n"
        f"window.SITE_BASE_PATH = {json.dumps(BASE_PATH)};\n",
        encoding="utf-8",
    )
    pages.append(config)
    return pages


def build():
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)
    shutil.copytree(ROOT / "static", OUTPUT / "static")

    written = []
    empty = {"listings": {"schemaVersion": 1, "listings": []},
             "siteData": {"schools": [], "mrt_lines": [], "psf_benchmarks": {}}}
    with app.test_client() as client:
        for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
            if rule.endpoint == "static" or "<" in rule.rule:
                continue
            if "GET" not in rule.methods:
                continue
            if rule.endpoint == "listing_manager_preview":
                with live_data(empty):
                    written.append(export_page(client, rule.rule))
            else:
                refresh = rule.endpoint in {
                    "home", "listings", "landed_properties", "good_class_bungalows",
                    "launches", "for_rent", "search_by_school", "search_by_mrt",
                }
                written.append(export_snapshot_page(client, rule.rule, refresh=refresh))

        for listing in LISTINGS:
            if not listing.get("is_listed"):
                continue
            listing_id = quote(listing["id"], safe="")
            request_path = f"/property/{listing_id}"
            written.append(export_snapshot_page(client, request_path, refresh=True))

        written.append(export_live_shell("/property"))
        written.extend(export_manager(client))

    not_found = OUTPUT / "404.html"
    not_found.write_text(add_base_path("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Page not found</title>
<link rel="stylesheet" href="/static/styles.css">
<script src="/static/property-fallback.js" defer></script></head>
<body><main><h1>Page not found</h1><p>This page could not be found.</p></main></body></html>"""), encoding="utf-8")
    written.append(not_found)

    css_link_pattern = re.compile(
        r"""<link\b[^>]*\bhref=["'](?P<url>[^"']+\.css(?:\?[^"']*)?)["']""",
        re.IGNORECASE,
    )
    internal_url_pattern = re.compile(
        r"""\b(?:href|src|action|poster)=["'](?P<url>[^"']+)["']""",
        re.IGNORECASE,
    )
    css_prefix = f"{BASE_PATH}/static/"
    for page in written:
        if page.suffix != ".html":
            continue
        html = page.read_text(encoding="utf-8")
        relative_page = page.relative_to(OUTPUT)
        if re.search(r"\{%|\{\{", html):
            raise RuntimeError(f"Generated page contains unrendered Jinja syntax: {relative_page}")

        css_urls = [match.group("url") for match in css_link_pattern.finditer(html)]
        local_css_urls = [url for url in css_urls if url.startswith(css_prefix)]
        if not local_css_urls:
            raise RuntimeError(f"Generated page has no local stylesheet links: {relative_page}")
        for url in local_css_urls:
            css_path = OUTPUT / url[len(BASE_PATH) + 1:].split("?", 1)[0]
            if not css_path.is_file():
                raise FileNotFoundError(f"Generated stylesheet does not exist: {css_path}")

        for match in internal_url_pattern.finditer(html):
            url = match.group("url")
            if not url.startswith("/") or url.startswith("//"):
                continue
            path = urlsplit(url).path
            if BASE_PATH:
                if path != BASE_PATH and not path.startswith(f"{BASE_PATH}/"):
                    continue
                site_path = path[len(BASE_PATH):] or "/"
            else:
                site_path = path
            if site_path == "/":
                target = OUTPUT / "index.html"
            else:
                relative_target = unquote(site_path.lstrip("/"))
                target = (OUTPUT / relative_target).resolve()
                try:
                    target.relative_to(OUTPUT.resolve())
                except ValueError:
                    raise ValueError(f"Generated URL escapes the site output: {match.group('url')}") from None
                if target.is_dir():
                    target /= "index.html"
                elif not target.is_file() and not Path(relative_target).suffix:
                    target /= "index.html"
            if not target.is_file():
                raise FileNotFoundError(
                    f"Generated URL has no output file: {relative_page} -> {match.group('url')}"
                )

    written.extend(write_search_files(written))
    publish_root_pages(written)
    print(f"Built {len(written)} pages in {OUTPUT} and published them to the repository root")


if __name__ == "__main__":
    build()
