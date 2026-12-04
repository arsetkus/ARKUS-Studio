"""Series Brief & Reusable Properties manager for recurring shows (e.g., ARKUS Keluarga Podcast)."""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from engine.project import ASSETS

from .config import (
    DIALECT_CHOICES,
    FORMAT_PRESETS,
    MOOD_PRESETS,
    PACE_PRESETS,
    RUNTIME_DIR,
)

SERIES_DIR = RUNTIME_DIR / "studio-series"
SERIES_SEEDED_FLAG = SERIES_DIR / ".seeded"
SERIES_ID_RE = re.compile(r"^[a-z0-9_-]{3,40}$")


def ensure_series_dir() -> None:
    SERIES_DIR.mkdir(parents=True, exist_ok=True)
    if not SERIES_SEEDED_FLAG.exists() and not any(SERIES_DIR.glob("*.json")):
        seed_default_series()
        SERIES_SEEDED_FLAG.write_text("1", encoding="utf-8")


def default_character(name: str = "Arkus", role: str = "Host Utama", personality: str = "Hangat, santai, akrab, dan bijak", voice_id: str = "tutur-m1") -> dict[str, Any]:
    return {
        "id": f"tokoh-{uuid.uuid4().hex[:6]}",
        "name": name,
        "role": role,
        "personality": personality,
        "photo_src": "",
        "voice_id": voice_id,
        "voice_sample_src": "",
    }


def _default_arkus_character() -> dict[str, Any]:
    return {
        "id": "tokoh-arkus",
        "name": "Arkus",
        "role": "Host Utama",
        "personality": "Hangat, santai, akrab, dan suka berbagi cerita nyata",
        "photo_src": "",
        "voice_id": "arset" if (RUNTIME_DIR / "voice-clone" / "reference.wav").is_file() else "tutur-m1",
        "voice_sample_src": "",
    }


def default_series_payload() -> dict[str, Any]:
    return {
        "series_id": "",
        "name": "Serial Video Baru",
        "brief": "",
        "audience": "Umum / Media Sosial",
        "tone": "Hangat, santai, dan mudah dipahami",
        "opening_phrase": "",
        "closing_phrase": "",
        "format": "landscape",
        "mood": "cinematic",
        "pace": "normal",
        "voice_id": "tutur-f1",
        "dialect": "id",
        "bgm": "auto",
        "brand_name": "",
        "logo_src": "",
        "cover_src": "",
        "cover_kind": "",
        "closing_src": "",
        "closing_kind": "",
        "characters": [_default_arkus_character()],
        "updated_at": time.time(),
    }


