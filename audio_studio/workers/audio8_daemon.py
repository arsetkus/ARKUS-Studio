"""Persistent Audio8 zero-shot voice cloning worker reading JSON lines from stdin."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from transformers import AutoModel, AutoProcessor

_STATE: dict[str, object] = {}
_REF_CACHE: dict[str, tuple[float, object, str]] = {}

SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")


def _load_model(model_dir: str):
    if "model" in _STATE:
        return _STATE["processor"], _STATE["model"]
    torch.set_num_threads(int(os.environ.get("ARKUS_AUDIO8_THREADS", "4")))
    torch.set_num_interop_threads(1)
    processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True, trust_remote_code=True)
    model = AutoModel.from_pretrained(
        model_dir,
        local_files_only=True,
        trust_remote_code=True,
        dtype=torch.bfloat16,
    ).eval()
    _STATE["processor"] = processor
    _STATE["model"] = model
    return processor, model


def _get_ref_codes(processor, model, ref_wav: Path, ref_text: str):
    mtime = ref_wav.stat().st_mtime
    key = str(ref_wav)
    cached = _REF_CACHE.get(key)
    if cached and cached[0] == mtime and cached[2] == ref_text:
        return cached[1]
    with torch.inference_mode():
        # Codec may have been cleared after prior generation; reload if needed
        if getattr(model, "_arktts_codec", None) is None and hasattr(model, "load_codec"):
            model.load_codec()
        ref = processor(
            text="Halo.",
            reference_text=ref_text,
            reference_audio=str(ref_wav),
            return_tensors="pt",
        )
        codes, lengths = model.encode_audio(ref["reference_audio_values"], ref["reference_audio_lengths"])
        ref_codes = codes[0, :, : int(lengths[0])]
    _REF_CACHE[key] = (mtime, ref_codes, ref_text)
    return ref_codes


def _split_chunks(text: str, max_words: int = 24) -> list[str]:
    chunks: list[str] = []
    for sent in SENTENCE_SPLIT.split(text.strip()):
        words = sent.split()
        if not words:
            continue
        for i in range(0, len(words), max_words):
            chunks.append(" ".join(words[i : i + max_words]))
    return chunks or [text.strip()]


@torch.inference_mode()
def _synthesize(req: dict) -> dict:
    model_dir = req["model_dir"]
    ref_wav = Path(req["reference_wav"])
    ref_text = req["reference_text"]
    text = req["text"]
    out_wav = Path(req["output_wav"])
    seed = int(req.get("seed", 42))
    temperature = float(req.get("temperature", 0.8))

    processor, model = _load_model(model_dir)
    ref_codes = _get_ref_codes(processor, model, ref_wav, ref_text)
    torch.manual_seed(seed)

    segments: list[np.ndarray] = []
    gap = np.zeros(int(0.18 * model.config.codec_sample_rate), dtype=np.float32)

    for chunk in _split_chunks(text):
        inputs = processor(
            text=chunk,
            reference_text=ref_text,
            reference_codes=[ref_codes],
            return_tensors="pt",
        )
        result = model.generate(
            **inputs,
            max_new_tokens=1024,
            temperature=temperature,
            top_p=0.95,
            top_k=50,
            do_sample=True,
            return_dict_in_generate=True,
        )
        if not bool(result.finished[0]) or int(result.code_lengths[0]) == 0:
            raise RuntimeError(f"Audio8 tidak menyelesaikan sintesis untuk: {chunk[:40]}")
        waveforms, lengths = model.decode_audio(result.codes)
        audio = waveforms[0, : int(lengths[0])].cpu().numpy()
        if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 0.01:
            raise RuntimeError("Audio8 menghasilkan sinyal audio tidak valid.")
        segments.append(audio)
        segments.append(gap)

    merged = np.concatenate(segments[:-1]) if len(segments) > 1 else segments[0]
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(out_wav, merged, model.config.codec_sample_rate, subtype="PCM_16")
    return {"ok": True, "sample_rate": int(model.config.codec_sample_rate)}


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if req.get("cmd") == "ping":
                print(json.dumps({"ok": True, "pong": True}), flush=True)
                continue
            print(json.dumps(_synthesize(req), ensure_ascii=False), flush=True)
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
