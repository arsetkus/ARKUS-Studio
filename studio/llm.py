"""AI Creative Producer & LLM Planner for ARKUS Creative Studio.

Supports:
1. External/Local OpenAI-compatible LLMs (Ollama, LM Studio, OpenAI, Groq, OpenRouter)
2. Google Gemini REST API
3. Built-in Offline Smart Creative Producer (zero-key fallback so the app works immediately)
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from engine.script_visuals import scene_visual

from .config import DIALECT_CHOICES, FORMAT_PRESETS, MOOD_PRESETS, PACE_PRESETS, load_llm_config
from .series import get_series

VALID_FORMATS = set(FORMAT_PRESETS)
VALID_MOODS = set(MOOD_PRESETS)
VALID_PACES = set(PACE_PRESETS)
VALID_DIALECTS = {item["id"] for item in DIALECT_CHOICES}
VALID_ROLES = {"hook", "story", "highlight", "cta"}


def default_plan() -> dict[str, Any]:
    return {
        "series_id": "",
        "series_name": "",
        "title": "Proyek Video Baru",
        "concept": "",
        "audience": "Umum / Media Sosial",
        "format": "portrait",
        "mood": "cinematic",
        "pace": "normal",
        "voice_id": "tutur-f1",
        "dialect": "id",
        "bgm": "auto",
        "brand_name": "",
        "logo_src": "",
        "characters": [],
        "is_promo": False,
        "shots": [],
    }


def _new_shot(
    title: str,
    dialogue: str,
    visual_description: str,
    *,
    role: str = "story",
    search_keywords: str = "",
    asset_src: str = "",
    asset_kind: str = "",
    visual_mode: str = "auto_match",
    character_id: str = "",
    character_name: str = "",
) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex[:10],
        "title": str(title).strip()[:90] or "Adegan",
        "role": role if role in VALID_ROLES else "story",
        "dialogue": str(dialogue).strip()[:600],
        "visual_description": str(visual_description).strip()[:300],
        "search_keywords": str(search_keywords).strip()[:120],
        "asset_src": str(asset_src).strip(),
        "asset_kind": asset_kind if asset_kind in {"image", "video"} else "",
        "visual_mode": visual_mode if visual_mode in {"auto_match", "asset", "card", "text_only"} else "auto_match",
        "character_id": str(character_id).strip()[:32],
        "character_name": str(character_name).strip()[:60],
    }


def normalize_plan(raw: dict[str, Any] | None, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    base = {**default_plan(), **(fallback or {})}
    if not isinstance(raw, dict):
        return base

    out = dict(base)
    if isinstance(raw.get("series_id"), str):
        out["series_id"] = raw["series_id"].strip()[:40]
    if isinstance(raw.get("series_name"), str):
        out["series_name"] = " ".join(raw["series_name"].split())[:80]
    if isinstance(raw.get("logo_src"), str):
        out["logo_src"] = raw["logo_src"].strip()[:150]
    if isinstance(raw.get("title"), str) and raw["title"].strip():
        out["title"] = " ".join(raw["title"].split())[:100]
    if isinstance(raw.get("concept"), str):
        out["concept"] = " ".join(raw["concept"].split())[:400]
    if isinstance(raw.get("audience"), str) and raw["audience"].strip():
        out["audience"] = " ".join(raw["audience"].split())[:120]
    if raw.get("format") in VALID_FORMATS:
        out["format"] = raw["format"]
    if raw.get("mood") in VALID_MOODS:
        out["mood"] = raw["mood"]
    if raw.get("pace") in VALID_PACES:
        out["pace"] = raw["pace"]
    if isinstance(raw.get("voice_id"), str) and raw["voice_id"].strip():
        out["voice_id"] = raw["voice_id"].strip()
    if raw.get("dialect") in VALID_DIALECTS:
        out["dialect"] = raw["dialect"]
    if isinstance(raw.get("bgm"), str):
        out["bgm"] = raw["bgm"].strip() or "auto"
    if isinstance(raw.get("brand_name"), str):
        out["brand_name"] = " ".join(raw["brand_name"].split())[:80]
    if isinstance(raw.get("is_promo"), bool):
        out["is_promo"] = raw["is_promo"]
    if isinstance(raw.get("characters"), list):
        out["characters"] = [c for c in raw["characters"][:8] if isinstance(c, dict)]

    if isinstance(raw.get("shots"), list):
        shots: list[dict[str, Any]] = []
        existing_by_id = {s.get("id"): s for s in base.get("shots", []) if isinstance(s, dict)}
        for idx, item in enumerate(raw["shots"][:12]):
            if not isinstance(item, dict):
                continue
            prev = existing_by_id.get(item.get("id"))
            if prev is None and idx < len(base.get("shots", [])):
                prev = base["shots"][idx]
            asset_src = str(item.get("asset_src") or (prev.get("asset_src") if prev else "") or "").strip()
            asset_kind = str(item.get("asset_kind") or (prev.get("asset_kind") if prev else "") or "").strip()
            visual_mode = str(item.get("visual_mode") or (prev.get("visual_mode") if prev else "") or "").strip()
            if not visual_mode:
                visual_mode = "asset" if asset_src else "auto_match"
            char_id = str(item.get("character_id") if "character_id" in item else (prev.get("character_id") if prev else "") or "").strip()
            char_name = str(item.get("character_name") if "character_name" in item else (prev.get("character_name") if prev else "") or "").strip()
            shot = _new_shot(
                title=item.get("title") or f"Adegan {idx + 1}",
                dialogue=item.get("dialogue") or "",
                visual_description=item.get("visual_description") or "",
                role=item.get("role") or ("hook" if idx == 0 else "story"),
                search_keywords=item.get("search_keywords") or "",
                asset_src=asset_src,
                asset_kind=asset_kind,
                visual_mode=visual_mode,
                character_id=char_id,
                character_name=char_name,
            )
            if isinstance(item.get("id"), str) and item["id"].strip():
                shot["id"] = item["id"].strip()[:24]
            shots.append(shot)
        out["shots"] = shots

    # Try auto-matching local assets or applying reusable series/character assets for shots without an asset yet
    active_series = get_series(out["series_id"]) if out.get("series_id") else None
    if active_series:
        if not out.get("series_name"):
            out["series_name"] = active_series.get("name", "")
        if not out.get("logo_src") and active_series.get("logo_src"):
            out["logo_src"] = active_series["logo_src"]
        if not out.get("brand_name") and active_series.get("brand_name"):
            out["brand_name"] = active_series["brand_name"]
        if not out.get("characters") and active_series.get("characters"):
            out["characters"] = active_series["characters"]

    char_map = {c.get("id"): c for c in out.get("characters", []) if c.get("id")}
    for idx, shot in enumerate(out["shots"]):
        if shot.get("character_id") and shot["character_id"] in char_map:
            shot["character_name"] = char_map[shot["character_id"]].get("name", "")
        if not shot["asset_src"] and shot["visual_mode"] == "auto_match":
            if active_series:
                if (shot.get("role") == "hook" or idx == 0) and active_series.get("cover_src"):
                    shot["asset_src"] = active_series["cover_src"]
                    shot["asset_kind"] = active_series.get("cover_kind") or "image"
                    shot["visual_mode"] = "asset"
                    continue
                if (shot.get("role") == "cta" or idx == len(out["shots"]) - 1) and active_series.get("closing_src"):
                    shot["asset_src"] = active_series["closing_src"]
                    shot["asset_kind"] = active_series.get("closing_kind") or "image"
                    shot["visual_mode"] = "asset"
                    continue
            char = char_map.get(shot.get("character_id", ""))
            if char and char.get("photo_src"):
                shot["asset_src"] = char["photo_src"]
                shot["asset_kind"] = "image"
                shot["visual_mode"] = "asset"
                continue
            src, kind = scene_visual(out["title"], shot["title"], f"{shot['dialogue']} {shot['visual_description']}")
            if src and kind:
                shot["asset_src"] = src
                shot["asset_kind"] = kind
                shot["visual_mode"] = "asset"

    return out


def _opener_for(url: str):
    if "127.0.0.1" in url or "localhost" in url:
        return build_opener(ProxyHandler({}))
    return build_opener()


def _normalize_openai_base(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    if url and url.count("/") <= 2:
        # Bare host like http://127.0.0.1:11434 or https://api.openai.com -> append /v1
        url = f"{url}/v1"
    return url


def _probe_ollama(base_url: str) -> list[str]:
    """Return available Ollama model names if local Ollama daemon is running."""
    root = (base_url or "http://127.0.0.1:11434").strip().rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    try:
        with _opener_for(root).open(Request(f"{root}/api/tags", headers={"User-Agent": "ARKUS-Studio/1.0"}), timeout=0.8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    except (OSError, ValueError):
        return []


OPENAI_COMPAT_PROVIDERS = {
    "openai": "OpenAI",
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "deepseek": "DeepSeek",
    "lmstudio": "LM Studio",
}


def detect_llm_status(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_llm_config()
    provider = cfg.get("provider", "auto")
    ollama_models = _probe_ollama(cfg.get("base_url", "http://127.0.0.1:11434/v1"))
    if provider == "builtin":
        return {"active_mode": "builtin", "label": "Kus · Asisten Lokal", "ollama_models": ollama_models}
    if provider == "gemini":
        if cfg.get("api_key"):
            return {"active_mode": "gemini", "label": f"Kus · Gemini ({cfg.get('model') or 'gemini-2.5-flash'})", "ollama_models": ollama_models}
        return {"active_mode": "gemini", "label": "Kus · Gemini (butuh API key)", "ollama_models": ollama_models, "missing_key": True}
    if provider in OPENAI_COMPAT_PROVIDERS:
        pname = OPENAI_COMPAT_PROVIDERS[provider]
        if provider != "lmstudio" and not cfg.get("api_key"):
            return {"active_mode": "openai", "label": f"Kus · {pname} (butuh API key)", "ollama_models": ollama_models, "missing_key": True}
        return {"active_mode": "openai", "label": f"Kus · {pname} ({cfg.get('model') or 'default'})", "ollama_models": ollama_models}
    if provider == "ollama":
        if ollama_models:
            model = cfg.get("model") or ollama_models[0]
            return {"active_mode": "ollama", "label": f"Kus · Ollama ({model})", "ollama_models": ollama_models, "model": model}
        return {"active_mode": "ollama", "label": "Kus · Ollama (belum aktif)", "ollama_models": [], "model": cfg.get("model") or ""}
    if provider == "auto":
        if cfg.get("api_key") and "generativelanguage.googleapis.com" in cfg.get("base_url", ""):
            return {"active_mode": "gemini", "label": "Kus · Gemini API", "ollama_models": ollama_models}
        if cfg.get("api_key") and cfg.get("base_url"):
            return {"active_mode": "openai", "label": f"Kus · LLM ({cfg.get('model') or 'API'})", "ollama_models": ollama_models}
        if ollama_models:
            model = cfg.get("model") or ollama_models[0]
            return {"active_mode": "ollama", "label": f"Kus · Ollama ({model})", "ollama_models": ollama_models, "model": model}
    return {"active_mode": "builtin", "label": "Kus · Asisten Lokal", "ollama_models": ollama_models}


SYSTEM_PROMPT = """Kamu adalah ARKUS (akrab dipanggil Kus), Produser Kreatif & Sutradara Video AI di ARKUS Studio.
Tugasmu: berdiskusi santai, hangat, dan praktis dalam Bahasa Indonesia dengan user tentang:
1. Ide & konsep video
2. Dialog / narasi yang natural dan enak didengar (bisa Bahasa Indonesia atau dialek Minang)
3. Shotlist (urutan adegan, deskripsi visual kamera/gambar yang dibutuhkan)
4. Settingan suasana (mood, tempo, format video, suara narator, musik latar)