def seed_default_series() -> dict[str, Any]:
    """Create a starter reusable series for ARKUS Keluarga Podcast on first run."""
    starter = normalize_series({
        "series_id": "arkus-keluarga-podcast",
        "name": "ARKUS Keluarga Podcast",
        "brief": (
            "Podcast keluarga yang membahas obrolan hangat seputar pengasuhan anak, "
            "komunikasi pasangan, dan cerita keseharian rumah tangga dengan gaya santai dan membumi."
        ),
        "audience": "Keluarga muda & orang tua Indonesia",
        "tone": "Hangat, akrab, empatik, seperti ngobrol di ruang tamu",
        "opening_phrase": "Selamat datang kembali di ARKUS Keluarga Podcast.",
        "closing_phrase": "Terima kasih sudah mendengarkan, sampai jumpa di episode berikutnya!",
        "format": "landscape",
        "mood": "cinematic",
        "pace": "relaxed",
        "voice_id": "arset" if (RUNTIME_DIR / "voice-clone" / "reference.wav").is_file() else "tutur-m1",
        "dialect": "id",
        "bgm": "audio/brand.wav",
        "brand_name": "ARKUS Keluarga",
        "characters": [_default_arkus_character()],
    })
    _series_path(starter["series_id"]).write_text(
        json.dumps(starter, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return starter


def _series_path(series_id: str) -> Path:
    if not SERIES_ID_RE.fullmatch(series_id):
        raise ValueError("ID serial tidak valid.")
    return SERIES_DIR / f"{series_id}.json"


def _valid_asset(src: str) -> str:
    clean = (src or "").strip()
    if clean and (ASSETS / clean).is_file():
        return clean
    return ""


def normalize_series(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = default_series_payload()
    if not isinstance(raw, dict):
        return base

    out = dict(base)
    name = " ".join(str(raw.get("name") or "").split()).strip()[:80]
    if name:
        out["name"] = name

    raw_id = str(raw.get("series_id") or "").strip().lower()
    if raw_id and SERIES_ID_RE.fullmatch(raw_id):
        out["series_id"] = raw_id
    else:
        slug = re.sub(r"[^a-z0-9]+", "-", out["name"].lower()).strip("-")[:28] or "serial"
        out["series_id"] = f"{slug}-{uuid.uuid4().hex[:6]}"

    for key, limit in (("brief", 800), ("audience", 160), ("tone", 160), ("opening_phrase", 240), ("closing_phrase", 240), ("brand_name", 80)):
        if isinstance(raw.get(key), str):
            out[key] = " ".join(raw[key].split())[:limit]

    if raw.get("format") in FORMAT_PRESETS:
        out["format"] = raw["format"]
    if raw.get("mood") in MOOD_PRESETS:
        out["mood"] = raw["mood"]
    if raw.get("pace") in PACE_PRESETS:
        out["pace"] = raw["pace"]
    if isinstance(raw.get("voice_id"), str) and raw["voice_id"].strip():
        out["voice_id"] = raw["voice_id"].strip()
    if raw.get("dialect") in {d["id"] for d in DIALECT_CHOICES}:
        out["dialect"] = raw["dialect"]
    if isinstance(raw.get("bgm"), str):
        out["bgm"] = raw["bgm"].strip() or "auto"

    out["logo_src"] = _valid_asset(str(raw.get("logo_src") or ""))
    out["cover_src"] = _valid_asset(str(raw.get("cover_src") or ""))
    out["closing_src"] = _valid_asset(str(raw.get("closing_src") or ""))

    for kind_key, src_key in (("cover_kind", "cover_src"), ("closing_kind", "closing_src")):
        src = out[src_key]
        if not src:
            out[kind_key] = ""
        elif raw.get(kind_key) in {"image", "video"}:
            out[kind_key] = raw[kind_key]
        else:
            out[kind_key] = "video" if src.lower().endswith((".mp4", ".mov", ".webm", ".ogv")) else "image"

    if isinstance(raw.get("characters"), list):
        chars: list[dict[str, Any]] = []
        for idx, ch in enumerate(raw["characters"][:8]):
            if not isinstance(ch, dict):
                continue
            cname = " ".join(str(ch.get("name") or "").split()).strip()[:60]
            if not cname:
                continue
            cid = str(ch.get("id") or "").strip()[:32]
            if not cid or not re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", cid):
                cid = f"tokoh-{idx + 1}-{uuid.uuid4().hex[:4]}"
            chars.append({
                "id": cid,
                "name": cname,
                "role": " ".join(str(ch.get("role") or "").split()).strip()[:80],
                "personality": " ".join(str(ch.get("personality") or "").split()).strip()[:200],
                "photo_src": _valid_asset(str(ch.get("photo_src") or "")),
                "voice_id": str(ch.get("voice_id") or out["voice_id"]).strip() or out["voice_id"],
                "voice_sample_src": _valid_asset(str(ch.get("voice_sample_src") or "")),
            })
        out["characters"] = chars

    out["updated_at"] = time.time()
    return out


def _upgrade_loaded_series(data: dict[str, Any]) -> dict[str, Any]:
    if "characters" not in data:
        data = {**data, "characters": [_default_arkus_character()]}
    return data


def list_series() -> list[dict[str, Any]]:
    ensure_series_dir()
    rows: list[dict[str, Any]] = []
    for path in sorted(SERIES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append(_upgrade_loaded_series(data))
        except (OSError, ValueError):
            continue
    return rows


def get_series(series_id: str) -> dict[str, Any] | None:
    ensure_series_dir()
    if not series_id or not SERIES_ID_RE.fullmatch(series_id):
        return None
    path = _series_path(series_id)
    if not path.is_file():
        return None
    try:
        return _upgrade_loaded_series(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def save_series(raw: dict[str, Any]) -> dict[str, Any]:
    ensure_series_dir()
    normalized = normalize_series(raw)
    _series_path(normalized["series_id"]).write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return normalized


def delete_series(series_id: str) -> bool:
    ensure_series_dir()
    path = _series_path(series_id)
    if path.is_file():
        path.unlink()
        return True
    return False


def plan_defaults_from_series(series: dict[str, Any]) -> dict[str, Any]:
    """Build initial VideoPlan defaults inheriting all reusable series properties."""
    chars = series.get("characters") or []
    lead_voice = chars[0]["voice_id"] if chars and chars[0].get("voice_id") else series.get("voice_id", "tutur-f1")
    return {
        "series_id": series.get("series_id", ""),
        "series_name": series.get("name", ""),
        "title": f"{series.get('name', 'Episode')} — Episode Baru",
        "concept": series.get("brief", ""),
        "audience": series.get("audience", "Umum / Media Sosial"),
        "format": series.get("format", "landscape"),
        "mood": series.get("mood", "cinematic"),
        "pace": series.get("pace", "normal"),
        "voice_id": lead_voice,
        "dialect": series.get("dialect", "id"),
        "bgm": series.get("bgm", "auto"),
        "brand_name": series.get("brand_name") or series.get("name", ""),
        "logo_src": series.get("logo_src", ""),
        "characters": chars,
        "is_promo": False,
        "shots": [],
    }
