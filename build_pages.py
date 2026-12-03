import re
import shutil
from pathlib import Path
from urllib.parse import quote

from app import LISTINGS, app


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "site"
BASE_PATH = "/prop-showcase"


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
    return re.sub(
        r"""url\((?P<quote>["'])/(?!/|prop-showcase/)""",
        rf"url(\g<quote>{BASE_PATH}/",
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


def build():
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)
    shutil.copytree(ROOT / "static", OUTPUT / "static")

    written = []
    with app.test_client() as client:
        for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
            if rule.endpoint == "static" or "<" in rule.rule:
                continue
            if "GET" not in rule.methods:
                continue
            written.append(export_page(client, rule.rule))

        for listing in LISTINGS:
            if not listing.get("is_listed"):
                continue
            listing_id = quote(listing["id"], safe="")
            request_path = f"/property/{listing_id}"
            written.append(export_page(client, request_path, request_path))

    print(f"Built {len(written)} pages and copied static assets to {OUTPUT}")


if __name__ == "__main__":
    build()
