"""External AI adapters for LLM connection test, External TTS Audio, and External Video/Visual generation."""
from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import tempfile
import time
import uuid
import wave
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from audio_studio.config import FFMPEG, NO_WINDOW
from engine.library import store_media

from .config import load_ai_settings


DEFAULT_HEADERS = {
    "User-Agent": "ARKUS-Studio/1.0",
    "Accept": "application/json",
}


def _http_opener(url: str):
    if "127.0.0.1" in url or "localhost" in url:
        return build_opener(ProxyHandler({}))
    return build_opener()


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: float = 90.0) -> tuple[bytes, str]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {**DEFAULT_HEADERS, "Content-Type": "application/json", **(headers or {})}
    req = Request(url, data=body, headers=req_headers, method="POST")
    with _http_opener(url).open(req, timeout=timeout) as resp:
        return resp.read(), resp.headers.get("Content-Type", "")


def _http_get_bytes(url: str, headers: dict[str, str] | None = None, timeout: float = 60.0) -> tuple[bytes, str]:
    req_headers = {**DEFAULT_HEADERS, **(headers or {})}
    req = Request(url, headers=req_headers, method="GET")
    with _http_opener(url).open(req, timeout=timeout) as resp:
        return resp.read(), resp.headers.get("Content-Type", "")


def _normalize_openai_base(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/audio/speech", "/images/generations"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    if url and url.count("/") <= 2:
        url = f"{url}/v1"
    return url


def _decode_http_error(exc: HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", errors="replace").strip()
        if raw:
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    err = data.get("error")
                    if isinstance(err, dict) and err.get("message"):
                        return f"HTTP {exc.code}: {err['message']}"
                    if isinstance(err, str):
                        return f"HTTP {exc.code}: {err}"
                    if data.get("message"):
                        return f"HTTP {exc.code}: {data['message']}"
            except ValueError:
                pass
            return f"HTTP {exc.code}: {raw[:200]}"
    except OSError:
        pass
    return f"HTTP {exc.code}: {exc.reason}"


def _convert_audio_to_wav(raw_bytes: bytes, suffix: str, destination: Path) -> float:
    ffmpeg = FFMPEG or "ffmpeg"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="arkus-ext-aud-") as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(raw_bytes)
        res = subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(src), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(destination)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            creationflags=NO_WINDOW,
        )
        if res.returncode != 0 or not destination.is_file():
            raise RuntimeError(f"Gagal memproses audio eksternal: {res.stderr.strip()}")
    with wave.open(str(destination), "rb") as w:
        return round(w.getnframes() / float(w.getframerate()), 3)


