"""Voice profile manager for zero-shot cloning (user voice, custom speakers, Minang speakers)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ARSET_PROFILE_DIR, FFMPEG, MAX_UPLOAD_BYTES, NO_WINDOW, PROFILES_DIR

PROFILE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".webm", ".flac"}


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return round(w.getnframes() / float(w.getframerate()), 3)


def _normalize_reference_audio(src: Path, dst: Path) -> None:
    """Convert uploaded/recorded audio into clean 24kHz mono PCM16 WAV with gentle silence trim & loudnorm."""
    ffmpeg = FFMPEG or "ffmpeg"
    af = (
        "silenceremove=start_periods=1:start_silence=0.15:start_threshold=-45dB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.15:start_threshold=-45dB,areverse,"
        "highpass=f=70,loudnorm=I=-18:TP=-2:LRA=7"
    )
    res = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(src),
            "-af",
            af,
            "-ar",
            "24000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        creationflags=NO_WINDOW,
    )
    if res.returncode != 0 or not dst.is_file():
        raise ValueError(f"Gagal memproses audio referensi: {res.stderr.strip() or 'format tidak didukung'}")


def list_profiles() -> list[dict[str, Any]]:
    """List all Voice Profiles (built-in Arset + custom user profiles)."""
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    profiles: list[dict[str, Any]] = []

    # Built-in Arset profile from .runtime/voice-clone
    arset_wav = ARSET_PROFILE_DIR / "reference.wav"
    arset_txt = ARSET_PROFILE_DIR / "reference.txt"
    if arset_wav.is_file() and arset_txt.is_file():
        profiles.append({
            "id": "arset",
            "name": "Arset Kusnadi (Bawaan Lokal)",
            "dialect_hint": "id",
            "reference_text": arset_txt.read_text(encoding="utf-8").strip(),
            "reference_wav": str(arset_wav),
            "duration_sec": _wav_duration(arset_wav),
            "builtin": True,
            "created_at": None,
        })

    for folder in sorted(PROFILES_DIR.iterdir()):
        if not folder.is_dir():
            continue
        wav_path = folder / "reference.wav"
        txt_path = folder / "reference.txt"
        meta_path = folder / "meta.json"
        if not wav_path.is_file() or not txt_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        profiles.append({
            "id": folder.name,
            "name": meta.get("name", folder.name),
            "dialect_hint": meta.get("dialect_hint", "id"),
            "notes": meta.get("notes", ""),
            "reference_text": txt_path.read_text(encoding="utf-8").strip(),
            "reference_wav": str(wav_path),
            "duration_sec": _wav_duration(wav_path),
            "builtin": False,
            "created_at": meta.get("created_at"),
        })
    return profiles


def get_profile(profile_id: str) -> dict[str, Any] | None:
    for item in list_profiles():
        if item["id"] == profile_id:
            return item
    return None


def create_profile(
    profile_id: str,
    name: str,
    reference_text: str,
    audio_bytes: bytes,
    filename: str = "recording.webm",
    dialect_hint: str = "id",
    notes: str = "",
) -> dict[str, Any]:
    """Create or update a reusable Voice Profile from recorded or uploaded audio."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", profile_id.strip().lower()).strip("-")
    if not PROFILE_SLUG_RE.fullmatch(slug) or slug in {"arset", "none", "auto"}:
        raise ValueError("ID profil harus 2-41 karakter (huruf kecil, angka, '-', '_') dan bukan 'arset'/'auto'/'none'.")
    ref_text = " ".join(reference_text.split()).strip()
    if len(ref_text) < 5:
        raise ValueError("Teks transkrip referensi minimal 5 karakter (tulis persis yang diucapkan pada rekaman).")
    if not audio_bytes or len(audio_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("Ukuran audio referensi harus antara 1 byte dan 64 MiB.")

    ext = Path(filename).suffix.lower() or ".wav"
    if ext not in ALLOWED_AUDIO_EXTS:
        raise ValueError(f"Format audio tidak didukung ({ext}). Gunakan WAV, MP3, M4A, OGG, FLAC, atau WebM.")

    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="profile-") as tmp:
        raw_path = Path(tmp) / f"input{ext}"
        clean_wav = Path(tmp) / "reference.wav"
        raw_path.write_bytes(audio_bytes)
        _normalize_reference_audio(raw_path, clean_wav)
        duration = _wav_duration(clean_wav)
        if duration < 1.5 or duration > 30.0:
            raise ValueError(f"Durasi audio referensi ({duration:.1f} dtk) harus antara 1.5 sampai 30 detik.")

        dest = PROFILES_DIR / slug
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(clean_wav, dest / "reference.wav")
        (dest / "reference.txt").write_text(ref_text + "\n", encoding="utf-8")
        meta = {
            "id": slug,
            "name": name.strip() or slug,
            "dialect_hint": dialect_hint,
            "notes": notes.strip(),
            "duration_sec": duration,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        (dest / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_profile(slug)  # type: ignore[return-value]


def delete_profile(profile_id: str) -> bool:
    slug = profile_id.strip().lower()
    if slug == "arset" or not PROFILE_SLUG_RE.fullmatch(slug):
        return False
    target = PROFILES_DIR / slug
    if target.is_dir():
        shutil.rmtree(target)
        return True
    return False