ATURAN PENTING:
- Jangan gunakan angka-angka teknis yang membingungkan user (jangan sebut FPS, bitrate, CRF, koordinat X/Y, LUFS, noise_scale, atau kode JSON di dalam balasan percakapan!).
- Jelaskan ide dengan bahasa manusia yang mudah dipahami.
- Selalu akhiri responmu dengan satu blok JSON di dalam tag ```json ... ``` berisi rencana video terupdate.
- Pilihan valid:
  - format: "portrait" (TikTok/Reels), "landscape" (YouTube/Presentasi), "square" (Instagram)
  - mood: "cinematic" (Hangat & Sinematik), "news" (Berita & Tegas), "edu" (Edukasi Segar), "fresh" (Alam & Budaya), "minimal" (Minimalis Elegan)
  - pace: "relaxed" (Santai), "normal" (Normal), "fast" (Cepat)
  - dialect: "id", "padang", "agam", "pariaman", "payakumbuh"
  - voice_id: "tutur-f1", "tutur-f2", "tutur-f3", "tutur-m1", "arset", "voice-clone-needed", "none"
  - bgm: "auto", "none", atau nama track yang sudah ada

Format JSON wajib:
```json
{
  "title": "Judul Video",
  "concept": "Ringkasan konsep 1-2 kalimat",
  "audience": "Target penonton",
  "format": "portrait",
  "mood": "cinematic",
  "pace": "normal",
  "voice_id": "tutur-f1",
  "dialect": "id",
  "bgm": "auto",
  "brand_name": "",
  "is_promo": false,
  "shots": [
    {
      "title": "Judul Singkat di Layar",
      "role": "hook",
      "dialogue": "Kalimat narasi yang diucapkan narator.",
      "visual_description": "Deskripsi gambar/video yang tampil di adegan ini.",
      "search_keywords": "2-4 kata kunci untuk mencari gambar/video"
    }
  ]
}
```"""


def _extract_json_block(text: str) -> tuple[str, dict[str, Any] | None]:
    match = re.search(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if not match:
        match = re.search(r"(\{\s*\"title\".*\})\s*$", text, re.DOTALL)
    if not match:
        return text.strip(), None
    raw_json = match.group(1)
    reply = (text[: match.start()] + text[match.end() :]).strip()
    try:
        parsed = json.loads(raw_json)
        return reply or "Rencana video sudah diperbarui di papan kanan.", parsed if isinstance(parsed, dict) else None
    except ValueError:
        return text.strip(), None


def _read_http_error(exc: HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace").strip()
        if body:
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    err = parsed.get("error")
                    if isinstance(err, dict) and err.get("message"):
                        return f"HTTP {exc.code}: {err['message']}"
                    if isinstance(err, str):
                        return f"HTTP {exc.code}: {err}"
                    if parsed.get("message"):
                        return f"HTTP {exc.code}: {parsed['message']}"
            except ValueError:
                pass
            return f"HTTP {exc.code}: {body[:220]}"
    except OSError:
        pass
    return f"HTTP {exc.code}: {exc.reason}"


def _series_prompt_context(current_plan: dict[str, Any]) -> str:
    sid = current_plan.get("series_id", "")
    if not sid:
        return ""
    s = get_series(sid)
    if not s:
        return ""
    chars = s.get("characters") or []
    char_lines = ""
    if chars:
        items = [f"  * id=\"{c['id']}\", nama={c['name']} ({c.get('role', 'Tokoh')}), karakter={c.get('personality', '-')}" for c in chars]
        char_lines = "- Daftar Tokoh & Karakter (isi field `character_id` pada tiap shot sesuai pembicaranya):\n" + "\n".join(items) + "\n"
    return (
        f"\nBrief Serial Aktif ({s['name']}):\n"
        f"- Deskripsi serial: {s.get('brief', '-')}\n"
        f"- Gaya & nada acara: {s.get('tone', '-')}\n"
        f"- Target penonton: {s.get('audience', '-')}\n"
        f"- Kalimat pembuka khas: {s.get('opening_phrase', '-')}\n"
        f"- Kalimat penutup khas: {s.get('closing_phrase', '-')}\n"
        f"{char_lines}"
        f"Pertahankan format ({s.get('format')}), suasana ({s.get('mood')}), tempo ({s.get('pace')}), "
        f"suara ({s.get('voice_id')}), dialek ({s.get('dialect')}), dan BGM ({s.get('bgm')}) kecuali user meminta diubah.\n"
    )


def _call_openai_compat(cfg: dict[str, Any], model: str, history: list[dict[str, str]], message: str, current_plan: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    base = _normalize_openai_base(cfg.get("base_url", ""))
    if not base:
        raise ValueError("Alamat server LLM belum diisi.")
    url = f"{base}/chat/completions"
    messages = [{"role": "system", "content": SYSTEM_PROMPT + _series_prompt_context(current_plan)}]
    for item in history[-8:]:
        if item.get("role") in {"user", "assistant"} and item.get("content"):
            messages.append({"role": item["role"], "content": item["content"]})
    messages.append({
        "role": "user",
        "content": (
            f"Rencana video saat ini:\n{json.dumps(current_plan, ensure_ascii=False)}\n\n"
            f"Pesan user: {message}"
        ),
    })
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "ARKUS-Studio/1.0",
    }
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    payload = json.dumps({"model": model, "messages": messages, "temperature": 0.7}).encode("utf-8")
    req = Request(url, data=payload, headers=headers, method="POST")
    with _opener_for(url).open(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"]
    return _extract_json_block(content)


def _call_gemini(cfg: dict[str, Any], history: list[dict[str, str]], message: str, current_plan: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    model = (cfg.get("model") or "gemini-2.5-flash").strip().removeprefix("models/")
    api_key = cfg.get("api_key", "").strip()
    if not api_key:
        raise ValueError("API key Gemini belum diisi.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    contents = []
    for item in history[-8:]:
        role = "model" if item.get("role") == "assistant" else "user"
        if item.get("content"):
            contents.append({"role": role, "parts": [{"text": item["content"]}]})
    contents.append({
        "role": "user",
        "parts": [{
            "text": (
                f"Rencana video saat ini:\n{json.dumps(current_plan, ensure_ascii=False)}\n\n"
                f"Pesan user: {message}"
            )
        }],
    })
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT + _series_prompt_context(current_plan)}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.7},
    }).encode("utf-8")
    req = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "ARKUS-Studio/1.0"},
        method="POST",
    )
    with _opener_for(url).open(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return _extract_json_block(text)


# ---------------------------------------------------------------------------
# Built-in Smart Indonesian Creative Producer (works offline with zero setup)
# ---------------------------------------------------------------------------

def _detect_topic_profile(text: str) -> dict[str, Any]:
    low = text.lower()
    if any(k in low for k in ("kopi", "kafe", "cafe", "kedai", "makanan", "kuliner", "promo", "diskon", "produk", "umkm", "toko", "jualan", "bisnis", "brand")):
        return {
            "category": "promo",
            "mood": "cinematic",
            "is_promo": True,
            "audience": "Calon pelanggan & pengguna media sosial",
        }
    if any(k in low for k in ("berita", "breaking", "info", "pengumuman", "update", "terkini", "laporan", "fakta")):
        return {
            "category": "news",
            "mood": "news",
            "is_promo": False,
            "audience": "Pembaca berita & pemirsa cepat",
        }
    if any(k in low for k in ("edukasi", "belajar", "cara", "tutorial", "tips", "penjelasan", "ilmu", "sains", "bumi", "orbit", "layang", "siklus air")):
        return {
            "category": "edu",
            "mood": "edu",
            "is_promo": False,
            "audience": "Pelajar & penonton yang ingin paham cepat",
        }
    if any(k in low for k in ("minang", "padang", "bukittinggi", "pariaman", "payakumbuh", "wisata", "alam", "budaya", "tradisi", "kampung", "sumatera")):
        return {
            "category": "culture",
            "mood": "fresh",
            "is_promo": False,
            "audience": "Penonton lokal & penikmat cerita budaya",
        }
    return {
        "category": "story",
        "mood": "cinematic",
        "is_promo": False,
        "audience": "Penonton media sosial & komunitas",
    }


def _extract_subject(text: str) -> str:
    cleaned = re.sub(
        r"\b(tolong|bantu|buatkan|buatin|bikin|bikinin|saya|aku|mau|ingin|video|tentang|mengenai|konsep|ide|dong|ya|bro)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = " ".join(cleaned.split()).strip(" .,!?:-")
    if not cleaned or len(cleaned) < 4:
        return "Cerita Pilihan Anda"
    return cleaned[:70].rstrip(" .,")


def _extract_keywords(text: str, category: str) -> str:
    low = text.lower()
    mapping = [
        (("kopi", "kafe", "cafe", "espresso", "latte"), "coffee cup cafe"),
        (("kuliner", "makanan", "restoran", "rendang", "masak"), "indonesian food culinary"),
        (("bumi", "orbit", "antariksa", "planet", "astronaut", "iss"), "earth space orbit"),
        (("layang", "angin", "langit"), "kite flying sky"),
        (("siklus air", "hujan", "awan", "sungai"), "rain clouds water cycle"),
        (("wisata", "alam", "gunung", "pantai", "padang", "minang"), "west sumatra landscape nature"),
        (("teknologi", "ai", "digital", "laptop", "aplikasi"), "modern technology workspace"),
        (("produk", "toko", "fashion", "baju", "skincare"), "product photography minimal studio"),
    ]
    for triggers, kw in mapping:
        if any(t in low for t in triggers):
            return kw
    if category == "news":
        return "city skyline broadcast"
    if category == "edu":
        return "science illustration nature"
    if category == "culture":
        return "indonesia landscape culture"
    return "creative studio lifestyle"


def _apply_preference_nudges(plan: dict[str, Any], msg: str) -> list[str]:
    """Detect user preferences on format, mood, voice, dialect, pace, and brand."""
    low = msg.lower()
    changes: list[str] = []

    if any(k in low for k in ("tiktok", "reels", "shorts", "vertikal", "tegak", "hp", "portrait")):
        plan["format"] = "portrait"
        changes.append("format tegak untuk TikTok/Reels")
    elif any(k in low for k in ("youtube", "mendatar", "landscape", "presentasi", "lebar")):
        plan["format"] = "landscape"
        changes.append("format mendatar untuk YouTube/Presentasi")
    elif any(k in low for k in ("kotak", "square", "feed instagram")):
        plan["format"] = "square"
        changes.append("format kotak")

    if any(k in low for k in ("hangat", "sinematik", "sinema", "dramatis", "elegan emas")):
        plan["mood"] = "cinematic"
        changes.append("suasana Hangat & Sinematik")
    elif any(k in low for k in ("berita", "tegas", "serius", "formal", "breaking")):
        plan["mood"] = "news"
        changes.append("suasana Berita & Tegas")
    elif any(k in low for k in ("edukasi", "segar", "cerah", "tutorial", "belajar")):
        plan["mood"] = "edu"
        changes.append("suasana Edukasi Segar")
    elif any(k in low for k in ("alam", "santai", "budaya", "hijau", "alami")):
        plan["mood"] = "fresh"
        changes.append("suasana Alam & Budaya")
    elif any(k in low for k in ("minimalis", "bersih", "simpel", "kalem", "tenang")):
        plan["mood"] = "minimal"
        changes.append("suasana Minimalis Elegan")

    if any(k in low for k in ("cepat", "dinamis", "ngebut")):
        plan["pace"] = "fast"
        changes.append("tempo cepat")
    elif any(k in low for k in ("santai", "pelan", "lambat")):
        plan["pace"] = "relaxed"
        changes.append("tempo santai")
    elif "tempo normal" in low:
        plan["pace"] = "normal"

    if any(k in low for k in ("agam", "bukittinggi")):
        plan["dialect"] = "agam"
        changes.append("dialek Minang Agam")
    elif "pariaman" in low:
        plan["dialect"] = "pariaman"
        changes.append("dialek Minang Pariaman")
    elif "payakumbuh" in low:
        plan["dialect"] = "payakumbuh"
        changes.append("dialek Minang Payakumbuh")
    elif any(k in low for k in ("minang", "padang", "urang awak")):
        plan["dialect"] = "padang"
        changes.append("dialek Minang Padang")
    elif any(k in low for k in ("bahasa indonesia", "indonesia baku", "logat indonesia")):
        plan["dialect"] = "id"
        changes.append("Bahasa Indonesia")

    if any(k in low for k in ("suara saya", "suara sendiri", "rekam suara", "clone suara")):
        plan["voice_id"] = "voice-clone-needed"
        changes.append("pengisi suara pribadi (perlu rekaman suara)")
    elif any(k in low for k in ("tanpa suara", "bisu", "musik saja", "teks saja")):
        plan["voice_id"] = "none"
        changes.append("tanpa narator suara")
    elif any(k in low for k in ("arset",)):
        plan["voice_id"] = "arset"
        changes.append("suara Arset")
    elif any(k in low for k in ("laki-laki", "pria", "cowok", "suara berat")):
        plan["voice_id"] = "tutur-m1"
        changes.append("suara narator laki-laki")
    elif any(k in low for k in ("perempuan", "wanita", "cewek", "ramah")):
        plan["voice_id"] = "tutur-f1"
        changes.append("suara narator perempuan")

    if any(k in low for k in ("tanpa musik", "hapus musik", "no bgm")):
        plan["bgm"] = "none"
        changes.append("tanpa musik latar")

    brand_match = re.search(r"(?:nama brand|merek|namanya|toko|kedai)\s+[\"']?([A-Za-z0-9 &_-]{2,40})[\"']?", msg, re.IGNORECASE)
    if brand_match:
        plan["brand_name"] = brand_match.group(1).strip()
        changes.append(f"nama brand '{plan['brand_name']}'")

    return changes


def _build_draft_shots(subject: str, profile: dict[str, Any], kw: str, raw_msg: str) -> list[dict[str, Any]]:
    cat = profile["category"]
    clean_subj = subject[0].upper() + subject[1:] if subject else "Topik Utama"

    if cat == "promo":
        return [
            _new_shot(
                "Kenapa Harus Ini?",
                f"Lagi cari {subject.lower()} yang beda dari biasanya? Ini dia yang paling banyak dicari hari ini.",
                f"Shot pembuka close-up estetik {subject} dengan pencahayaan hangat untuk menarik perhatian di 3 detik pertama.",
                role="hook",
                search_keywords=kw,
            ),
            _new_shot(
                "Keunggulan Utama",
                f"Setiap detailnya disiapkan dengan teliti, memadukan rasa autentik dan kualitas terbaik yang bikin nagih.",
                f"Shot medium menampilkan proses atau detail utama {subject} dengan gerakan kamera perlahan.",
                role="story",
                search_keywords=kw,
            ),
            _new_shot(
                "Suasana & Pengalaman",
                f"Cocok banget untuk menemani waktu santai kamu bareng teman atau keluarga setiap hari.",
                f"Shot lebar memperlihatkan suasana nyaman, orang menikmati {subject}, atau kemasan rapi.",
                role="highlight",
                search_keywords=f"{kw} cozy",
            ),
            _new_shot(
                "Kunjungi Sekarang",
                f"Yuk rasakan langsung keistimewaannya sekarang juga, jangan sampai kehabisan!",
                f"Shot penutup rapi menampilkan produk utama dan ruang bersih untuk judul ajakan.",
                role="cta",
                search_keywords=kw,
            ),
        ]

    if cat == "news":
        return [
            _new_shot(
                clean_subj[:55],
                f"Kabar penting hari ini mengenai {subject.lower()} yang perlu langsung kamu ketahui.",
                f"Visual pembuka tegas terkait {subject} dengan nuansa editorial berita.",
                role="hook",
                search_keywords=kw,
            ),
            _new_shot(
                "Fakta di Lapangan",
                f"Perkembangan terbaru menunjukkan perubahan nyata yang langsung berdampak ke banyak orang.",
                f"Cuplikan visual utama yang menggambarkan situasi {subject}.",
                role="story",
                search_keywords=kw,
            ),
            _new_shot(
                "Apa Artinya Bagi Kita?",
                f"Langkah adaptasi dan kesiapan menjadi kunci utama agar kita tetap selangkah lebih maju.",
                f"Visual pendukung suasana kerja atau masyarakat yang relevan dengan {subject}.",
                role="cta",
                search_keywords=f"{kw} modern",
            ),
        ]

    if cat == "edu":
        return [
            _new_shot(
                f"Mengenal {clean_subj[:42]}",
                f"Pernah kepikiran bagaimana {subject.lower()} bekerja di sekitar kita? Yuk kita bahas secara ringkas.",
                f"Visual pembuka yang jelas dan memancing rasa ingin tahu tentang {subject}.",
                role="hook",
                search_keywords=kw,
            ),
            _new_shot(
                "Cara Kerjanya",
                f"Semuanya berawal dari proses sederhana yang saling terhubung dan menghasilkan efek yang besar.",
                f"Diagram atau foto ilustratif yang menjelaskan inti proses {subject}.",
                role="story",
                search_keywords=kw,
            ),
            _new_shot(
                "Inti Pentingnya",
                f"Dengan memahami prinsip dasarnya, kita bisa melihat hal sehari-hari dengan cara yang lebih cerdas.",
                f"Visual ringkasan yang bersih dan mudah diingat tentang {subject}.",
                role="cta",
                search_keywords=kw,
            ),
        ]

    if cat == "culture":
        return [
            _new_shot(
                clean_subj[:55],
                f"Ada cerita menarik dari {subject.lower()} yang selalu bikin rindu untuk diceritakan lagi.",
                f"Shot pembuka pemandangan atau suasana khas yang hangat tentang {subject}.",
                role="hook",
                search_keywords=kw,
            ),
            _new_shot(
                "Cerita & Tradisi",
                f"Dari generasi ke generasi, kehangatan dan keasliannya tetap terjaga hingga hari ini.",
                f"Shot detail suasana lokal, aktivitas warga, atau ciri khas {subject}.",
                role="story",
                search_keywords=kw,
            ),
            _new_shot(
                "Mari Lestarikan",
                f"Yuk bagikan cerita ini agar semakin banyak orang mengenal keindahannya.",
                f"Shot penutup panorama luas yang menenangkan.",
                role="cta",
                search_keywords=kw,
            ),
        ]

    return [
        _new_shot(
            clean_subj[:55],
            f"Ini adalah kisah singkat tentang {subject.lower()} yang wajib kamu simak sampai habis.",
            f"Shot pembuka yang kuat dan menggugah rasa penasaran tentang {subject}.",
            role="hook",
            search_keywords=kw,
        ),
        _new_shot(
            "Bagian Inti",
            f"Di balik setiap langkah kecil, ada proses dan suasana yang membuatnya terasa begitu bermakna.",
            f"Shot utama menampilkan momen atau objek inti dari {subject}.",
            role="story",
            search_keywords=kw,
        ),
        _new_shot(
            "Penutup",
            f"Sekarang giliranmu untuk mencobanya dan melihat sendiri hasilnya.",
            f"Shot penutup yang bersih dan berkesan.",
            role="cta",
            search_keywords=kw,
        ),
    ]


def _builtin_producer_turn(message: str, current_plan: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    plan = normalize_plan(current_plan)
    low = message.lower().strip()
    has_shots = len(plan["shots"]) > 0

    greeting_only = (
        not has_shots
        and len(low.split()) <= 8
        and any(g in low for g in ("halo", "hai", "hello", "assalamualaikum", "pagi", "siang", "sore", "malam", "siapa kamu", "namamu"))
        and not any(t in low for t in ("video", "bikin", "buat", "promo", "edukasi", "berita", "cerita"))
    )
    if greeting_only:
        return (
            "Halo! Saya **ARKUS** — panggil saja **Kus** 👋\n"
            "Saya asisten produksi videomu di sini. Ceritakan saja ide videonya (mau untuk TikTok, Reels, atau YouTube), "
            "nanti Kus bantu susun konsep, dialog, shotlist, dan suasananya sampai jadi video!",
            plan,
        )

    # Check if user wants to edit a specific shot (e.g. "ubah dialog shot 2 jadi ...", "hapus shot 3", "tambah adegan ...")
    shot_edit = re.search(r"(?:shot|adegan|scene)\s*(\d+)", low)
    if has_shots and any(k in low for k in ("hapus", "buang")) and shot_edit:
        idx = int(shot_edit.group(1)) - 1
        if 0 <= idx < len(plan["shots"]) and len(plan["shots"]) > 1:
            removed = plan["shots"].pop(idx)
            return (
                f"Siap, **Shot {idx + 1} ({removed['title']})** sudah dihapus dari shotlist. Total sekarang ada {len(plan['shots'])} adegan.",
                normalize_plan(plan),
            )

    if has_shots and any(k in low for k in ("tambah shot", "tambah adegan", "tambahkan adegan", "tambahan adegan")):
        topic = re.sub(r"^.*?(?:tentang|soal|berisi)\s+", "", message, flags=re.IGNORECASE).strip()
        if len(topic) > 5 and topic.lower() != low:
            title = topic[:42].capitalize()
            dialogue = topic
        else:
            title = "Poin Tambahan"
            dialogue = "Jangan lewatkan momen spesial ini, langsung simpan dan bagikan ke teman terdekatmu."
        plan["shots"].append(
            _new_shot(
                title,
                dialogue,
                f"Visual tambahan yang mendukung bagian '{title}'.",
                role="cta",
                search_keywords=_extract_keywords(message, "story"),
            )
        )
        return (
            f"Sip! Saya tambahkan **Shot {len(plan['shots'])}: {title}** ke rencana video. Kamu bisa ubah teks dialognya langsung di papan kanan.",
            normalize_plan(plan),
        )

    if has_shots and shot_edit and any(k in low for k in ("ubah", "ganti", "revisi", "perbaiki", "edit")):
        idx = int(shot_edit.group(1)) - 1
        if 0 <= idx < len(plan["shots"]):
            new_text = re.sub(r"^.*?(?:jadi|menjadi|:)\s*", "", message, flags=re.IGNORECASE).strip(" \"'")
            if new_text and len(new_text) > 4:
                if "visual" in low or "gambar" in low or "video" in low:
                    plan["shots"][idx]["visual_description"] = new_text[:280]
                    plan["shots"][idx]["search_keywords"] = _extract_keywords(new_text, "story")
                    return f"Oke, rencana visual **Shot {idx + 1}** sudah diperbarui: *\"{new_text}\"*.", normalize_plan(plan)
                if "judul" in low:
                    plan["shots"][idx]["title"] = new_text[:80]
                    return f"Judul layar **Shot {idx + 1}** sudah diganti menjadi **\"{new_text}\"**.", normalize_plan(plan)
                plan["shots"][idx]["dialogue"] = new_text[:500]
                return f"Dialog **Shot {idx + 1}** sudah disesuaikan menjadi: *\"{new_text}\"*.", normalize_plan(plan)

    if has_shots and any(k in low for k in ("persingkat", "lebih singkat", "ringkas", "terlalu panjang")):
        pref_changes = _apply_preference_nudges(plan, message)
        if len(plan["shots"]) > 3:
            plan["shots"] = plan["shots"][:3]
        for s in plan["shots"]:
            words = s["dialogue"].split()
            if len(words) > 16:
                s["dialogue"] = " ".join(words[:15]).rstrip(".,") + "."
        plan["pace"] = "fast"
        extra = f" (sekalian disesuaikan ke {', '.join(pref_changes)})" if pref_changes else ""
        return (
            f"Sudah diringkas{extra}! Sekarang videonya lebih padat (3 shot inti dengan tempo cepat dan dialog lebih singkat).",
            normalize_plan(plan),
        )

    # Check if user is purely adjusting preferences on an existing plan
    pref_changes = _apply_preference_nudges(plan, message)
    is_pure_pref = has_shots and pref_changes and len(message.split()) <= 16 and not any(
        k in low for k in ("buatkan video", "bikin video", "ide baru", "ganti topik", "video tentang")
    )
    if is_pure_pref:
        summary_changes = ", ".join(pref_changes)
        return (
            f"Beres! Saya sudah sesuaikan rencana video dengan **{summary_changes}**. Cek papan rencana di sebelah kanan — kalau dialog atau shotlist ada yang ingin diubah lagi, tinggal bilang ya.",
            normalize_plan(plan),
        )

    # Otherwise treat as a new video idea or full concept brainstorm
    active_series = get_series(plan.get("series_id", "")) if plan.get("series_id") else None
    profile = _detect_topic_profile(message)
    subject = _extract_subject(message)
    kw = _extract_keywords(message, profile["category"])
    if active_series:
        plan["title"] = f"{active_series['name']} — {subject[:55]}" if subject != "Cerita Pilihan Anda" else f"{active_series['name']} — Episode Baru"
        plan["concept"] = (
            f"Episode bertema {subject} untuk serial {active_series['name']}. "
            f"{active_series.get('brief', '')}"
        ).strip()[:400]
        plan["audience"] = active_series.get("audience") or profile["audience"]
        plan["format"] = active_series.get("format", plan["format"])
        plan["mood"] = active_series.get("mood", plan["mood"])
        plan["pace"] = active_series.get("pace", plan["pace"])
        plan["voice_id"] = active_series.get("voice_id", plan["voice_id"])
        plan["dialect"] = active_series.get("dialect", plan["dialect"])
        plan["bgm"] = active_series.get("bgm", plan["bgm"])
        plan["brand_name"] = active_series.get("brand_name") or active_series.get("name", "")
        plan["logo_src"] = active_series.get("logo_src", "")
        plan["characters"] = active_series.get("characters") or []
    else:
        plan["title"] = subject[:70] if subject != "Cerita Pilihan Anda" else "Konsep Video Kreatif"
        plan["concept"] = f"Video {FORMAT_PRESETS[plan['format']]['label'].lower()} bertema {subject} dengan pendekatan yang ringkas dan memikat."
        plan["audience"] = profile["audience"]
        plan["mood"] = profile["mood"]
        plan["is_promo"] = profile["is_promo"]
    _apply_preference_nudges(plan, message)
    shots = _build_draft_shots(subject, profile, kw, message)
    if active_series and shots:
        opening = (active_series.get("opening_phrase") or "").strip()
        closing = (active_series.get("closing_phrase") or "").strip()
        if opening:
            shots[0]["dialogue"] = f"{opening} {shots[0]['dialogue']}".strip()[:600]
        if closing:
            shots[-1]["dialogue"] = f"{shots[-1]['dialogue']} {closing}".strip()[:600]
    chars = plan.get("characters") or []
    if chars and shots:
        for s_idx, sh in enumerate(shots):
            chosen = chars[s_idx % len(chars)]
            sh["character_id"] = chosen.get("id", "")
            sh["character_name"] = chosen.get("name", "")
    plan["shots"] = shots
    plan = normalize_plan(plan)

    mood_label = MOOD_PRESETS[plan["mood"]]["label"]
    fmt_label = FORMAT_PRESETS[plan["format"]]["label"]
    missing_count = sum(1 for s in plan["shots"] if not s["asset_src"])

    reply_lines = [
        f"Mantap! Kus sudah menyusun konsep awal untuk **{plan['title']}**:",
        f"- **Format & Suasana:** {fmt_label}, suasana **{mood_label}**",
        f"- **Alur Shotlist:** {len(plan['shots'])} adegan dari pembuka (hook) sampai penutup.",
        "",
        "Silakan cek **dialog & shotlist** di papan kanan. Kita bisa diskusi dulu kalau mau:",
        "- Ubah suasana, gaya bahasa (termasuk logat Minang), atau suara narator",
        "- Revisi dialog di shot tertentu",
    ]
    if missing_count:
        reply_lines.append(
            f"\nCatatan dari Kus: ada **{missing_count} adegan** yang belum punya foto/video. Nanti di tab **Lengkapi Bahan**, kamu bisa langsung unggah, cari foto gratis, atau buat visual otomatis dalam 1 klik!"
        )
    return "\n".join(reply_lines), plan


def discuss_with_producer(
    message: str,
    history: list[dict[str, str]],
    current_plan: dict[str, Any],
) -> dict[str, Any]:
    """Run one conversational planning turn with the active LLM or built-in producer."""
    cfg = load_llm_config()
    status = detect_llm_status(cfg)
    mode = status["active_mode"]
    clean_msg = " ".join((message or "").split()).strip()
    if not clean_msg:
        raise ValueError("Tulis ide atau pertanyaan untuk didiskusikan.")

    plan = normalize_plan(current_plan)
    reply = ""
    proposed: dict[str, Any] | None = None
    used_mode = mode
    conn_error = ""

    try:
        if mode == "gemini":
            reply, proposed = _call_gemini(cfg, history, clean_msg, plan)
        elif mode in {"ollama", "openai"}:
            model = status.get("model") or cfg.get("model") or "llama3.1"
            reply, proposed = _call_openai_compat(cfg, model, history, clean_msg, plan)
    except HTTPError as exc:
        used_mode = "builtin-fallback"
        conn_error = _read_http_error(exc)
    except (URLError, OSError, KeyError, IndexError, ValueError) as exc:
        used_mode = "builtin-fallback"
        conn_error = str(exc)

    if proposed is not None:
        updated_plan = normalize_plan(proposed, fallback=plan)
    elif used_mode == "builtin":
        reply, updated_plan = _builtin_producer_turn(clean_msg, plan)
    elif used_mode == "builtin-fallback":
        reply, updated_plan = _builtin_producer_turn(clean_msg, plan)
        if conn_error:
            reply = (
                f"⚠️ Model AI eksternal belum terhubung ({conn_error}). "
                f"Sementara dibantu oleh Kus Asisten Lokal:\n\n{reply}"
            )
    else:
        updated_plan = plan

    return {
        "reply": reply,
        "plan": updated_plan,
        "llm": {**status, "used_mode": used_mode, "error": conn_error},
    }
