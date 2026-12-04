"""CLI entry point for ARKUS Audio Studio."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from audio_studio.config import DEFAULT_PORT
from audio_studio.engines import AudioEngine
from audio_studio.minang import analyze_minang
from audio_studio.models import dissect_tutur_v1
from audio_studio.server import serve_local, stop_local


def emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(prog="audio_studio", description="ARKUS Audio Studio CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Jalankan server Web UI & REST API Audio Studio")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)

    sub.add_parser("stop", help="Hentikan server Audio Studio lokal")
    sub.add_parser("voices", help="Tampilkan semua suara (Tutur, Kustom ONNX, Voice Clone, Supertonic)")
    sub.add_parser("dissect-tutur", help="Bongkar arsitektur & metrik model Tutur v1 lokal")

    minang_cmd = sub.add_parser("minang", help="Uji adaptasi dialek & fonetik IPA Bahasa Minang")
    minang_cmd.add_argument("text")
    minang_cmd.add_argument("--dialect", default="padang", choices=("padang", "agam", "pariaman", "payakumbuh"))
    minang_cmd.add_argument("--mode", default="auto", choices=("auto", "translate", "phonetic", "id"))

    speak_cmd = sub.add_parser("speak", help="Generate satu file audio dari teks")
    speak_cmd.add_argument("text")
    speak_cmd.add_argument("-v", "--voice", default="tutur-f1")
    speak_cmd.add_argument("-d", "--dialect", default="id", choices=("id", "padang", "agam", "pariaman", "payakumbuh"))
    speak_cmd.add_argument("--mode", default="auto", choices=("auto", "translate", "phonetic", "id"))
    speak_cmd.add_argument("--speed", type=float, default=1.0)
    speak_cmd.add_argument("--pitch", type=float, default=0.0)
    speak_cmd.add_argument("--preset", default="natural", choices=("natural", "podcast", "broadcast", "crisp", "deep"))
    speak_cmd.add_argument("-o", "--output", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "serve":
        serve_local(args.port)
        return 0
    if args.command == "stop":
        emit(stop_local())
        return 0
    if args.command == "dissect-tutur":
        emit(dissect_tutur_v1())
        return 0
    if args.command == "minang":
        emit(analyze_minang(args.text, dialect=args.dialect, mode=args.mode).to_dict())
        return 0

    engine = AudioEngine()
    try:
        if args.command == "voices":
            emit({"capabilities": engine.capabilities(), "voices": engine.list_voices()})
            return 0
        if args.command == "speak":
            fmt = args.output.suffix.lstrip(".").lower() or "wav"
            res = engine.synthesize_to_path(
                text=args.text,
                voice_id=args.voice,
                destination=args.output,
                dialect=args.dialect,
                dialect_mode=args.mode,
                speed=args.speed,
                pitch_semitones=args.pitch,
                preset=args.preset,
                output_format=fmt,
            )
            emit(res)
            return 0
    finally:
        engine.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
