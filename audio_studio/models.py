"""Tutur / Piper ONNX model dissection, inspection, and custom model registry."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import (
    CUSTOM_MODELS_DIR,
    MAX_UPLOAD_BYTES,
    NO_WINDOW,
    TUTUR_BUILTINS,
    TUTUR_CONFIG,
    TUTUR_MODEL,
    TUTUR_PYTHON,
)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")


def inspect_piper_model(model_path: Path, config_path: Path | None = None) -> dict[str, Any]:
    """Dissect a Piper/Tutur .onnx + .onnx.json model without loading heavy weights into GPU/CPU."""
    cfg_path = config_path or Path(f"{model_path}.json")
    if not model_path.is_file():
        raise FileNotFoundError(f"Model file not found: {model_path}")
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    phoneme_map = cfg.get("phoneme_id_map", {})
    speaker_map = cfg.get("speaker_id_map", {})
    inference = cfg.get("inference", {})

    # Check key IPA symbols needed for Indonesian & Minangkabau phonetics
    minang_ipa_probe = {
        "glottal_stop_ʔ": "ʔ" in phoneme_map,
        "open_mid_ɛ": "ɛ" in phoneme_map,
        "schwa_ə": "ə" in phoneme_map,
        "open_mid_ɔ": "ɔ" in phoneme_map,
        "velar_nasal_ŋ": "ŋ" in phoneme_map,
        "palatal_nasal_ɲ": "ɲ" in phoneme_map,
        "voiced_velar_ɡ": "ɡ" in phoneme_map,
        "postalveolar_ʃ": "ʃ" in phoneme_map,
        "primary_stress_ˈ": "ˈ" in phoneme_map,
        "length_ː": "ː" in phoneme_map,
    }

    onnx_meta: dict[str, Any] = {}
    if TUTUR_PYTHON.is_file():
        probe_code = (
            "import json, sys, onnxruntime as ort; "
            "s = ort.InferenceSession(sys.argv[1], providers=['CPUExecutionProvider']); "
            "m = s.get_modelmeta(); "
            "print(json.dumps({"
            "'inputs': [{'name': i.name, 'shape': [str(d) for d in i.shape], 'type': i.type} for i in s.get_inputs()], "
            "'outputs': [{'name': o.name, 'shape': [str(d) for d in o.shape], 'type': o.type} for o in s.get_outputs()], "
            "'producer': m.producer_name, 'graph': m.graph_name, 'custom_metadata': dict(m.custom_metadata_map)"
            "}))"
        )
        res = subprocess.run(
            [str(TUTUR_PYTHON), "-c", probe_code, str(model_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=NO_WINDOW,
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                onnx_meta = json.loads(res.stdout.strip())
            except json.JSONDecodeError:
                onnx_meta = {}

    return {
        "model_path": str(model_path),
        "config_path": str(cfg_path),
        "file_size_bytes": model_path.stat().st_size,
        "file_size_mb": round(model_path.stat().st_size / (1024 * 1024), 2),
        "architecture": "Piper VITS (int8 ONNX)" if model_path.stat().st_size < 35 * 1024 * 1024 else "Piper VITS (ONNX)",
        "piper_version": cfg.get("piper_version", "unknown"),
        "sample_rate": cfg.get("audio", {}).get("sample_rate", 22050),
        "espeak_voice": cfg.get("espeak", {}).get("voice", "id"),
        "phoneme_type": cfg.get("phoneme_type", "espeak"),
        "num_symbols": cfg.get("num_symbols", len(phoneme_map)),
        "phoneme_count": len(phoneme_map),
        "num_speakers": cfg.get("num_speakers", max(1, len(speaker_map))),
        "default_speaker_id": cfg.get("default_speaker_id", 0),
        "speakers": [{"name": k, "speaker_id": v} for k, v in sorted(speaker_map.items(), key=lambda x: x[1])],
        "inference_defaults": {
            "noise_scale": inference.get("noise_scale", 0.667),
            "length_scale": inference.get("length_scale", 1.0),
            "noise_w": inference.get("noise_w", 0.8),
        },
        "minang_ipa_support": minang_ipa_probe,
        "onnx_graph": onnx_meta,
    }


def dissect_tutur_v1() -> dict[str, Any]:
    """Return full architectural breakdown of the Tutur v1 repository & local model."""
    report: dict[str, Any] = {
        "repository": "https://github.com/faisalburhanudin/tutur",
        "license": "CC BY 4.0",
        "pipeline_stages": [
            {
                "stage": "1. Text Corpus",
                "detail": "Sahabat-AI generates Indonesian sentences (everyday, formal, slang, English mix, numbers, ID-vs-MY lexicons) filtered into text/sentences.jsonl.",
            },
            {
                "stage": "2. Teacher Voice Cloning",
                "detail": "VoxCPM2 clones 42 native Indonesian reference clips (FLEURS, Common Voice 19, LibriVox Indonesia), filtered by Whisper id_share >= 0.9, CER <= 0.1, pitch 0.8-1.25x.",
            },
            {
                "stage": "3. VITS Fine-Tuning",
                "detail": "Piper medium (VITS) warm-started from rhasspy/piper-checkpoints LibriTTS-R medium on 4 speakers (lv_3205, lv_2814, 1271_1831, 1467_2394) at 22050 Hz.",
            },
            {
                "stage": "4. Int8 ONNX Export",
                "detail": "Weights >= 4096 elements quantized to int8 with DequantizeLinear nodes, shrinking model to ~20.35 MB for fast CPU & browser WASM inference.",
            },
        ],
        "why_cannot_swap_wav_directly": (
            "Model tutur.onnx menyimpan 4 identitas suara di tabel embedding speaker (sid 0..3). "
            "Untuk mengganti suara dengan suara Anda tanpa melatih ulang, Audio Studio menyediakan Audio8 Zero-Shot Voice Cloning + Voice Profile. "
            "Untuk mengganti model .onnx permanen berkecepatan <1 detik, Audio Studio menyediakan Tutur Custom Model Loader & Training Workshop."
        ),
        "builtin_speakers": TUTUR_BUILTINS,
        "available": TUTUR_MODEL.is_file() and TUTUR_CONFIG.is_file(),
    }
    if report["available"]:
        report["model"] = inspect_piper_model(TUTUR_MODEL, TUTUR_CONFIG)
    return report


def list_custom_models() -> list[dict[str, Any]]:
    """List custom Piper/Tutur .onnx models stored in audio_studio/models/."""
    CUSTOM_MODELS_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for folder in sorted(CUSTOM_MODELS_DIR.iterdir()):
        if not folder.is_dir():
            continue
        meta_path = folder / "meta.json"
        onnx_files = list(folder.glob("*.onnx"))
        if not onnx_files:
            continue
        onnx_path = onnx_files[0]
        cfg_path = Path(f"{onnx_path}.json")
        if not cfg_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        speakers = cfg.get("speaker_id_map") or {"default": 0}
        items.append({
            "id": folder.name,
            "name": meta.get("name", folder.name),
            "description": meta.get("description", "Model Piper/Tutur kustom"),
            "model_path": str(onnx_path),
            "config_path": str(cfg_path),
            "sample_rate": cfg.get("audio", {}).get("sample_rate", 22050),
            "num_speakers": cfg.get("num_speakers", len(speakers)),
            "speakers": [{"name": k, "speaker_id": v} for k, v in sorted(speakers.items(), key=lambda x: x[1])],
            "file_size_mb": round(onnx_path.stat().st_size / (1024 * 1024), 2),
        })
    return items


def import_custom_model(
    model_id: str,
    name: str,
    onnx_bytes: bytes,
    config_bytes: bytes,
    description: str = "",
) -> dict[str, Any]:
    """Validate and save a custom Piper/Tutur .onnx + .onnx.json model."""
    slug = model_id.strip().lower().replace(" ", "-")
    if not SLUG_RE.fullmatch(slug):
        raise ValueError("Model ID harus 2-41 karakter huruf kecil, angka, '-', atau '_'.")
    if not onnx_bytes or len(onnx_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("Ukuran file ONNX harus antara 1 byte dan 64 MiB.")
    try:
        cfg = json.loads(config_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("File .onnx.json bukan JSON yang valid.") from exc
    if "phoneme_id_map" not in cfg or "audio" not in cfg:
        raise ValueError("Konfigurasi .onnx.json harus memuat phoneme_id_map dan audio.")

    dest_dir = CUSTOM_MODELS_DIR / slug
    dest_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = dest_dir / f"{slug}.onnx"
    cfg_path = dest_dir / f"{slug}.onnx.json"
    onnx_path.write_bytes(onnx_bytes)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    # Verify ONNX loads cleanly with onnxruntime before accepting
    try:
        info = inspect_piper_model(onnx_path, cfg_path)
        if not info.get("onnx_graph", {}).get("inputs"):
            raise ValueError("File ONNX gagal dimuat oleh onnxruntime.")
    except Exception:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise

    meta = {"id": slug, "name": name.strip() or slug, "description": description.strip()}
    (dest_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**meta, "info": info}


def delete_custom_model(model_id: str) -> bool:
    slug = model_id.strip().lower()
    if not SLUG_RE.fullmatch(slug):
        return False
    target = CUSTOM_MODELS_DIR / slug
    if target.is_dir():
        shutil.rmtree(target)
        return True
    return False
