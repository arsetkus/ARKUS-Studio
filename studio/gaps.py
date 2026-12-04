"""Material Gap Analyzer & Procedural Mood Card Generator for ARKUS Creative Studio."""
from __future__ import annotations

import io
import re
from typing import Any

from PIL import Image, ImageDraw

from audio_studio.engines import AudioEngine
from audio_studio.profiles import list_profiles
from engine.library import assets as list_library_assets
from engine.library import store_media
from engine.project import ASSETS

from .config import FORMAT_PRESETS, MOOD_PRESETS

STOPWORDS = {
    "dan", "yang", "di", "ke", "dari", "untuk", "dengan", "pada", "atau", "ini", "itu",
    "shot", "adegan", "visual", "gambar", "video", "foto", "the", "and", "for", "with",
}


def _tokens(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(w) > 2 and w not in STOPWORDS
    }


def _suggest_local_assets(query_text: str, limit: int = 4) -> list[dict[str, Any]]:
    q_tok = _tokens(query_text)
    scored: list[tuple[int, dict[str, Any]]] = []
    for item in list_library_assets():
        if item["type"] not in {"image", "video"}:
            continue
        item_tok = _tokens(f"{item.get('name', '')} {item.get('tags', '')} {item.get('src', '')}")
        score = len(q_tok & item_tok)
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:limit]]


def _hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    clean = hex_str.lstrip("#")
    return int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16)


def generate_mood_visual_card(
    title: str,
    visual_description: str,
    mood_id: str = "cinematic",
    format_id: str = "portrait",
    shot_index: int = 0,
) -> dict[str, Any]:
    """Generate a clean, mood-matched artwork PNG into the Video Engine asset library."""
    mood = MOOD_PRESETS.get(mood_id, MOOD_PRESETS["cinematic"])
    fmt = FORMAT_PRESETS.get(format_id, FORMAT_PRESETS["portrait"])
    width, height = fmt["width"], fmt["height"]

    bg = _hex_to_rgb(mood["bg"])
    surface = _hex_to_rgb(mood["surface"])
    accent = _hex_to_rgb(mood["accent"])

    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img, "RGBA")

    # Smooth vertical atmospheric gradient
    for y in range(0, height, 4):
        t = y / max(1, height - 1)
        r = int(bg[0] * (1 - t * 0.55) + surface[0] * (t * 0.55))
        g = int(bg[1] * (1 - t * 0.55) + surface[1] * (t * 0.55))
        b = int(bg[2] * (1 - t * 0.55) + surface[2] * (t * 0.55))
        draw.rectangle([0, y, width, min(height, y + 4)], fill=(r, g, b, 255))

    # Subtle ambient glow circles (position varies per shot so every shot feels distinct)
    cx = int(width * (0.28 + 0.44 * ((shot_index * 37) % 100) / 100.0))
    cy = int(height * (0.32 + 0.36 * ((shot_index * 53) % 100) / 100.0))
    for radius, alpha in ((int(min(width, height) * 0.52), 18), (int(min(width, height) * 0.34), 28), (int(min(width, height) * 0.19), 42)):
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=(*accent, alpha))

    # Architectural framing lines & corner accent
    pad = int(min(width, height) * 0.08)
    draw.rounded_rectangle(
        [pad, pad, width - pad, height - pad],
        radius=28,
        outline=(*accent, 85),
        width=3,
    )
    inner_pad = pad + 26
    draw.line([inner_pad, height - inner_pad, width - inner_pad, height - inner_pad], fill=(*accent, 55), width=2)

    # Diagonal light rays for visual depth
    for offset in (-180, 0, 180):
        draw.polygon(
            [
                (cx + offset - 60, 0),
                (cx + offset + 90, 0),
                (cx + offset - 260, height),
                (cx + offset - 410, height),
            ],
            fill=(255, 255, 255, 9),
        )

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "visual").lower()).strip("-")[:32] or "visual"
    filename = f"studio-card-{shot_index + 1}-{slug}.png"
    tags = f"auto card {mood_id} {title} {visual_description}"[:200]
    return store_media(filename, io.BytesIO(raw), len(raw), tags=tags)


