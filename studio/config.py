"""Configuration, human-friendly presets, and session storage for ARKUS Creative Studio."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STUDIO_DIR = Path(__file__).resolve().parent
STATIC_DIR = STUDIO_DIR / "static"
RUNTIME_DIR = ROOT / ".runtime"
ASSETS_DIR = ROOT / "assets"
OUTPUT_DIR = ROOT / "output" / "studio"

SESSIONS_DIR = RUNTIME_DIR / "studio-sessions"
CONFIG_FILE = RUNTIME_DIR / "studio-config.json"
SERVER_STATE_FILE = RUNTIME_DIR / "studio-server.json"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("ARKUS_STUDIO_PORT", "8780"))

# Human-friendly Video Formats (mapped internally to resolution & aspect)
FORMAT_PRESETS: dict[str, dict[str, Any]] = {
    "portrait": {
        "id": "portrait",
        "label": "TikTok / Reels (Tegak)",
        "hint": "Cocok untuk HP, Shorts, TikTok, Reels",
        "width": 1080,
        "height": 1920,
        "layout": "portrait",
    },
    "landscape": {
        "id": "landscape",
        "label": "YouTube / Presentasi (Mendatar)",
        "hint": "Cocok untuk layar lebar, YouTube, presentasi",
        "width": 1920,
        "height": 1080,
        "layout": "landscape",
    },
    "square": {
        "id": "square",
        "label": "Instagram Feed (Kotak)",
        "hint": "Cocok untuk feed Instagram atau LinkedIn",
        "width": 1080,
        "height": 1080,
        "layout": "square",
    },
}

# Human-friendly Atmosphere / Mood Presets (replaces raw hex colors, transitions, DSP presets)
MOOD_PRESETS: dict[str, dict[str, Any]] = {
    "cinematic": {
        "id": "cinematic",
        "label": "Hangat & Sinematik",
        "description": "Nuansa emas hangat di latar gelap elegan dengan transisi lembut",
        "bg": "#15141B",
        "surface": "#1F1D27",
        "accent": "#F4C66C",
        "text": "#F5F2ED",
        "transition": "dissolve",
        "dsp_preset": "podcast",
        "bgm_src": "audio/brand.wav",
        "bgm_label": "Musik Hangat Sinematik",
    },
    "news": {
        "id": "news",
        "label": "Berita & Tegas",
        "description": "Kontras tajam ala siaran berita modern dengan transisi cepat",
        "bg": "#100D15",
        "surface": "#1D1A22",
        "accent": "#FF4055",
        "text": "#F7F3EB",
        "transition": "slideLeft",
        "dsp_preset": "broadcast",
        "bgm_src": "audio/news.wav",
        "bgm_label": "Musik Berita Tegas",
    },
    "edu": {
        "id": "edu",
        "label": "Edukasi Segar",
        "description": "Biru laut tenang dan cerah untuk penjelasan dan tutorial",
        "bg": "#0D1A2A",
        "surface": "#13263B",
        "accent": "#78DEEF",
        "text": "#F2F8FC",
        "transition": "fade",
        "dsp_preset": "crisp",
        "bgm_src": "audio/edu.wav",
        "bgm_label": "Musik Edukasi Ringan",
    },
    "fresh": {
        "id": "fresh",
        "label": "Alam & Budaya",
        "description": "Hijau zamrud alami, cocok untuk kuliner, wisata, dan cerita daerah",
        "bg": "#0A1412",
        "surface": "#122420",
        "accent": "#56EBB3",
        "text": "#EFFAF5",
        "transition": "dissolve",
        "dsp_preset": "natural",
        "bgm_src": "audio/world.wav",
        "bgm_label": "Musik Santai Alami",
    },
    "minimal": {
        "id": "minimal",
        "label": "Minimalis Elegan",
        "description": "Krem hangat dan bersih untuk produk, kutipan, atau branding rapi",
        "bg": "#181615",
        "surface": "#23201E",
        "accent": "#E8D5B7",
        "text": "#FAF6F0",
        "transition": "fade",
        "dsp_preset": "deep",
        "bgm_src": "audio/short.wav",
        "bgm_label": "Musik Minimalis Halus",
    },
}

# Human-friendly Pace Presets (replaces raw gap seconds, transitionDuration, min cue times)
PACE_PRESETS: dict[str, dict[str, Any]] = {
    "relaxed": {"id": "relaxed", "label": "Santai", "gap_sec": 0.5, "tr_dur": 0.65, "pad_sec": 0.9},
    "normal": {"id": "normal", "label": "Normal", "gap_sec": 0.32, "tr_dur": 0.45, "pad_sec": 0.55},
    "fast": {"id": "fast", "label": "Cepat / Dinamis", "gap_sec": 0.18, "tr_dur": 0.25, "pad_sec": 0.35},
}

# Curated BGM Mood Choices (all referencing verified files in assets/audio/)
BGM_CATALOG: list[dict[str, str]] = [
    {"id": "auto", "label": "Otomatis Sesuai Suasana", "src": "", "mood": "Mengikuti pilihan suasana video"},
    {"id": "none", "label": "Tanpa Musik Latar", "src": "", "mood": "Hanya suara narasi saja"},
    {"id": "audio/brand.wav", "label": "Hangat & Profesional", "src": "audio/brand.wav", "mood": "Cocok untuk profil & promosi"},
    {"id": "audio/news.wav", "label": "Berita & Ritme Cepat", "src": "audio/news.wav", "mood": "Cocok untuk info terkini & pengumuman"},
    {"id": "audio/edu.wav", "label": "Edukasi & Penjelasan", "src": "audio/edu.wav", "mood": "Ringan, fokus, tidak mengganggu narasi"},
    {"id": "audio/world.wav", "label": "Petualangan & Alam", "src": "audio/world.wav", "mood": "Cocok untuk wisata, budaya, cerita"},
    {"id": "audio/short.wav", "label": "Minimalis & Modern", "src": "audio/short.wav", "mood": "Halus untuk video pendek"},
    {"id": "audio/crypto.wav", "label": "Teknologi & Data", "src": "audio/crypto.wav", "mood": "Modern untuk topik digital & bisnis"},
]

DIALECT_CHOICES: list[dict[str, str]] = [
    {"id": "id", "label": "Bahasa Indonesia"},
    {"id": "padang", "label": "Minang (Padang / Umum)"},
    {"id": "agam", "label": "Minang (Agam / Bukittinggi)"},
    {"id": "pariaman", "label": "Minang (Pariaman)"},
    {"id": "payakumbuh", "label": "Minang (Payakumbuh)"},
]


def ensure_studio_dirs() -> None:
    for folder in (RUNTIME_DIR, SESSIONS_DIR, OUTPUT_DIR, ASSETS_DIR / "library"):
        folder.mkdir(parents=True, exist_ok=True)


DEFAULT_LLM_SETTINGS: dict[str, Any] = {
    "provider": "auto",  # auto | builtin | ollama | gemini | openai | groq | openrouter | deepseek | lmstudio
    "base_url": os.environ.get("ARKUS_LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
    "api_key": os.environ.get("ARKUS_LLM_API_KEY", ""),
    "model": os.environ.get("ARKUS_LLM_MODEL", ""),
}

DEFAULT_AUDIO_SETTINGS: dict[str, Any] = {
    "provider": "local",  # local | openai_tts | elevenlabs | custom_http
    "base_url": os.environ.get("ARKUS_AUDIO_BASE_URL", ""),
    "api_key": os.environ.get("ARKUS_AUDIO_API_KEY", ""),
    "model": os.environ.get("ARKUS_AUDIO_MODEL", ""),
    "voice_id": os.environ.get("ARKUS_AUDIO_VOICE_ID", ""),
    "label": os.environ.get("ARKUS_AUDIO_LABEL", "Suara AI Eksternal"),
}

DEFAULT_VIDEO_SETTINGS: dict[str, Any] = {
    "provider": "local",  # local | openai_image | gemini_imagen | comfyui | custom_http
    "base_url": os.environ.get("ARKUS_VIDEO_BASE_URL", ""),
    "api_key": os.environ.get("ARKUS_VIDEO_API_KEY", ""),
    "model": os.environ.get("ARKUS_VIDEO_MODEL", ""),
}


def load_ai_settings() -> dict[str, dict[str, Any]]:
    """Load unified AI settings for LLM, external Audio, and external Video/Visual."""
    ensure_studio_dirs()
    settings: dict[str, dict[str, Any]] = {
        "llm": dict(DEFAULT_LLM_SETTINGS),
        "audio": dict(DEFAULT_AUDIO_SETTINGS),
        "video": dict(DEFAULT_VIDEO_SETTINGS),
    }
    if CONFIG_FILE.is_file():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                # Support legacy flat LLM config seamlessly
                if "llm" not in saved and any(k in saved for k in ("provider", "base_url", "api_key", "model")):
                    for k in ("provider", "base_url", "api_key", "model"):
                        if isinstance(saved.get(k), str):
                            settings["llm"][k] = saved[k]
                for section in ("llm", "audio", "video"):
                    sec_data = saved.get(section)
                    if isinstance(sec_data, dict):
                        for k, v in sec_data.items():
                            if k in settings[section] and isinstance(v, str):
                                settings[section][k] = v
        except (OSError, ValueError):
            pass
    return settings


def save_ai_settings(patch: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Persist unified AI settings while preserving untouched secrets."""
    current = load_ai_settings()
    for section in ("llm", "audio", "video"):
        sec_patch = patch.get(section)
        if not isinstance(sec_patch, dict):
            continue
        for k, v in sec_patch.items():
            if k not in current[section] or not isinstance(v, str):
                continue
            if k == "api_key" and not v.strip():
                # Keep existing key unless explicitly cleared via clear_api_key
                continue
            current[section][k] = v.strip()
        if sec_patch.get("clear_api_key"):
            current[section]["api_key"] = ""
    CONFIG_FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current


def mask_ai_settings(settings: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    masked: dict[str, dict[str, Any]] = {}
    for section, data in settings.items():
        masked[section] = {
            **data,
            "has_api_key": bool(data.get("api_key")),
            "api_key": "",
        }
    return masked


def load_llm_config() -> dict[str, Any]:
    return load_ai_settings()["llm"]


def save_llm_config(patch: dict[str, Any]) -> dict[str, Any]:
    updated = save_ai_settings({"llm": patch})["llm"]
    return {**updated, "api_key": "***" if updated.get("api_key") else ""}