def external_audio_voice_entry(settings: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
    audio_cfg = (settings or load_ai_settings())["audio"]
    provider = audio_cfg.get("provider", "local")
    if provider == "local":
        return None
    provider_names = {
        "openai_tts": "OpenAI TTS",
        "elevenlabs": "ElevenLabs",
        "custom_http": "TTS Eksternal",
    }
    pname = provider_names.get(provider, "Audio Eksternal")
    custom_label = (audio_cfg.get("label") or "").strip() or pname
    return {
        "id": f"external:{provider}",
        "name": f"🌐 {custom_label} ({pname})",
        "engine": f"external-{provider}",
        "languages": ["id", "en", "minang"],
        "available": True,
        "speed_class": "external",
    }


def synthesize_external_audio(
    text: str,
    destination: Path,
    audio_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate voiceover WAV from configured external TTS provider."""
    cfg = audio_cfg or load_ai_settings()["audio"]
    provider = cfg.get("provider", "local")
    if provider == "local":
        raise ValueError("Layanan audio eksternal belum diaktifkan di Pengaturan AI.")

    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("model") or "").strip()
    voice_id = (cfg.get("voice_id") or "").strip()
    base_url = (cfg.get("base_url") or "").strip().rstrip("/")

    if provider == "openai_tts":
        endpoint = _normalize_openai_base(base_url or "https://api.openai.com/v1") + "/audio/speech"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        raw, ctype = _http_post_json(
            endpoint,
            {
                "model": model or "gpt-4o-mini-tts",
                "voice": voice_id or "alloy",
                "input": text,
                "response_format": "wav",
            },
            headers=headers,
        )
        suffix = ".mp3" if "mpeg" in ctype else ".wav"
    elif provider == "elevenlabs":
        if not api_key:
            raise ValueError("API key ElevenLabs belum diisi di Pengaturan AI.")
        vid = voice_id or "21m00Tcm4TlvDq8ikWAM"
        endpoint = f"{base_url or 'https://api.elevenlabs.io/v1'}/text-to-speech/{vid}"
        raw, _ctype = _http_post_json(
            endpoint,
            {
                "text": text,
                "model_id": model or "eleven_multilingual_v2",
            },
            headers={"xi-api-key": api_key, "Accept": "audio/mpeg"},
        )
        suffix = ".mp3"
    elif provider == "custom_http":
        if not base_url:
            raise ValueError("Alamat endpoint server audio eksternal belum diisi.")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        raw, ctype = _http_post_json(
            base_url,
            {"text": text, "voice": voice_id, "model": model},
            headers=headers,
        )
        if "application/json" in ctype:
            payload = json.loads(raw.decode("utf-8"))
            if payload.get("audio_base64"):
                raw = base64.b64decode(payload["audio_base64"])
                suffix = "." + str(payload.get("format", "wav")).lstrip(".")
            elif payload.get("audio_url"):
                raw, dl_type = _http_get_bytes(payload["audio_url"], headers=headers)
                suffix = ".mp3" if "mpeg" in dl_type else ".wav"
            else:
                raise RuntimeError("Respon JSON server audio tidak memuat audio_base64 atau audio_url.")
        else:
            suffix = ".mp3" if "mpeg" in ctype else (".ogg" if "ogg" in ctype else ".wav")
    else:
        raise ValueError(f"Provider audio eksternal tidak dikenali: {provider}")

    dur = _convert_audio_to_wav(raw, suffix, destination)
    return {"duration_sec": dur, "spoken_text": text, "provider": provider}


def _aspect_to_size(fmt_id: str) -> str:
    if fmt_id == "portrait":
        return "1024x1792"
    if fmt_id == "landscape":
        return "1792x1024"
    return "1024x1024"


def _ext_from_content_type(ctype: str, fallback: str = ".png") -> str:
    low = (ctype or "").lower()
    if "mp4" in low:
        return ".mp4"
    if "webm" in low:
        return ".webm"
    if "jpeg" in low or "jpg" in low:
        return ".jpg"
    if "webp" in low:
        return ".webp"
    if "png" in low:
        return ".png"
    return fallback


def generate_external_visual(
    prompt: str,
    format_id: str = "portrait",
    shot_index: int = 0,
    video_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate an image or video clip using the configured external AI Video/Image provider."""
    cfg = video_cfg or load_ai_settings()["video"]
    provider = cfg.get("provider", "local")
    if provider == "local":
        raise ValueError("Layanan Video / Visual eksternal belum diaktifkan di Pengaturan AI.")

    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("model") or "").strip()
    base_url = (cfg.get("base_url") or "").strip().rstrip("/")
    clean_prompt = " ".join(prompt.split()).strip()[:800] or "Cinematic clean studio visual"

    media_bytes = b""
    ext = ".png"

    if provider == "openai_image":
        endpoint = _normalize_openai_base(base_url or "https://api.openai.com/v1") + "/images/generations"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        raw, _ = _http_post_json(
            endpoint,
            {
                "model": model or "dall-e-3",
                "prompt": clean_prompt,
                "size": _aspect_to_size(format_id),
                "response_format": "b64_json",
            },
            headers=headers,
            timeout=120.0,
        )
        data = json.loads(raw.decode("utf-8"))
        item = data["data"][0]
        if item.get("b64_json"):
            media_bytes = base64.b64decode(item["b64_json"])
        elif item.get("url"):
            media_bytes, dl_type = _http_get_bytes(item["url"])
            ext = _ext_from_content_type(dl_type, ".png")
    elif provider == "gemini_imagen":
        if not api_key:
            raise ValueError("API key Gemini/Imagen belum diisi di Pengaturan AI.")
        mdl = model or "imagen-3.0-generate-002"
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:predict?key={api_key}"
        aspect = "9:16" if format_id == "portrait" else ("16:9" if format_id == "landscape" else "1:1")
        raw, _ = _http_post_json(
            endpoint,
            {
                "instances": [{"prompt": clean_prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": aspect},
            },
            timeout=120.0,
        )
        data = json.loads(raw.decode("utf-8"))
        b64 = data["predictions"][0]["bytesBase64Encoded"]
        media_bytes = base64.b64decode(b64)
        ext = ".png"
    elif provider == "comfyui":
        host = base_url or "http://127.0.0.1:8188"
        # Check ComfyUI availability and run user-supplied workflow if available or raise helpful message
        _http_get_bytes(f"{host}/system_stats", timeout=5.0)
        raise RuntimeError(
            "ComfyUI terhubung! Untuk workflow ComfyUI otomatis, hubungkan wrapper HTTP ke /api/generate "
            "lalu pilih mode Custom HTTP Endpoint."
        )
    elif provider == "custom_http":
        if not base_url:
            raise ValueError("Alamat endpoint AI Video / Gambar eksternal belum diisi.")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        aspect = "9:16" if format_id == "portrait" else ("16:9" if format_id == "landscape" else "1:1")
        raw, ctype = _http_post_json(
            base_url,
            {"prompt": clean_prompt, "aspect": aspect, "model": model},
            headers=headers,
            timeout=180.0,
        )
        if "application/json" in ctype:
            payload = json.loads(raw.decode("utf-8"))
            dl_url = payload.get("video_url") or payload.get("image_url") or payload.get("url")
            b64_data = payload.get("video_base64") or payload.get("image_base64") or payload.get("base64")
            if b64_data:
                media_bytes = base64.b64decode(b64_data)
                ext = "." + str(payload.get("format", "mp4" if payload.get("video_base64") else "png")).lstrip(".")
            elif dl_url:
                media_bytes, dl_type = _http_get_bytes(dl_url, headers=headers, timeout=120.0)
                ext = _ext_from_content_type(dl_type, ".mp4" if "mp4" in dl_url.lower() else ".png")
            else:
                raise RuntimeError("Respon JSON endpoint eksternal tidak memuat URL atau base64 media.")
        else:
            media_bytes = raw
            ext = _ext_from_content_type(ctype, ".png")
    else:
        raise ValueError(f"Provider video/visual eksternal tidak dikenali: {provider}")

    if not media_bytes:
        raise RuntimeError("Media hasil generate eksternal kosong.")

    slug = re.sub(r"[^a-z0-9]+", "-", clean_prompt.lower()).strip("-")[:28] or "ai-visual"
    filename = f"ext-{shot_index + 1}-{slug}-{uuid.uuid4().hex[:6]}{ext}"
    return store_media(filename, io.BytesIO(media_bytes), len(media_bytes), tags=f"external ai {clean_prompt[:120]}")


def test_provider_connection(section: str, candidate: dict[str, Any] | None = None) -> dict[str, Any]:
    """Quick connectivity test for LLM, Audio, or Video external provider."""
    saved = load_ai_settings()
    cfg = {**saved.get(section, {}), **(candidate or {})}
    if candidate and not (candidate.get("api_key") or "").strip():
        cfg["api_key"] = saved.get(section, {}).get("api_key", "")

    provider = cfg.get("provider", "local")
    base_url = (cfg.get("base_url") or "").strip().rstrip("/")
    api_key = (cfg.get("api_key") or "").strip()

    try:
        if section == "llm":
            if provider == "builtin":
                return {"ok": True, "message": "Asisten Lokal (Kus) selalu siap tanpa internet."}
            if provider == "gemini" or (provider == "auto" and api_key and "generativelanguage.googleapis.com" in base_url):
                if not api_key:
                    return {"ok": False, "message": "API key Gemini belum diisi."}
                url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
                raw, _ = _http_get_bytes(url, timeout=8.0)
                models = [
                    m.get("name", "").removeprefix("models/")
                    for m in json.loads(raw.decode("utf-8")).get("models", [])
                    if "generateContent" in m.get("supportedGenerationMethods", [])
                ]
                return {"ok": True, "models": models, "message": f"Terhubung ke Gemini API ({len(models)} model siap pakai)."}
            if provider == "ollama" or (provider == "auto" and not api_key):
                root = base_url[:-3] if base_url.endswith("/v1") else (base_url or "http://127.0.0.1:11434")
                try:
                    raw, _ = _http_get_bytes(f"{root}/api/tags", timeout=3.0)
                except OSError:
                    if provider == "auto":
                        return {"ok": True, "message": "Ollama belum berjalan; Kus memakai Asisten Lokal bawaan."}
                    return {"ok": False, "message": f"Ollama belum aktif di {root}. Jalankan Ollama terlebih dahulu."}
                models = [m.get("name") for m in json.loads(raw.decode("utf-8")).get("models", []) if m.get("name")]
                if not models:
                    return {"ok": False, "message": "Ollama aktif tapi belum ada model yang terpasang (jalankan: ollama pull llama3.1)."}
                return {"ok": True, "models": models, "message": f"Ollama lokal aktif ({', '.join(models[:3])})."}
            if provider in {"openai", "groq", "openrouter", "deepseek"} and not api_key:
                return {"ok": False, "message": "API key belum diisi."}
            norm_base = _normalize_openai_base(base_url)
            if not norm_base:
                return {"ok": False, "message": "Alamat server LLM belum diisi."}
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            raw, _ = _http_get_bytes(f"{norm_base}/models", headers=headers, timeout=10.0)
            payload = json.loads(raw.decode("utf-8"))
            models = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict) and m.get("id")]
            return {"ok": True, "models": models[:15], "message": f"Terhubung! ({len(models)} model tersedia)."}

        if section == "audio":
            if provider == "local":
                return {"ok": True, "message": "Menggunakan Audio Studio lokal bawaan."}
            if provider == "elevenlabs":
                if not api_key:
                    return {"ok": False, "message": "API key ElevenLabs belum diisi."}
                raw, _ = _http_get_bytes("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": api_key}, timeout=8.0)
                count = len(json.loads(raw.decode("utf-8")).get("voices", []))
                return {"ok": True, "message": f"Terhubung ke ElevenLabs ({count} suara tersedia)."}
            if provider == "openai_tts":
                if not api_key and "api.openai.com" in (base_url or "https://api.openai.com/v1"):
                    return {"ok": False, "message": "API key OpenAI TTS belum diisi."}
                endpoint = _normalize_openai_base(base_url or "https://api.openai.com/v1") + "/models"
                headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                _http_get_bytes(endpoint, headers=headers, timeout=8.0)
                return {"ok": True, "message": "Server OpenAI/Compatible TTS siap digunakan."}
            if not base_url:
                return {"ok": False, "message": "Alamat server Audio eksternal belum diisi."}
            return {"ok": True, "message": f"Endpoint Audio eksternal tersimpan ({base_url})."}

        if section == "video":
            if provider == "local":
                return {"ok": True, "message": "Menggunakan Kartu Visual Lokal & Wikimedia Commons."}
            if provider == "comfyui":
                host = base_url or "http://127.0.0.1:8188"
                _http_get_bytes(f"{host}/system_stats", timeout=4.0)
                return {"ok": True, "message": f"Terhubung ke ComfyUI lokal ({host})."}
            if provider == "gemini_imagen":
                if not api_key:
                    return {"ok": False, "message": "API key Gemini/Imagen belum diisi."}
                url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
                _http_get_bytes(url, timeout=8.0)
                return {"ok": True, "message": "Terhubung ke Google Imagen / Gemini API."}
            if provider == "openai_image":
                if not api_key and "api.openai.com" in (base_url or "https://api.openai.com/v1"):
                    return {"ok": False, "message": "API key OpenAI belum diisi."}
                endpoint = _normalize_openai_base(base_url or "https://api.openai.com/v1") + "/models"
                headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                _http_get_bytes(endpoint, headers=headers, timeout=8.0)
                return {"ok": True, "message": "Server OpenAI Image siap digunakan."}
            if not base_url:
                return {"ok": False, "message": "Alamat endpoint Video/Visual eksternal belum diisi."}
            return {"ok": True, "message": f"Endpoint Video eksternal tersimpan ({base_url})."}
    except HTTPError as exc:
        return {"ok": False, "message": f"Gagal terhubung ({_decode_http_error(exc)})"}
    except (URLError, OSError, ValueError, KeyError) as exc:
        return {"ok": False, "message": f"Gagal terhubung: {exc}"}

    return {"ok": False, "message": "Kategori tidak dikenali."}