def analyze_missing_materials(plan: dict[str, Any], audio_engine: AudioEngine) -> dict[str, Any]:
    """Inspect a VideoPlan and report only the materials that are genuinely missing."""
    gaps: list[dict[str, Any]] = []
    shots = plan.get("shots", [])

    if not shots:
        gaps.append({
            "id": "no-shots",
            "kind": "no_shots",
            "blocking": True,
            "title": "Belum Ada Rencana Adegan",
            "description": "Ceritakan ide videomu di kolom chat sebelah kiri agar AI menyusun konsep dan shotlist.",
        })

    # 1. Check each shot's visual material
    for idx, shot in enumerate(shots):
        mode = shot.get("visual_mode", "auto_match")
        src = (shot.get("asset_src") or "").strip()
        asset_exists = bool(src) and (ASSETS / src).is_file()
        if mode == "text_only":
            continue
        if not asset_exists:
            query = f"{shot.get('title', '')} {shot.get('visual_description', '')} {shot.get('search_keywords', '')}"
            gaps.append({
                "id": f"shot-visual-{shot.get('id', idx)}",
                "kind": "shot_visual",
                "blocking": True,
                "shot_index": idx,
                "shot_id": shot.get("id", str(idx)),
                "shot_title": shot.get("title", f"Adegan {idx + 1}"),
                "visual_description": shot.get("visual_description", "Foto atau video untuk adegan ini"),
                "search_keywords": shot.get("search_keywords") or shot.get("title", ""),
                "local_suggestions": _suggest_local_assets(query),
            })

    # 2. Check narrator voice readiness
    voice_id = plan.get("voice_id", "tutur-f1")
    if voice_id == "voice-clone-needed":
        user_profiles = [p for p in list_profiles() if not p.get("builtin")]
        gaps.append({
            "id": "voice-profile-needed",
            "kind": "voice_profile",
            "blocking": True,
            "title": "Rekam atau Unggah Suara Anda",
            "description": "Anda memilih memakai suara pribadi. Rekam suara singkat 5–15 detik atau pilih profil suara yang sudah ada.",
            "existing_profiles": [{"id": f"profile:{p['id']}", "name": p["name"]} for p in user_profiles],
        })
    elif voice_id.startswith("external:"):
        from .external_providers import external_audio_voice_entry

        ext_entry = external_audio_voice_entry()
        if not ext_entry or ext_entry["id"] != voice_id:
            voices = {v["id"]: v for v in audio_engine.list_voices()}
            available_voices = [{"id": v["id"], "name": v["name"]} for v in voices.values() if v.get("available")]
            gaps.append({
                "id": "voice-unavailable",
                "kind": "voice_unavailable",
                "blocking": True,
                "title": "Layanan Suara Eksternal Belum Aktif",
                "description": "Atur layanan audio eksternal di Pengaturan AI atau pilih suara bawaan.",
                "available_voices": available_voices,
            })
    elif voice_id != "none":
        voices = {v["id"]: v for v in audio_engine.list_voices()}
        vinfo = voices.get(voice_id)
        if not vinfo or not vinfo.get("available"):
            available_voices = [{"id": v["id"], "name": v["name"]} for v in voices.values() if v.get("available")]
            gaps.append({
                "id": "voice-unavailable",
                "kind": "voice_unavailable",
                "blocking": True,
                "title": "Suara Narator Belum Siap",
                "description": f"Suara '{voice_id}' belum tersedia di komputer ini. Pilih suara lain yang siap pakai.",
                "available_voices": available_voices,
            })

    # 3. Check optional brand name for promo concepts
    if plan.get("is_promo") and not (plan.get("brand_name") or "").strip():
        gaps.append({
            "id": "brand-info",
            "kind": "brand_info",
            "blocking": False,
            "title": "Nama Brand / Usaha (Opsional)",
            "description": "Isi nama brand agar tampil rapi di pembuka dan penutup video promosi.",
        })

    blocking_count = sum(1 for g in gaps if g.get("blocking"))
    return {
        "ready": blocking_count == 0 and len(shots) > 0,
        "blocking_count": blocking_count,
        "missing_count": len(gaps),
        "gaps": gaps,
        "summary": (
            "Semua bahan utama lengkap! Video siap diproduksi."
            if blocking_count == 0 and len(shots) > 0
            else f"Ada {blocking_count} bahan penting yang perlu dilengkapi sebelum render."
        ),
    }
