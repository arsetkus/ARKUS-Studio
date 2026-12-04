"""Offline Tutur v1 worker for script import."""
import json
import sys
import wave
from pathlib import Path

from piper import PiperVoice, SynthesisConfig

from .script_import import TUTUR_MODEL, TUTUR_SPEAKERS
from .script_voice import normalize_audio


def main():
    destination = Path(sys.argv[1])
    request = json.load(sys.stdin)
    voice = PiperVoice.load(TUTUR_MODEL)
    config = SynthesisConfig(speaker_id=TUTUR_SPEAKERS[request["voice"]])
    raw = destination.parent / "raw.wav"
    for index, line in enumerate(request["lines"]):
        with wave.open(str(raw), "wb") as writer:
            voice.synthesize_wav(line, writer, config)
        normalize_audio(raw, destination / f"cue-{index:03}.wav")


if __name__ == "__main__":
    main()
