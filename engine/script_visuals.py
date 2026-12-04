"""Choose a locally available illustration or video based on a script's subject, scene, and library tags."""
import re

from .library import assets
from .project import ASSETS

KITE = re.compile(r"\b(?:layang[\s‐‑–—-]+layang|layangan)\b", re.IGNORECASE)
SPACE = re.compile(r"\b(?:orbit|antariksa|apollo|astronaut|stasiun antariksa|iss)\b", re.IGNORECASE)
WATER_CYCLE = re.compile(r"\b(?:siklus air|daur air)\b", re.IGNORECASE)
LIFT = re.compile(r"\b(?:gaya angkat|angin mengangkat|daya angkat)\b", re.IGNORECASE)
CONTROL = re.compile(r"\b(?:tali|ekor|sudut|stabil\w*)\b", re.IGNORECASE)
SUMMARY = re.compile(r"\b(?:penutup|ringkasan|kesimpulan)\b", re.IGNORECASE)
STOPWORDS = set(
    "adegan scene pembuka penutup ringkasan video audio gambar foto ini itu yang dan dari pada "
    "untuk dengan adalah akan agar dalam bisa atau ada kita versi saat jadi juga lebih telah "
    "hasil sebuah kami kamu oleh karena sebagai seperti untuknya the and for into with from that this".split()
)


def _tokens(text):
    return {
        w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(w) > 2 and w not in STOPWORDS
    }


def scene_visual(title, heading, narration):
    """Return (relative_src, kind) for the best matching local image or video asset, or (None, None)."""
    scene = f"{heading} {narration}"
    context = f"{title} {scene}"
    if KITE.search(context):
        if SUMMARY.search(heading) or (LIFT.search(narration) and CONTROL.search(narration) and not
                                       (LIFT.search(heading) or CONTROL.search(heading))):
            stage = "summary"
        elif CONTROL.search(heading):
            stage = "control"
        elif LIFT.search(scene):
            stage = "lift"
        elif CONTROL.search(narration):
            stage = "control"
        else:
            stage = "intro"
        source = f"art/kite/{stage}.png"
        if (ASSETS / source).is_file():
            return source, "image"
    elif SPACE.search(context) and re.search(r"\bbumi\b", context, re.IGNORECASE):
        source = ("news/nasa-horizon.jpg" if re.search(r"\b(?:iss|cakrawala|stasiun antariksa)\b", scene,
                                                       re.IGNORECASE) else "news/nasa-earth.jpg")
        if (ASSETS / source).is_file():
            return source, "image"
    elif WATER_CYCLE.search(context):
        source = "art/cycle.png"
        if (ASSETS / source).is_file():
            return source, "image"

    # Dynamic search across all local library & curated assets using tags/names.
    heading_tok = _tokens(heading)
    narration_tok = _tokens(narration)
    title_tok = _tokens(title)
    best_score = 0
    best_match = (None, None)
    for item in assets():
        if item["type"] not in {"image", "video"}:
            continue
        asset_tok = _tokens(f"{item.get('name', '')} {item.get('tags', '')} {item.get('src', '')}")
        if not asset_tok:
            continue
        score = (
            5 * len(heading_tok & asset_tok)
            + 3 * len(narration_tok & asset_tok)
            + 2 * len(title_tok & asset_tok)
        )
        if score > best_score:
            best_score = score
            best_match = (item["src"], item["type"])
    return best_match if best_score >= 3 else (None, None)


def scene_illustration(title, heading, narration):
    src, _ = scene_visual(title, heading, narration)
    return src
