import json
import os
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

from .project import ProjectError, asset, frame_count, resolve_font
from .render import NO_WINDOW, RUNTIME, describe_file, process_usage, wrap_text

NATIVE_RELEASE = RUNTIME / "fframes-cold" / "release" / "arkus-native-renderer.exe"
NATIVE = RUNTIME / "fframes-cold" / "debug" / "arkus-native-renderer.exe"
DLLS = RUNTIME / "sdk" / "ffmpeg" / "ffmpeg-9.0-full_build-shared" / "bin"
FAMILIES = {"regular": ("Segoe UI", 400), "bold": ("Segoe UI", 700),
            "light": ("Segoe UI Light", 300), "mono": ("Consolas", 400)}
ANCHOR = {"left": "start", "center": "middle", "right": "end"}


def resolve_native_binary():
    override = os.environ.get("ARKUS_NATIVE_RENDERER")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    for candidate in (NATIVE_RELEASE, NATIVE):
        if candidate.is_file():
            return candidate
    return None


def _positions(layer, default_x=0.0, default_y=0.0):
    position = {
        "time": 0,
        "x": layer.get("x", default_x),
        "y": layer.get("y", default_y),
        "opacity": layer.get("opacity", 1),
        "scale": 1,
    }
    positions = [position]
    for keyframe in layer.get("keyframes", []):
        position = {**position, **keyframe}
        if position["time"] == positions[-1]["time"]:
            positions[-1] = position
        else:
            positions.append(position)
    return positions


def _font_info(font_spec):
    if font_spec in FAMILIES:
        return FAMILIES[font_spec], None
    path = resolve_font(font_spec)
    return (path.stem, 400), {"name": path.stem, "path": str(path)}


