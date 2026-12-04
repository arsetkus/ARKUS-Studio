"""Persistent warm Piper/Tutur ONNX worker reading JSON lines from stdin."""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

from piper import PiperVoice, SynthesisConfig

_CACHE: dict[str, PiperVoice] = {}


def get_voice(model_path: str) -> PiperVoice:
    voice = _CACHE.get(model_path)
    if voice is None:
        if len(_CACHE) >= 4:
            _CACHE.clear()
        voice = PiperVoice.load(model_path)
        _CACHE[model_path] = voice
    return voice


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
            model_path = str(Path(req["model_path"]))
            text = req["text"]
            out_wav = Path(req["output_wav"])
            out_wav.parent.mkdir(parents=True, exist_ok=True)
            voice = get_voice(model_path)
            cfg = SynthesisConfig(
                speaker_id=int(req.get("speaker_id", 0)),
                noise_scale=float(req.get("noise_scale", 0.667)),
                length_scale=float(req.get("length_scale", 1.0)),
                noise_w_scale=float(req.get("noise_w", 0.8)),
            )
            phonemes_out: list[str] = []
            with wave.open(str(out_wav), "wb") as writer:
                first = True
                for chunk in voice.synthesize(text, syn_config=cfg):
                    if first:
                        writer.setframerate(chunk.sample_rate)
                        writer.setsampwidth(chunk.sample_width)
                        writer.setnchannels(chunk.sample_channels)
                        first = False
                    writer.writeframes(chunk.audio_int16_bytes)
                    phonemes_out.extend(chunk.phonemes)
            print(
                json.dumps(
                    {
                        "ok": True,
                        "sample_rate": voice.config.sample_rate,
                        "phonemes": "".join(phonemes_out),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
