"""Offline Supertonic worker for script import, run in the dedicated voice environment."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
from pathlib import Path

from .render import FFMPEG, NO_WINDOW
from .script_import import VOICE_MODEL


def normalize_audio(source, destination):
    ffmpeg = FFMPEG or "ffmpeg"
    subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(source),
                    "-af", "loudnorm=I=-18:TP=-2:LRA=7", "-ar", "24000", "-ac", "1",
                    "-c:a", "pcm_s16le", str(destination)],
                   check=True, creationflags=NO_WINDOW)


def main():
    from supertonic import TTS

    destination = Path(sys.argv[1])
    request = json.load(sys.stdin)
    model = TTS(model="supertonic-3", model_dir=VOICE_MODEL, auto_download=False,
                intra_op_num_threads=4, inter_op_num_threads=1)
    style = model.get_voice_style(request["voice"])
    raw_files = []
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = []
            for index, line in enumerate(request["lines"]):
                raw = destination.parent / f"raw-{index:03}.wav"
                raw_files.append(raw)
                samples, _ = model.synthesize(line, voice_style=style, lang="id", speed=1, total_steps=10)
                model.save_audio(samples, raw)
                futures.append(pool.submit(normalize_audio, raw, destination / f"cue-{index:03}.wav"))
            for fut in futures:
                fut.result()
    finally:
        for raw in raw_files:
            try:
                if raw.is_file():
                    raw.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    main()
