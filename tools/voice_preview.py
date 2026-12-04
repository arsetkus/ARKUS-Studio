"""Produce a level-matched offline VO comparison from the first Topikini scene."""
import argparse
import json
import shutil
import subprocess
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output" / "speech"
ASSETS = ROOT / "assets" / "audio" / "voice-preview"
MODEL = ROOT / ".runtime" / "vo-model"
RATE = 24000
PAUSE_SECONDS = .32


def normalize(source, target):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
                    "-af", "loudnorm=I=-18:TP=-2:LRA=7", "-ar", str(RATE), "-ac", "1",
                    "-c:a", "pcm_s16le", str(target)], check=True)


def duration(path):
    with wave.open(str(path), "rb") as audio:
        return audio.getnframes() / audio.getframerate()


def assemble(paths, target):
    with wave.open(str(target), "wb") as audio:
        audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        for index, path in enumerate(paths):
            if index:
                audio.writeframes(b"\0\0" * round(PAUSE_SECONDS * RATE))
            with wave.open(str(path), "rb") as segment:
                audio.writeframes(segment.readframes(segment.getnframes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=MODEL)
    args = parser.parse_args()
    from supertonic import TTS

    project = json.loads((ROOT / "demos" / "02-topikini.json").read_text(encoding="utf-8"))
    opening = project["scenes"][0]
    captions = [layer for layer in opening["layers"] if layer["type"] == "subtitle"]
    references = [ROOT / "assets" / layer["src"] for layer in opening["layers"]
                  if layer["type"] == "audio" and layer["src"].startswith("audio/news-")]
    if len(captions) != len(references) or not captions:
        raise ValueError("The source scene must contain matched eSpeak cues and captions.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    ASSETS.mkdir(parents=True, exist_ok=True)
    model_dir = args.model_dir.resolve()
    started = time.perf_counter()
    engine = TTS(model="supertonic-3", model_dir=model_dir, auto_download=False,
                 intra_op_num_threads=4, inter_op_num_threads=1)
    initialization = time.perf_counter() - started
    rows = {}
    try:
        model_revision = json.loads((model_dir / "revision.json").read_text(encoding="utf-8-sig"))["sha"]
    except (OSError, ValueError, KeyError):
        model_revision = None
    preview = {**project, "project": "Topikini · Uji Voice-Over Indonesia", "duration": opening["duration"],
               "scenes": [{**opening, "layers": [layer for layer in opening["layers"]
                           if layer["type"] != "subtitle" and not (layer["type"] == "audio"
                           and layer["src"].startswith("audio/news-"))]}]}
    scene = preview["scenes"][0]
    scene["layers"].append({"type": "text", "content": "NARASI AI", "x": .90, "y": .133, "size": .018,
                            "align": "right", "font": "mono", "color": "#FFF5F2"})
    with tempfile.TemporaryDirectory(prefix="voice-preview-", dir=ROOT / ".runtime") as folder:
        temp = Path(folder)
        for voice in ("espeak", "F1", "M1"):
            paths = []
            syllable_time = 0
            style = None if voice == "espeak" else engine.get_voice_style(voice)
            cursor = .75
            for index, caption in enumerate(captions):
                source = references[index]
                if style is not None:
                    source = temp / f"raw-{voice}-{index}.wav"
                    start = time.perf_counter()
                    audio, _ = engine.synthesize(caption["content"], voice_style=style,
                                                 lang="id", speed=1.0, total_steps=12)
                    syllable_time += time.perf_counter() - start
                    engine.save_audio(audio, source)
                target = temp / f"{voice}-{index}.wav"
                normalize(source, target)
                paths.append(target)
                if voice == "F1":
                    name = f"topikini-f1-{index+1}.wav"
                    shutil.copyfile(target, ASSETS / name)
                    end = round(cursor + duration(target) + .08, 3)
                    if end >= scene["duration"]:
                        raise ValueError("Generated cue extends beyond the opening scene.")
                    scene["layers"].extend([
                        {**caption, "start": round(cursor, 3), "end": end},
                        {"type": "audio", "src": f"audio/voice-preview/{name}", "start": round(cursor, 3),
                         "end": end, "volume": 1},
                    ])
                    cursor = end + PAUSE_SECONDS
            combined = OUTPUT / f"topikini-{voice.lower()}.wav"
            assemble(paths, combined)
            rows[voice] = {"duration_seconds": round(duration(combined), 3),
                           "inference_seconds": round(syllable_time, 3) if style is not None else None,
                           "file": combined.name}
    (OUTPUT / "topikini-preview.json").write_text(json.dumps(preview, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    result = {"language": "id", "model": "Supertone/supertonic-3", "revision": model_revision,
              "initialization_seconds": round(initialization, 3), "text": [c["content"] for c in captions],
              "comparison": rows}
    (OUTPUT / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
