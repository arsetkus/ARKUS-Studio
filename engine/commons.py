"""Search Wikimedia Commons and save media with source and license information."""
import json
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.error import URLError
from urllib.parse import unquote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .library import kind_for, store_media
from .project import MAX_ASSET, ProjectError

API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "ARKUS-Video-Engine/1.0 local asset browser (https://www.mediawiki.org/wiki/API:Imageinfo)"
PROPS = {"format": "json", "formatversion": 2, "action": "query", "prop": "imageinfo",
         "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 320,
         "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Attribution"}
MEDIA_HOSTS = {"upload.wikimedia.org", "thumb.wikimedia.org"}
LICENSE = re.compile(r"(?:(?:CC BY(?:-SA)?)(?: [0-9.]+(?: [A-Z]{2})?)?|CC0(?: 1\.0)?|Public domain|PDM)",
                     re.IGNORECASE)


def safe_url(value, hosts, prefix="/"):
    if not isinstance(value, str):
        return ""
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.netloc in hosts and url.path.startswith(prefix):
            return urlunsplit(("https", url.netloc, url.path, "", ""))
    except ValueError:
        pass
    return ""


class WikimediaRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        host = urlsplit(request.full_url).netloc
        if not safe_url(newurl, MEDIA_HOSTS if host in MEDIA_HOSTS else {host}):
            raise URLError("Redirect outside Wikimedia")
        return super().redirect_request(request, fp, code, message, headers, newurl)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value, limit=200):
    parser = PlainText()
    parser.feed(value if isinstance(value, str) else "")
    return " ".join(" ".join(parser.parts).split())[:limit]


def request(url):
    return build_opener(WikimediaRedirects()).open(Request(url, headers={"User-Agent": USER_AGENT}), timeout=18)


def fetch_pages(params):
    try:
        with request(f"{API}?{urlencode({**PROPS, **params})}") as response:
            payload = json.loads(response.read(2 * 1024 * 1024 + 1))
        if "error" in payload:
            raise ValueError("Commons query error")
        return payload.get("query", {}).get("pages", [])
    except (OSError, ValueError) as exc:
        raise ProjectError("Wikimedia Commons sedang tidak dapat dijangkau.", "$.provider", "provider_unavailable") from exc


def media(page):
    info = (page.get("imageinfo") or [{}])[0]
    url = safe_url(info.get("url"), {"upload.wikimedia.org"}, "/wikipedia/commons/")
    filename = PurePosixPath(unquote(urlsplit(url).path)).name
    kind = kind_for(PurePosixPath(filename).suffix.lower())
    size, duration = info.get("size", 0), info.get("duration")
    width, height = info.get("width", 0), info.get("height", 0)
    mime = info.get("mime", "")
    if (not url or kind not in {"image", "video"} or not 0 < size <= MAX_ASSET
            or (kind == "image" and not mime.startswith("image/"))
            or (kind == "video" and not (mime.startswith("video/") or mime == "application/ogg"))
            or kind == "video" and duration is not None and not 0 < duration <= 120
            or width * height > 16777216):
        return None
    metadata = info.get("extmetadata", {})
    def field(key):
        return metadata.get(key, {}).get("value", "")

    license_name = plain(field("LicenseShortName"), 80)
    source = safe_url(info.get("descriptionurl"), {"commons.wikimedia.org"}, "/wiki/")
    if not source or not LICENSE.fullmatch(license_name):
        return None
    return {"id": page["pageid"], "name": page["title"].removeprefix("File:")[:180],
            "filename": filename, "type": kind, "bytes": size, "width": width, "height": height,
            "duration": duration, "url": url,
            "thumb": safe_url(info.get("thumburl"), MEDIA_HOSTS, "/wikipedia/commons/"),
            "credit": {"provider": "Wikimedia Commons", "source": source, "license": license_name,
                       "license_url": safe_url(field("LicenseUrl"), {"creativecommons.org","www.creativecommons.org"}),
                       "artist": plain(field("Attribution") or field("Artist"))}}


def search(query, kind):
    query = query.strip()
    if not 2 <= len(query) <= 160 or kind not in {"image", "video"}:
        raise ProjectError("Masukkan 2–160 karakter dan pilih gambar atau video.", "$.query", "invalid_asset_search")
    filetype = "bitmap" if kind == "image" else "video"
    pages = fetch_pages({"generator": "search", "gsrnamespace": 6,
                         "gsrsearch": f"{query} filetype:{filetype}", "gsrlimit": 24})
    rows = []
    for page in sorted(pages, key=lambda item: item.get("index", 0)):
        item = media(page)
        if item and item["type"] == kind:
            rows.append({key: value for key, value in item.items() if key not in {"url", "filename"}})
        if len(rows) >= 12:
            break
    return rows


def import_media(payload):
    if (not isinstance(payload, dict) or set(payload) - {"id", "tags"}
            or type(payload.get("id")) is not int or not 0 < payload["id"] <= 2**31-1
            or not isinstance(payload.get("tags", ""), str)):
        raise ProjectError("Pilih aset dari hasil Wikimedia Commons.", "$.id", "invalid_asset")
    pages = fetch_pages({"pageids": payload["id"]})
    item = media(pages[0]) if pages else None
    if not item:
        raise ProjectError("Aset ini belum kompatibel atau lisensinya belum terbaca.", "$.id", "invalid_asset")
    try:
        with request(item["url"]) as response:
            return store_media(item["filename"], response, item["bytes"], tags=payload.get("tags",""),
                               credit=item["credit"], duration_limit=120)
    except OSError as exc:
        raise ProjectError("File dari Wikimedia Commons gagal diunduh.", "$.provider", "provider_unavailable") from exc
