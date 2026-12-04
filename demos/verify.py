"""Decode each output, sample frames, and compare narration timing with storyboard cues."""
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.project import FONTS, ROOT, load
from engine.render import FFMPEG, describe_file

FRAMES = ROOT / "screenshots" / "frames"
RATE = 12000


def ffmpeg(*args):
    return subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror", "-y", *map(str, args)],
                          check=True, capture_output=True, timeout=200).stdout


def pcm(path):
    return np.frombuffer(ffmpeg("-i", path, "-vn", "-ac", 1, "-ar", RATE,
                                "-f", "s16le", "pipe:1"), dtype="<i2").astype(np.float64)


def cue_delay(track, source, expected):
    length = min(len(source), RATE)
    reference = source[:length]
    offset = round(expected * RATE)
    left = max(0, offset - RATE // 5)
    right = min(len(track), offset + RATE // 5 + length)
    signal = track[left:right]
    fft_size = 1 << (len(signal) + length - 1).bit_length()
    correlation = np.fft.irfft(np.fft.rfft(signal, fft_size) *
                               np.conj(np.fft.rfft(reference, fft_size)), fft_size)
    window = correlation[:len(signal)-length+1]
    best = int(np.argmax(window))
    sample = signal[best:best+length]
    score = window[best] / max(1, np.linalg.norm(sample) * np.linalg.norm(reference))
    return round((left+best-offset)*1000/RATE, 1), round(float(score), 3)


def layout_issues(project, scene):
    w, h = [project["resolution"][key] for key in ("width","height")]
    home = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    issues = []
    for layer in scene["layers"]:
        kind = layer["type"]
        if kind not in {"text","subtitle","counter"}:
            continue
        subtitle = kind == "subtitle"
        sample = layer.get("content") or str(layer.get("from", ""))
        size = max(10, round(min(w,h)*layer.get("size", .045 if subtitle else .07)))
        font = ImageFont.truetype(str(home / FONTS[layer.get("font", "bold" if subtitle else "regular")]), size)
        widths = [font.getlength(line) for line in sample.splitlines()]
        count = len(widths)
        box_w = max(widths)
        box_h = (size + size//7) * count
        alignment = layer.get("align", "center" if subtitle else "left")
        for key in [{}, *layer.get("keyframes", [])]:
            x = w*key.get("x", layer.get("x", .5 if subtitle else 0.0))
            y = h*key.get("y", layer.get("y", .875 if subtitle else 0.0))
            x -= box_w*{"left":0,"center":.5,"right":1}[alignment]
            if x < 0 or x+box_w > w or y < 0 or y+box_h > h:
                issues.append(sample)
                break
    return issues


def decode_project(source):
    project = load(source)
    path = ROOT / "output" / "demos" / f"{source.stem}.mp4"
    probe = describe_file(path, count=True)
    tracks = probe["streams"]
    video, audio = tracks
    pix = project["resolution"]
    assert (video["width"], video["height"]) == (pix["width"], pix["height"])
    assert int(video["nb_read_frames"]) == project["duration"]*project["fps"]
    assert video["codec_name"] == "h264" and audio["codec_name"] == "aac"
    assert abs(float(video["duration"])-float(audio["duration"])) <= .06
    ffmpeg("-i", path, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", os.devnull)
    signal = pcm(path)
    offset = 0
    cues = []
    frames = []
    issues = []
    for i, scene in enumerate(project["scenes"], 1):
        cue_at = min(3.2, scene["duration"]*.48)
        frame = FRAMES / f"{source.stem}-{i:02}.png"
        ffmpeg("-ss", offset+cue_at, "-i", path, "-frames:v", 1,
               "-vf", "scale=960:960:force_original_aspect_ratio=decrease", frame)
        frames.append(frame.name)
        issues.extend(layout_issues(project, scene))
        for layer in scene["layers"]:
            src = layer.get("src")
            if layer["type"] == "audio" and src and src.startswith(("audio/news-","audio/edu-")):
                at = offset + layer["start"]
                delay, score = cue_delay(signal, pcm(ROOT/"assets"/src), at)
                cues.append({"asset": src, "scheduled_start": at, "measured_delta_ms": delay,
                             "correlation": score, "verified": abs(delay) <= 67 and score >= .6})
        offset += scene["duration"]
    cover = Image.open(FRAMES / frames[0])
    cover.save(FRAMES / f"{source.stem}.png")
    return {"id": source.stem, "path": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size,
            "frames": int(video["nb_read_frames"]), "fps": video["avg_frame_rate"],
            "width": video["width"], "height": video["height"], "duration": float(video["duration"]),
            "audio_duration": float(audio["duration"]), "audio_rate": int(audio["sample_rate"]),
            "audio_peak_dbfs": round(20*np.log10(max(1,float(np.max(np.abs(signal))))/32768), 2),
            "decode": "PASS", "sampled_frames": frames, "estimated_layout_issues": issues, "speech_cues": cues}


def contact_sheet(rows):
    width, tile_height = 1410, 260
    font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 17)
    sheet = Image.new("RGB", (width, tile_height*len(rows)), "#14141B")
    draw = ImageDraw.Draw(sheet)
    for i, row in enumerate(rows):
        y = i*tile_height
        draw.text((16,y+11), row["id"], font=font, fill="#F5C86A")
        chosen = row["sampled_frames"]
        if len(chosen) > 4:
            chosen = [chosen[index] for index in (0,1,3,len(chosen)-1)]
        for j, name in enumerate(chosen):
            with Image.open(FRAMES/name) as frame:
                frame.thumbnail((338,216))
                sheet.paste(frame, (16+350*j, y+37))
    sheet.save(ROOT/"screenshots"/"demo-contact-sheet.jpg",quality=92)


if __name__ == "__main__":
    FRAMES.mkdir(parents=True, exist_ok=True)
    rows = [decode_project(path) for path in sorted((ROOT/"demos").glob("*.json"))]
    contact_sheet(rows)
    (ROOT/"screenshots"/"demo-qa.json").write_text(json.dumps(rows,indent=2)+"\n",encoding="utf-8")
    for row in rows:
        print(row["id"], "frames", row["frames"], "layout", row["estimated_layout_issues"],
              "cues", sum(item["verified"] for item in row["speech_cues"]), "/", len(row["speech_cues"]), flush=True)
