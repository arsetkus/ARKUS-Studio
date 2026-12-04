"""Shared configuration and runtime path discovery for ARKUS Audio Studio."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDIO_DIR = Path(__file__).resolve().parent
RUNTIME_DIR = ROOT / ".runtime"
ASSETS_DIR = ROOT / "assets"

DATA_DIR = RUNTIME_DIR / "audio-studio"
GENERATED_DIR = ASSETS_DIR / "audio-studio"
PROFILES_DIR = STUDIO_DIR / "profiles"
CUSTOM_MODELS_DIR = STUDIO_DIR / "models"
WORKSHOP_DIR = DATA_DIR / "workshop"
JOBS_DIR = DATA_DIR / "jobs"
LOGS_DIR = ROOT / "logs"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("ARKUS_AUDIO_PORT", "8770"))
SERVER_STATE_FILE = DATA_DIR / "server.json"

def _venv_python(venv_dir: Path) -> Path:
    return venv_dir / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


# Existing local runtimes discovered in .runtime/
TUTUR_PYTHON = _venv_python(RUNTIME_DIR / "tutur-venv")
TUTUR_MODEL = RUNTIME_DIR / "tutur-v1" / "tutur.onnx"
TUTUR_CONFIG = RUNTIME_DIR / "tutur-v1" / "tutur.onnx.json"

AUDIO8_PYTHON = _venv_python(RUNTIME_DIR / "audio8-venv")
AUDIO8_MODEL_DIR = RUNTIME_DIR / "audio8-realistic-air" / "ready"
ARSET_PROFILE_DIR = RUNTIME_DIR / "voice-clone"

SUPERTONIC_PYTHON = _venv_python(RUNTIME_DIR / "vo-venv")
SUPERTONIC_MODEL_DIR = RUNTIME_DIR / "vo-model"

ESPEAK_EXE = shutil.which("espeak-ng") or str(RUNTIME_DIR / "espeak" / "eSpeak NG" / "espeak-ng.exe")
ESPEAK_DATA = RUNTIME_DIR / "espeak" / "eSpeak NG" / "espeak-ng-data"


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    suffix = ".exe" if os.name == "nt" else ""
    candidate = RUNTIME_DIR / "ffmpeg" / f"{name}{suffix}"
    return str(candidate) if candidate.is_file() else None


FFMPEG = find_binary("ffmpeg")
FFPROBE = find_binary("ffprobe")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

MAX_TEXT_CHARS = 12000
MAX_BATCH_CUES = 80
MAX_UPLOAD_BYTES = 64 * 1024 * 1024  # 64 MiB for reference audio / custom ONNX
AUDIO8_IDLE_UNLOAD_SECONDS = 300

TUTUR_BUILTINS = {
    "tutur-f1": {"speaker_id": 0, "speaker_key": "lv_3205", "label": "Tutur Perempuan 1 (lv_3205)", "gender": "female"},
    "tutur-f2": {"speaker_id": 1, "speaker_key": "lv_2814", "label": "Tutur Perempuan 2 (lv_2814)", "gender": "female"},
    "tutur-f3": {"speaker_id": 2, "speaker_key": "1271_1831", "label": "Tutur Perempuan 3 (1271_1831)", "gender": "female"},
    "tutur-m1": {"speaker_id": 3, "speaker_key": "1467_2394", "label": "Tutur Laki-laki (1467_2394)", "gender": "male"},
}

SUPERTONIC_BUILTINS = {
    "supertonic-f1": {"style": "F1", "label": "Supertonic F1 (Perempuan)", "gender": "female"},
    "supertonic-m1": {"style": "M1", "label": "Supertonic M1 (Laki-laki)", "gender": "male"},
}


def ensure_dirs() -> None:
    for folder in (DATA_DIR, GENERATED_DIR, PROFILES_DIR, CUSTOM_MODELS_DIR, WORKSHOP_DIR, JOBS_DIR, LOGS_DIR):
        folder.mkdir(parents=True, exist_ok=True)