def to_native(project):
    fps = project["fps"]
    width, height = project["resolution"]["width"], project["resolution"]["height"]
    scenes = []
    first = 0
    images = {}
    videos = {}
    audio_files = {}
    fonts = {}
    audio_cues = []

    total_frames = sum(frame_count(s["duration"], fps) for s in project["scenes"])
    total_dur = total_frames / fps

    for track in project.get("audio", []):
        src = track["src"]
        audio_files[src] = str(asset(src, "audio"))
        start = track.get("start", 0)
        end = min(track.get("end", total_dur), total_dur)
        if end > start:
            audio_cues.append({
                "src": src,
                "start": start,
                "end": end,
                "offset": track.get("offset", 0),
                "volume": track.get("volume", 1),
                "fade_in": track.get("fadeIn", 0),
                "fade_out": track.get("fadeOut", 0),
                "role": track.get("role", "music"),
            })

    for scene in project["scenes"]:
        count = frame_count(scene["duration"], fps)
        s_dur = count / fps
        scene_start_sec = first / fps
        layers = []
        for layer in scene["layers"]:
            kind = layer["type"]
            start = layer.get("start", 0)
            end = min(layer.get("end", s_dur), s_dur)
            if kind == "audio":
                src = layer["src"]
                audio_files[src] = str(asset(src, "audio"))
                default_role = "voice" if src.startswith(("generated-voice/", "audio/news-", "audio/edu-")) else "music"
                audio_cues.append({
                    "src": src,
                    "start": scene_start_sec + start,
                    "end": scene_start_sec + end,
                    "offset": layer.get("offset", 0),
                    "volume": layer.get("volume", 1),
                    "fade_in": layer.get("fadeIn", 0),
                    "fade_out": layer.get("fadeOut", 0),
                    "role": layer.get("role", default_role),
                })
                continue
            if kind == "shape":
                layers.append({
                    "type": "shape",
                    "start": start,
                    "end": end,
                    "kind": layer.get("kind", "rect"),
                    "positions": _positions(layer),
                    "width": layer["width"],
                    "height": layer["height"],
                    "color": layer["color"],
                    "stroke": layer.get("style") == "stroke",
                    "stroke_width": layer.get("strokeWidth", max(1, height // 360)),
                    "radius": layer.get("radius", 0),
                    "animation": layer.get("animation", "none"),
                    "easing": layer.get("easing", "linear"),
                })
                continue
            if kind == "image":
                src = layer["src"]
                images[src] = str(asset(src, "image"))
                layers.append({
                    "type": "image",
                    "start": start,
                    "end": end,
                    "src": src,
                    "positions": _positions(layer),
                    "width": layer["width"],
                    "height": layer["height"],
                    "fit": layer.get("fit", "cover"),
                    "zoom": layer.get("zoom", 1),
                    "animation": layer.get("animation", "none"),
                    "easing": layer.get("easing", "linear"),
                })
                continue
            if kind == "video":
                src = layer["src"]
                videos[src] = str(asset(src, "video"))
                if layer.get("volume", 0) > 0:
                    audio_files[src] = str(asset(src, "video"))
                    audio_cues.append({
                        "src": src,
                        "start": scene_start_sec + start,
                        "end": scene_start_sec + end,
                        "offset": layer.get("offset", 0),
                        "volume": layer["volume"],
                        "fade_in": 0,
                        "fade_out": 0,
                        "role": "sfx",
                    })
                layers.append({
                    "type": "video",
                    "start": start,
                    "end": end,
                    "src": src,
                    "positions": _positions(layer),
                    "width": layer["width"],
                    "height": layer["height"],
                    "fit": layer.get("fit", "cover"),
                    "offset": layer.get("offset", 0),
                    "looping": bool(layer.get("loop", False)),
                    "animation": layer.get("animation", "none"),
                    "easing": layer.get("easing", "linear"),
                })
                continue
            if kind == "waveform":
                src = layer["src"]
                audio_files[src] = str(asset(src, "waveform"))
                layers.append({
                    "type": "waveform",
                    "start": start,
                    "end": end,
                    "src": src,
                    "x": layer.get("x", 0),
                    "y": layer.get("y", 0),
                    "width": layer["width"],
                    "height": layer["height"],
                    "color": layer.get("color", "#FFD563"),
                })
                continue

            subtitle = kind == "subtitle"
            default_font = "bold" if subtitle else "regular"
            font_spec = layer.get("font", default_font)
            (family, weight), custom_font = _font_info(font_spec)
            if custom_font:
                fonts[custom_font["name"]] = custom_font
            size_prop = layer.get("size", .045 if subtitle else .07)
            if kind == "counter":
                layers.append({
                    "type": "counter",
                    "start": start,
                    "end": end,
                    "positions": _positions(layer),
                    "from": layer["from"],
                    "to": layer["to"],
                    "decimals": layer.get("decimals", 0),
                    "template": layer.get("content", "{value}"),
                    "easing": layer.get("easing", "linear"),
                    "family": family,
                    "weight": weight,
                    "size": size_prop,
                    "color": layer.get("color", "#FFFFFF"),
                    "anchor": ANCHOR[layer.get("align", "left")],
                    "animation": layer.get("animation", "none"),
                })
                continue

            content = layer["content"]
            if layer.get("maxWidth"):
                px_size = max(10, round(min(width, height) * size_prop))
                content = wrap_text(content, resolve_font(font_spec), px_size, width * layer["maxWidth"])
            layers.append({
                "type": "text",
                "start": start,
                "end": end,
                "positions": _positions(layer, 0.5 if subtitle else 0.0, 0.875 if subtitle else 0.0),
                "content": content,
                "family": family,
                "weight": weight,
                "size": size_prop,
                "color": layer.get("color", "#FFFFFF"),
                "anchor": ANCHOR[layer.get("align", "center" if subtitle else "left")],
                "animation": layer.get("animation", "none"),
                "easing": layer.get("easing", "linear"),
                "box_color": layer.get("boxColor"),
                "box_opacity": layer.get("boxOpacity", 0.72),
                "box_padding": layer.get("boxPadding", 13),
                "is_subtitle": subtitle,
            })

        fade = round(min(.38, s_dur / 3) * fps) if scene.get("transition") in {"fade", "dissolve"} else 0
        scenes.append({"first": first, "end": first + count, "fade_frames": fade, "layers": layers,
                       "background": scene.get("background", project.get("background", "#111111"))})
        first += count

    return {
        "width": width,
        "height": height,
        "fps": fps,
        "frames": first,
        "quality": project["export"].get("quality", 21),
        "encoder": project["export"].get("encoder", "software"),
        "codec": project["export"].get("codec", "h264"),
        "audio_ducking": bool(project.get("audioDucking", False)),
        "media": {
            "images": images,
            "videos": videos,
            "audio": audio_files,
            "fonts": list(fonts.values()),
        },
        "audio": audio_cues,
        "scenes": scenes,
    }


def render_native(project, destination, cancel, progress):
    backend = project["export"]["backend"]
    executable = resolve_native_binary()
    if not executable:
        raise ProjectError("Binary ARKUS native tidak ditemukan. Build engine/native atau gunakan ffmpeg-cpu.",
                           code="missing_tool")
    if cancel.is_set():
        raise ProjectError("Render dibatalkan", code="cancelled")
    data = to_native(project)
    started = time.perf_counter()
    destination.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="native-render-", dir=RUNTIME) as temp:
        directory = Path(temp)
        source = directory / "storyboard.json"
        output = directory / "video.mp4"
        source.write_text(json.dumps(data), encoding="utf-8")
        path = str(DLLS) + os.pathsep + os.environ.get("PATH", "")
        process = subprocess.Popen([str(executable), backend, str(source), str(output)], cwd=directory,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                   errors="replace", env={**os.environ, "PATH": path}, creationflags=NO_WINDOW)
        log = deque(maxlen=12)

        def read():
            done = 0
            with process.stdout:
                for line in process.stdout:
                    log.append(line.strip()[:300])
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict) and event.get("event") == "progress":
                        updated = min(int(event["done"]), data["frames"])
                        if updated > done:
                            done = updated
                            progress(done, data["frames"])

        reader = threading.Thread(target=read)
        reader.start()
        timed_out = False
        try:
            while process.poll() is None:
                if cancel.wait(.1):
                    break
                if time.perf_counter() - started > 360:
                    timed_out = True
                    break
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            reader.join()
        if cancel.is_set():
            raise ProjectError("Render dibatalkan", code="cancelled")
        if timed_out:
            raise ProjectError("Native render melewati 360 detik", code="render_timeout")
        if process.returncode:
            raise ProjectError(f"Native fframes ({process.returncode}): " + " ".join(log), code="render_failed")
        streams = describe_file(output)["streams"]
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        expected_codec = "hevc" if data["codec"] == "h265" else "h264"
        if not video or (video["codec_name"], video["width"], video["height"], int(video["nb_frames"])) != (
                expected_codec, data["width"], data["height"], data["frames"]):
            raise ProjectError("Output native tidak sesuai storyboard", code="probe_mismatch")
        os.replace(output, destination)
    elapsed = time.perf_counter() - started
    progress(data["frames"], data["frames"])
    return {"output": str(destination), "backend": backend, "encoder": data["encoder"],
            "width": data["width"], "height": data["height"], "frames": data["frames"],
            "seconds": elapsed, "realtime_factor": data["frames"] / data["fps"] / elapsed,
            "render_fps": data["frames"] / elapsed, "bytes": destination.stat().st_size,
            **process_usage(process)}
