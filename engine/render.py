import ctypes
import json
import math
import os
import shutil
import subprocess
import tempfile
import textwrap
import threading
import time
from ctypes import wintypes
from pathlib import Path

from .project import DEMUXERS, FONTS, ProjectError, ROOT, asset, frame_count, resolve_font, summary, validate


def find_tool(name):
    found = shutil.which(name)
    if found:
        return found
    suffix = ".exe" if os.name == "nt" else ""
    for candidate in sorted((ROOT / ".runtime" / "sdk" / "ffmpeg").glob(f"**/bin/{name}{suffix}")):
        if candidate.is_file():
            return str(candidate)
    return None


FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")
RUNTIME = ROOT / ".runtime"
ENCODERS = {("h264", "software"): "libx264", ("h265", "software"): "libx265",
            ("h264", "qsv"): "h264_qsv", ("h265", "qsv"): "hevc_qsv"}
XFADE_MAP = {
    "dissolve": "fade",
    "slideLeft": "slideleft",
    "slideRight": "slideright",
    "wipeLeft": "wipeleft",
    "wipeRight": "wiperight",
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ProcessMemory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "peak_working_set", "working_set", "peak_paged_pool", "paged_pool",
            "peak_nonpaged_pool", "nonpaged_pool", "pagefile", "peak_pagefile")]


def process_usage(process):
    if os.name != "nt":
        return {}
    handle = wintypes.HANDLE(int(process._handle))
    info = ProcessMemory()
    info.cb = ctypes.sizeof(info)
    times = [wintypes.FILETIME() for _ in range(4)]
    result = {}
    if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(info), info.cb):
        result["peak_ram_bytes"] = info.peak_working_set
    if ctypes.windll.kernel32.GetProcessTimes(handle, *(ctypes.byref(item) for item in times)):
        result["cpu_seconds"] = sum((t.dwHighDateTime << 32) + t.dwLowDateTime for t in times[2:]) / 1e7
    return result


def run_ffmpeg(args, folder, cancel, progress=lambda frame: None, timeout=360, measure_gpu=False):
    if not FFMPEG:
        raise ProjectError("FFmpeg tidak ditemukan", code="missing_tool")
    command = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-filter_threads", "2", "-filter_complex_threads", "3",
               "-progress", "pipe:1", *args]
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen(command, cwd=folder, stdout=subprocess.PIPE, stderr=errors,
                                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        deadline = time.monotonic() + timeout
        timed_out = threading.Event()
        meter = None
        if measure_gpu:
            from .gpu_metrics import GpuMeter
            meter = GpuMeter(proc.pid)

        def watch():
            due = time.monotonic() + .4
            while proc.poll() is None:
                if cancel.wait(0.1) or time.monotonic() >= deadline:
                    if not cancel.is_set():
                        timed_out.set()
                    if proc.poll() is None:
                        proc.kill()
                    return
                if meter and time.monotonic() >= due:
                    meter.tick()
                    due = time.monotonic() + .4

        thread = threading.Thread(target=watch, daemon=True)
        thread.start()
        try:
            with proc.stdout:
                for line in proc.stdout:
                    if line.startswith("frame="):
                        try:
                            progress(int(line.split("=")[1]))
                        except ValueError:
                            pass
            result = proc.wait()
            usage = process_usage(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            thread.join()
            if meter:
                meter.close()
        if meter:
            usage.update(meter.stats())
        if cancel.is_set():
            raise ProjectError("Render dibatalkan", code="cancelled")
        if timed_out.is_set():
            raise ProjectError("Proses FFmpeg melewati batas waktu", code="render_timeout")
        if result:
            errors.seek(0, 2)
            errors.seek(max(0, errors.tell() - 3000))
            raise ProjectError(f"FFmpeg ({result}): {errors.read().decode(errors='replace').strip()}",
                               code="render_failed")
        return usage


def describe_file(path, count=False):
    if not FFPROBE:
        raise ProjectError("FFprobe tidak ditemukan", code="missing_tool")
    proc = subprocess.run([FFPROBE, "-v", "error", *(["-count_frames"] if count else []),
                           "-show_format", "-show_streams", "-of", "json", str(path)],
                          capture_output=True, encoding="utf-8", errors="replace",
                          timeout=180, creationflags=NO_WINDOW)
    if proc.returncode:
        raise ProjectError(proc.stderr.strip(), code="probe_failed")
    return json.loads(proc.stdout)


def number(value):
    return f"{value:.7f}".rstrip("0").rstrip(".") or "0"


def window(layer, duration):
    start = layer.get("start", 0)
    end = min(layer.get("end", duration), duration)
    return start, end, f"enable='gte(t,{number(start)})*lt(t,{number(end)})'"


def ease_expr(p, easing):
    if easing == "easeIn":
        return f"({p})*({p})"
    if easing == "easeOut":
        return f"(1-(1-{p})*(1-{p}))"
    if easing == "easeInOut":
        return f"if(lt({p},0.5),2*({p})*({p}),1-2*(1-{p})*(1-{p}))"
    return p


def interpolate(layer, prop, default, time_var="t"):
    start = layer.get("start", 0)
    default_easing = layer.get("easing", "linear")
    points = [(start, layer.get(prop, default), default_easing)]
    for key in layer.get("keyframes", []):
        if prop in key:
            points.append((start + key["time"], key[prop], key.get("easing", default_easing)))
    expression = number(points[-1][1])
    for (a, value, _), (b, end_value, seg_easing) in reversed(list(zip(points, points[1:]))):
        if b > a:
            raw_p = f"clip(({time_var}-{number(a)})/{number(b - a)},0,1)"
            p = ease_expr(raw_p, seg_easing)
            expression = f"if(lt({time_var},{number(b)}),{number(value)}+({number(end_value - value)})*{p},{expression})"
    return expression


def color(value):
    return "0x" + value[1:]


def wrap_text(content, font_path, size, max_width_px):
    if not max_width_px or max_width_px <= 0:
        return content
    try:
        from PIL import ImageFont
        font = ImageFont.truetype(str(font_path), size)
        measure = lambda s: font.getlength(s)
    except (ImportError, OSError):
        measure = lambda s: len(s) * size * 0.55

    wrapped_lines = []
    for paragraph in content.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            wrapped_lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if measure(candidate) <= max_width_px:
                current = candidate
            else:
                wrapped_lines.append(current)
                current = word
        wrapped_lines.append(current)
    return "\n".join(wrapped_lines)


def render_shape_png(layer, width, height, target):
    """Render an anti-aliased RGBA PNG for rich shapes (rounded rects, circles, translucent fills)."""
    from PIL import Image, ImageDraw
    scale = 2
    img = Image.new("RGBA", (width * scale, height * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    hex_col = layer["color"].lstrip("#")
    rgb = tuple(int(hex_col[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
    is_stroke = layer.get("style") == "stroke"
    stroke_w = layer.get("strokeWidth", max(1, height // 360)) * scale
    box = [0, 0, width * scale - 1, height * scale - 1]
    if is_stroke:
        inset = stroke_w // 2
        box = [inset, inset, width * scale - 1 - inset, height * scale - 1 - inset]
    fill = None if is_stroke else rgb
    outline = rgb if is_stroke else None
    if layer.get("kind") == "circle":
        draw.ellipse(box, fill=fill, outline=outline, width=stroke_w if is_stroke else 0)
    else:
        radius = round(layer.get("radius", 0) * min(width, height) * scale)
        if radius > 0:
            draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=stroke_w if is_stroke else 0)
        else:
            draw.rectangle(box, fill=fill, outline=outline, width=stroke_w if is_stroke else 0)
    img.resize((width, height), Image.Resampling.LANCZOS).save(target, "PNG")


class SceneGraph:
    def __init__(self, scene, project, folder, width, height, font_files, *,
                 include_audio=False, pad_end=0.0):
        self.scene = scene
        self.project = project
        self.folder = folder
        self.width = width
        self.height = height
        self.fps = project["fps"]
        self.frames = frame_count(scene["duration"], self.fps)
        self.duration = self.frames / self.fps
        self.pad_end = pad_end
        self.include_audio = include_audio
        self.font_files = font_files
        backdrop = color(scene.get("background", project.get("background", "#111111")))
        self.inputs = ["-f", "lavfi", "-i",
                       f"color=c={backdrop}:s={width}x{height}:r={self.fps}"]
        self.inputs_count = 1
        self.filters = []
        self.video = "[0:v]"
        self.audio = []

    def media(self, layer, kind):
        path = asset(layer["src"], kind)
        fmt = DEMUXERS[path.suffix.lower()]
        if kind == "video" and layer.get("loop"):
            self.inputs += ["-stream_loop", "-1"]
        self.inputs += ["-protocol_whitelist", "file", "-f", fmt, "-threads", "2"]
        if kind in {"image", "video"}:
            self.inputs += ["-max_pixels", "16777216"]
        if fmt == "image2":
            self.inputs += ["-pattern_type", "none", "-framerate", str(self.fps)]
            if layer.get("zoom", 1) == 1:
                self.inputs += ["-loop", "1"]
        if fmt == "mov":
            self.inputs += ["-enable_drefs", "0"]
        if layer.get("offset"):
            self.inputs += ["-ss", number(layer["offset"])]
        self.inputs += ["-i", str(path)]
        index = self.inputs_count
        self.inputs_count += 1
        return index

    def append(self, text, suffix):
        self.filters.append(f"{self.video}{text}[{suffix}]")
        self.video = f"[{suffix}]"

    def drawing(self, layer, index, start, end, enabled):
        kind = layer["type"]
        width, height = self.width, self.height
        subtitle = kind == "subtitle"
        x = f"{width}*({interpolate(layer, 'x', 0.5 if subtitle else 0)})"
        y = f"{height}*({interpolate(layer, 'y', 0.875 if subtitle else 0)})"
        align = layer.get("align", "center" if subtitle else "left")
        x += {"left": "", "center": "-tw/2", "right": "-tw"}[align]
        phase = f"clip((t-{number(start)})/0.55,0,1)"
        easing = f"(1-{phase})*(1-{phase})"
        alpha = interpolate(layer, "opacity", layer.get("opacity", 1))
        animation = layer.get("animation")
        if animation and animation != "none":
            alpha = f"({alpha})*(1-{easing})"
        if animation == "rise":
            y += f"+{round(height * .045)}*{easing}"
        if animation == "slideLeft":
            x += f"+{round(width * .07)}*{easing}"
        size = max(10, round(min(width, height) * layer.get("size", .045 if subtitle else .07)))
        font_spec = layer.get("font", "bold" if subtitle else "regular")
        font_file, font_source = self.font_files[font_spec]

        if kind == "counter":
            delta = layer["to"] - layer["from"]
            raw_p = f"clip((t-{number(start)})/{number(end - start)},0,1)"
            counter_p = ease_expr(raw_p, layer.get("easing", "linear"))
            expr = f"{number(layer['from'])}+({number(delta)})*{counter_p}"
            decimals = layer.get("decimals", 0)
            template = layer.get("content", "{value}")
            if "{value}" in template:
                prefix, suffix = template.split("{value}", 1)
            else:
                prefix, suffix = "", ""
            esc = lambda s: s.replace("\\", "\\\\").replace("%", "%%")
            p_esc, s_esc = esc(prefix), esc(suffix)
            core = "%{eif:" + expr + ":d}"
            if decimals:
                factor = 10 ** decimals
                integer = f"%{{eif:abs({expr}):d}}"
                fraction = f"%{{eif:mod(trunc(abs({expr})*{factor}),{factor}):d:{decimals}}}"
                sign = "-" if max(layer["from"], layer["to"]) < 0 else ""
                core = f"{sign}{integer}.{fraction}"
            caption = f"{p_esc}{core}{s_esc}"
            name = f"text-{index}.txt"
            (self.folder / name).write_text(caption, encoding="utf-8")
            source = f"textfile={name}"
        else:
            content = layer["content"]
            if layer.get("maxWidth"):
                content = wrap_text(content, font_source, size, width * layer["maxWidth"])
            name = f"text-{index}.txt"
            (self.folder / name).write_text(content, encoding="utf-8", newline="\n")
            source = f"textfile={name}:expansion=none"

        box = ""
        if subtitle or layer.get("boxColor") or layer.get("boxOpacity") is not None:
            box_color = color(layer.get("boxColor", "#000000"))
            box_alpha = number(layer.get("boxOpacity", 0.72))
            box_pad = layer.get("boxPadding", 13)
            box = f":box=1:boxcolor={box_color}@{box_alpha}:boxborderw={box_pad}"
        shadow = ":shadowx=2:shadowy=2:shadowcolor=black@0.65" if layer.get("shadow") else ""
        style = (f":fontfile={font_file}:fontcolor={color(layer.get('color', '#FFFFFF'))}"
                 f":fontsize={size}:x='{x}':y='{y}':alpha='{alpha}':line_spacing={size // 7}{box}{shadow}")
        if kind == "counter" and decimals and min(layer["from"], layer["to"]) < 0 <= max(layer["from"], layer["to"]):
            negative = f"negative-{index}.txt"
            neg_caption = f"{p_esc}-{integer}.{fraction}{s_esc}"
            (self.folder / negative).write_text(neg_caption, encoding="utf-8")
            self.append(f"drawtext=textfile={negative}{style}:{enabled[:-1]}*lt({expr},0)'", f"n{index}")
            enabled = f"{enabled[:-1]}*gte({expr},0)'"
        self.append(f"drawtext={source}{style}:{enabled}", f"v{index}")

    def overlay(self, layer, index, start, end, enabled):
        kind = layer["type"]
        width = max(2, round(self.width * layer["width"] / 2) * 2)
        height = max(2, round(self.height * layer["height"] / 2) * 2)
        length = number(end - start)

        if kind == "shape":
            png_name = f"shape-{index}.png"
            render_shape_png(layer, width, height, self.folder / png_name)
            self.inputs += ["-protocol_whitelist", "file", "-f", "image2", "-pattern_type", "none",
                            "-framerate", str(self.fps), "-loop", "1", "-i", png_name]
            source = self.inputs_count
            self.inputs_count += 1
            fade = ("fade=t=in:d=0.55:alpha=1," if layer.get("animation") not in {None, "none"} else "")
            alpha_chain = self._alpha_chain(layer, start)
            scale_chain = self._scale_chain(layer, start)
            self.filters.append(f"[{source}:v]format=rgba{scale_chain},setsar=1,trim=duration={length},"
                                f"fps={self.fps},format=yuva420p,{fade}"
                                f"setpts=PTS-STARTPTS+{number(start)}/TB{alpha_chain}[media{index}]")
            eof = "eof_action=pass:repeatlast=0"
        elif kind == "waveform":
            source = self.media(layer, kind)
            shade = color(layer.get("color", "#FFD563"))
            self.filters.append(f"[{source}:a]atrim=duration={length},showwaves=s={width}x{height}:"
                                f"mode=cline:r={self.fps}:colors={shade},format=rgba,"
                                f"setpts=PTS-STARTPTS+{number(start)}/TB[media{index}]")
            eof = "eof_action=pass:repeatlast=0"
        else:
            source = self.media(layer, kind)
            fit = layer.get("fit", "cover")
            zoom = layer.get("zoom", 1) if kind == "image" else 1
            if zoom != 1:
                # 2x supersampled canvas before zoompan prevents integer-pixel Ken Burns shimmer.
                sw, sh = width * 2, height * 2
                if fit == "cover":
                    resize = f"scale={sw}:{sh}:force_original_aspect_ratio=increase,crop={sw}:{sh}"
                elif fit == "contain":
                    resize = (f"scale={sw}:{sh}:force_original_aspect_ratio=decrease,"
                              f"pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:color=black@0")
                else:
                    resize = f"scale={sw}:{sh}"
                total_f = max(1, round((end - start) * self.fps))
                denom = max(1, total_f - 1)
                if zoom > 1:
                    z_expr = f"1+{number(zoom - 1)}*min(on/{denom},1)"
                else:
                    start_z = 1.0 / max(0.5, zoom)
                    z_expr = f"{number(start_z)}-{number(start_z - 1.0)}*min(on/{denom},1)"
                zoom_filter = (f",zoompan=z='{z_expr}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':"
                               f"d={total_f}:s={width}x{height}:fps={self.fps}")
            else:
                if fit == "cover":
                    resize = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
                elif fit == "contain":
                    resize = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                              f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black@0")
                else:
                    resize = f"scale={width}:{height}"
                zoom_filter = ""

            speed_filter = ""
            if kind == "video" and layer.get("speed", 1) != 1:
                speed_filter = f"setpts=(PTS-STARTPTS)/{number(layer['speed'])},"
            hold_filter = ""
            if kind == "video" and layer.get("holdLastFrame"):
                hold_filter = f"tpad=stop_mode=clone:stop_duration={length},"
            fade = ("fade=t=in:d=0.55:alpha=1," if layer.get("animation") not in {None, "none"} else "")
            alpha_chain = self._alpha_chain(layer, start)
            scale_chain = self._scale_chain(layer, start)
            self.filters.append(
                f"[{source}:v]{speed_filter}format=rgba,{resize}{zoom_filter}{scale_chain},setsar=1,"
                f"{hold_filter}trim=duration={length},fps={self.fps},format=yuva420p,{fade}"
                f"setpts=PTS-STARTPTS+{number(start)}/TB{alpha_chain}[media{index}]"
            )
            eof = "eof_action=pass:repeatlast=0"

        x = interpolate(layer, "x", 0)
        y = interpolate(layer, "y", 0)
        if layer.get("animation") == "slideLeft":
            x = f"({x})+0.07*(1-clip((t-{number(start)})/0.55,0,1))"
        if layer.get("animation") == "rise":
            y = f"({y})+0.045*(1-clip((t-{number(start)})/0.55,0,1))"
        self.append(f"[media{index}]overlay=x='W*({x})':y='H*({y})':{eof}:{enabled}", f"v{index}")

    def _scale_chain(self, layer, start):
        keyframes = layer.get("keyframes", [])
        if not any("scale" in key for key in keyframes):
            return ""
        scale_expr = interpolate(layer, "scale", 1)
        return f",scale=w='max(2,trunc(iw*({scale_expr})/2)*2)':h='max(2,trunc(ih*({scale_expr})/2)*2)':eval=frame"

    def _alpha_chain(self, layer, start):
        keyframes = layer.get("keyframes", [])
        has_kf = any("opacity" in key for key in keyframes)
        base_opacity = layer.get("opacity", 1)
        if has_kf:
            alpha_expr = interpolate(layer, "opacity", base_opacity, time_var="T")
            return f",geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='alpha(X,Y)*({alpha_expr})'"
        if base_opacity < 1:
            return f",colorchannelmixer=aa={number(base_opacity)}"
        return ""

    def build(self):
        for index, layer in enumerate(self.scene["layers"]):
            kind = layer["type"]
            start, end, enabled = window(layer, self.duration)
            if kind == "audio":
                if self.include_audio:
                    source = self.media(layer, kind)
                    name = f"[a{index}]"
                    self.filters.append(f"[{source}:a]aresample=48000,aformat=channel_layouts=stereo,"
                                        f"atrim=duration={number(end - start)},asetpts=PTS-STARTPTS,"
                                        f"volume={number(layer.get('volume', 1))},adelay={round(start * 48000)}S:all=1{name}")
                    self.audio.append(name)
                continue
            elif kind == "shape":
                is_rich = (
                    layer.get("kind", "rect") != "rect"
                    or layer.get("radius", 0) > 0
                    or layer.get("opacity", 1) < 1
                    or layer.get("animation") not in {None, "none"}
                    or bool(layer.get("keyframes"))
                    or layer.get("strokeWidth") is not None
                )
                if is_rich:
                    self.overlay(layer, index, start, end, enabled)
                else:
                    px = [round(layer[key] * scale) for key, scale in
                          zip(("x", "y", "width", "height"), (self.width, self.height, self.width, self.height))]
                    thickness = "fill" if layer.get("style") != "stroke" else str(max(1, self.height // 360))
                    self.append(f"drawbox=x={px[0]}:y={px[1]}:w={px[2]}:h={px[3]}:"
                                f"color={color(layer['color'])}:t={thickness}:{enabled}", f"v{index}")
            elif kind in {"text", "subtitle", "counter"}:
                self.drawing(layer, index, start, end, enabled)
            else:
                self.overlay(layer, index, start, end, enabled)

        fade = ""
        transition = self.scene.get("transition")
        if transition == "fade":
            length = min(.38, self.duration / 3)
            fade = f"fade=t=in:d={number(length)},fade=t=out:st={number(self.duration - length)}:d={number(length)},"
        pad = f",tpad=stop_mode=clone:stop_duration={number(self.pad_end)}" if self.pad_end > 0 else ""
        self.append(f"{fade}format=yuv420p{pad}", "picture")

        maps = ["-map", "[picture]"]
        if self.include_audio:
            self.filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={number(self.duration)}[bed]")
            tracks = ["[bed]", *self.audio]
            self.filters.append("".join(tracks) + f"amix=inputs={len(tracks)}:duration=first:"
                                "normalize=0,alimiter=limit=0.90:level=0:latency=1[sound]")
            maps += ["-map", "[sound]"]
        (self.folder / "graph.txt").write_text(";\n".join(self.filters), encoding="utf-8")
        return [*self.inputs, "-/filter_complex", "graph.txt", *maps]


def build_global_audio(project, total_duration, folder):
    """Build a single-pass global audio filtergraph across all scenes without concat seams."""
    fps = project["fps"]
    events = []
    for track in project.get("audio", []):
        start = track.get("start", 0)
        end = min(track.get("end", total_duration), total_duration)
        if end > start:
            events.append({**track, "global_start": start, "global_end": end,
                           "role": track.get("role", "music")})

    scene_offset = 0.0
    for scene in project["scenes"]:
        s_frames = frame_count(scene["duration"], fps)
        s_dur = s_frames / fps
        for layer in scene["layers"]:
            if layer["type"] == "audio":
                start = layer.get("start", 0)
                end = min(layer.get("end", s_dur), s_dur)
                if end > start:
                    default_role = "voice" if layer.get("src", "").startswith(("generated-voice/", "audio/news-", "audio/edu-")) else "music"
                    events.append({**layer, "global_start": scene_offset + start, "global_end": scene_offset + end,
                                   "role": layer.get("role", default_role)})
            elif layer["type"] == "video" and layer.get("volume", 0) > 0:
                start = layer.get("start", 0)
                end = min(layer.get("end", s_dur), s_dur)
                if end > start:
                    events.append({"src": layer["src"], "kind": "video",
                                   "offset": layer.get("offset", 0), "volume": layer["volume"],
                                   "loop": layer.get("loop", False),
                                   "global_start": scene_offset + start, "global_end": scene_offset + end,
                                   "role": "sfx"})
        scene_offset += s_dur

    inputs = []
    filters = [f"anullsrc=r=48000:cl=stereo,atrim=duration={number(total_duration)}[bed]"]
    if not events:
        filters.append("[bed]anull[sound]")
        (folder / "audio_graph.txt").write_text(";\n".join(filters), encoding="utf-8")
        return [*inputs, "-/filter_complex", "audio_graph.txt", "-map", "[sound]"]

    voice_labels, music_labels, other_labels = [], [], []
    for idx, ev in enumerate(events):
        kind = ev.get("kind", "audio")
        path = asset(ev["src"], kind)
        fmt = DEMUXERS[path.suffix.lower()]
        if ev.get("loop"):
            inputs += ["-stream_loop", "-1"]
        inputs += ["-protocol_whitelist", "file", "-f", fmt, "-threads", "2"]
        if fmt == "mov":
            inputs += ["-enable_drefs", "0"]
        if ev.get("offset"):
            inputs += ["-ss", number(ev["offset"])]
        inputs += ["-i", str(path)]

        dur = ev["global_end"] - ev["global_start"]
        chain = [
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo",
            f"atrim=duration={number(dur)},asetpts=PTS-STARTPTS",
        ]
        if ev.get("fadeIn", 0) > 0:
            fi = min(ev["fadeIn"], dur / 2)
            chain.append(f"afade=t=in:st=0:d={number(fi)}")
        if ev.get("fadeOut", 0) > 0:
            fo = min(ev["fadeOut"], dur / 2)
            chain.append(f"afade=t=out:st={number(max(0, dur - fo))}:d={number(fo)}")
        chain.append(f"volume={number(ev.get('volume', 1))}")
        chain.append(f"adelay={round(ev['global_start'] * 48000)}S:all=1")
        label = f"[ga{idx}]"
        filters.append(",".join(chain) + label)
        role = ev.get("role", "music")
        if role == "voice":
            voice_labels.append(label)
        elif role == "music":
            music_labels.append(label)
        else:
            other_labels.append(label)

    use_ducking = bool(project.get("audioDucking", False)) and voice_labels and music_labels
    if use_ducking:
        if len(voice_labels) == 1:
            filters.append(f"{voice_labels[0]}asplit=2[voice_out][voice_sc]")
        else:
            filters.append("".join(voice_labels) + f"amix=inputs={len(voice_labels)}:duration=longest:normalize=0,asplit=2[voice_out][voice_sc]")
        if len(music_labels) == 1:
            filters.append(f"{music_labels[0]}anull[music_raw]")
        else:
            filters.append("".join(music_labels) + f"amix=inputs={len(music_labels)}:duration=longest:normalize=0[music_raw]")
        filters.append("[music_raw][voice_sc]sidechaincompress=threshold=0.03:ratio=4:attack=40:release=350[music_ducked]")
        mix_inputs = ["[bed]", "[music_ducked]", "[voice_out]", *other_labels]
    else:
        mix_inputs = ["[bed]", *music_labels, *voice_labels, *other_labels]

    filters.append("".join(mix_inputs) + f"amix=inputs={len(mix_inputs)}:duration=first:"
                   "normalize=0,alimiter=limit=0.90:level=0:latency=1[sound]")
    (folder / "audio_graph.txt").write_text(";\n".join(filters), encoding="utf-8")
    return [*inputs, "-/filter_complex", "audio_graph.txt", "-map", "[sound]"]


def encoder_options(export):
    encoder = export.get("encoder", "software")
    name = ENCODERS[export["codec"], encoder]
    quality = str(export.get("quality", 21))
    if encoder == "qsv":
        return ["-c:v", name, "-global_quality", quality, "-preset", "fast"]
    options = ["-c:v", name, "-preset", "veryfast", "-crf", quality, "-threads", "6"]
    if name == "libx265":
        options += ["-x265-params", "pools=4:frame-threads=2:log-level=error", "-tag:v", "hvc1"]
    return options


def prepare_fonts(project, folder):
    """Copy every referenced font (built-in alias or assets/ file) into the render temp folder."""
    specs = {"regular", "bold", "light", "mono"}
    for scene in project["scenes"]:
        for layer in scene["layers"]:
            if "font" in layer:
                specs.add(layer["font"])
    mapping = {}
    for idx, spec in enumerate(sorted(specs)):
        source = resolve_font(spec)
        local_name = f"font-{idx}{source.suffix.lower()}"
        shutil.copyfile(source, folder / local_name)
        mapping[spec] = (local_name, source)
    return mapping


def render_frame(project, timestamp, destination, max_size=960):
    """Render a single preview PNG frame at the given project timestamp."""
    project = validate(project)
    fps = project["fps"]
    total_dur = summary(project)["duration"]
    t = max(0.0, min(float(timestamp), max(0.0, total_dur - 1.0 / fps)))
    cursor = 0.0
    target_scene = project["scenes"][-1]
    local_t = 0.0
    for scene in project["scenes"]:
        dur = frame_count(scene["duration"], fps) / fps
        if t < cursor + dur or scene is project["scenes"][-1]:
            target_scene = scene
            local_t = max(0.0, min(t - cursor, max(0.0, dur - 1.0 / fps)))
            break
        cursor += dur

    width, height = (project["resolution"][key] for key in ("width", "height"))
    scale = min(1.0, max_size / max(width, height))
    width, height = (max(2, round(n * scale / 2) * 2) for n in (width, height))
    RUNTIME.mkdir(exist_ok=True)
    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="frame-", dir=RUNTIME) as temp:
        folder = Path(temp)
        font_files = prepare_fonts({"scenes": [target_scene]}, folder)
        graph = SceneGraph(target_scene, project, folder, width, height, font_files, include_audio=False)
        args = [*graph.build(), "-ss", number(local_t), "-frames:v", "1", "frame.png"]
        run_ffmpeg(args, folder, threading.Event(), timeout=30)
        os.replace(folder / "frame.png", destination)
    return {"output": str(destination), "width": width, "height": height, "timestamp": t}


def render(project, destination, preview=False, cancel=None, progress=lambda current, total: None, measure_gpu=False):
    project = validate(project)
    cancel = cancel or threading.Event()
    backend = project["export"].get("backend", "ffmpeg-cpu")
    if backend.startswith("fframes-") and not preview:
        from .native_adapter import render_native
        return render_native(project, Path(destination).resolve(), cancel, progress)
    width, height = (project["resolution"][key] for key in ("width", "height"))
    if preview:
        scale = min(1, 640 / max(width, height))
        width, height = (max(2, round(n * scale / 2) * 2) for n in (width, height))
    export = {**project["export"]}
    if preview:
        export.update(codec="h264", encoder="software", quality=26)
    total = summary(project)["frames"]
    fps = project["fps"]
    total_duration = total / fps
    RUNTIME.mkdir(exist_ok=True)
    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    metrics = {}
    complete = 0

    scenes = project["scenes"]
    xfade_Transitions = []
    for i in range(1, len(scenes)):
        tr = scenes[i].get("transition", "cut")
        if tr in XFADE_MAP:
            dur = min(scenes[i].get("transitionDuration", 0.45),
                      frame_count(scenes[i - 1]["duration"], fps) / fps / 2,
                      frame_count(scenes[i]["duration"], fps) / fps / 2)
            xfade_Transitions.append((i, XFADE_MAP[tr], dur))
    use_xfade = bool(xfade_Transitions)

    with tempfile.TemporaryDirectory(prefix="render-", dir=RUNTIME) as temp:
        folder = Path(temp)
        font_files = prepare_fonts(project, folder)
        segments = []
        pad_by_scene = {i - 1: d for i, _, d in xfade_Transitions}
        for index, scene in enumerate(scenes):
            if cancel.is_set():
                raise ProjectError("Render dibatalkan", code="cancelled")
            graph = SceneGraph(scene, project, folder, width, height, font_files,
                               include_audio=False, pad_end=pad_by_scene.get(index, 0.0))
            segment = f"scene-{index}.mp4"
            seg_dur = graph.duration + pad_by_scene.get(index, 0.0)
            args = [*graph.build(), "-an", *encoder_options(export), "-g", str(fps * 2),
                    "-pix_fmt", "yuv420p", "-t", number(seg_dur),
                    "-video_track_timescale", str(fps * 1000), segment]
            usage = run_ffmpeg(args, folder, cancel,
                               lambda frame: progress(complete + min(frame, graph.frames), total),
                               measure_gpu=measure_gpu)
            if "peak_ram_bytes" in usage:
                metrics["peak_ram_bytes"] = max(metrics.get("peak_ram_bytes", 0), usage["peak_ram_bytes"])
            if "cpu_seconds" in usage:
                metrics["cpu_seconds"] = metrics.get("cpu_seconds", 0) + usage["cpu_seconds"]
            if measure_gpu:
                previous = metrics.get("gpu_utilization_pct")
                current = usage["gpu_utilization_pct"]
                if current is not None or previous is None:
                    metrics["gpu_utilization_pct"] = max(
                        (item for item in (previous, current) if item is not None), default=None)
                metrics["gpu_samples"] = metrics.get("gpu_samples", 0) + usage["gpu_samples"]
                engines = metrics.setdefault("gpu_peak_by_engine_pct", {})
                for engine, value in usage["gpu_peak_by_engine_pct"].items():
                    engines[engine] = max(engines.get(engine, 0), value)
            complete += graph.frames
            segments.append(f"file '{segment}'\nduration {number(graph.duration)}")

        if use_xfade:
            # Join scenes with cross-scene xfade filtergraph.
            xf_inputs = []
            for index in range(len(scenes)):
                xf_inputs += ["-i", f"scene-{index}.mp4"]
            xf_filters = []
            prev = "[0:v]"
            offset_acc = frame_count(scenes[0]["duration"], fps) / fps
            xf_lookup = {i: (tr, dur) for i, tr, dur in xfade_Transitions}
            for i in range(1, len(scenes)):
                s_dur = frame_count(scenes[i]["duration"], fps) / fps
                tr, tdur = xf_lookup.get(i, ("fade", 0.01))
                out_lbl = "[vmerged]" if i == len(scenes) - 1 else f"[vx{i}]"
                if i in xf_lookup:
                    xf_filters.append(f"{prev}[{i}:v]xfade=transition={tr}:duration={number(tdur)}:offset={number(offset_acc)}{out_lbl}")
                else:
                    xf_filters.append(f"{prev}[{i}:v]xfade=transition=fade:duration=0.001:offset={number(offset_acc - 0.001)}{out_lbl}")
                prev = out_lbl
                offset_acc += s_dur
            (folder / "xfade.txt").write_text(";\n".join(xf_filters), encoding="utf-8")
            run_ffmpeg([*xf_inputs, "-/filter_complex", "xfade.txt", "-map", "[vmerged]",
                        *encoder_options(export), "-pix_fmt", "yuv420p",
                        "-video_track_timescale", str(fps * 1000), "-t", number(total_duration),
                        "video_merged.mp4"], folder, cancel)
        else:
            (folder / "segments.txt").write_text("\n".join(segments), encoding="ascii")
            run_ffmpeg(["-f", "concat", "-safe", "1", "-i", "segments.txt", "-map", "0:v",
                        "-c:v", "copy", "-t", number(total_duration), "video_merged.mp4"], folder, cancel)

        # Single-pass global audio mix + mux with faststart.
        audio_args = build_global_audio(project, total_duration, folder)
        audio_input_count = len([a for a in audio_args if a == "-i"])
        audio_graph = (folder / "audio_graph.txt").read_text(encoding="utf-8")
        # Offset stream indices in audio_graph by 1 because video_merged.mp4 is input 0.
        if audio_input_count > 0:
            import re
            audio_graph = re.sub(r"\[(\d+):a\]", lambda m: f"[{int(m.group(1)) + 1}:a]", audio_graph)
            (folder / "audio_graph.txt").write_text(audio_graph, encoding="utf-8")
        # Strip trailing ["-map", "[sound]"] from audio_args so we can combine cleanly
        mux_inputs = ["-i", "video_merged.mp4", *audio_args[:-2]]
        run_ffmpeg([*mux_inputs, "-map", "0:v", "-map", "[sound]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                    "-t", number(total_duration), "result.mp4"], folder, cancel)
        if cancel.is_set():
            raise ProjectError("Render dibatalkan", code="cancelled")
        os.replace(folder / "result.mp4", destination)

    progress(total, total)
    elapsed = time.perf_counter() - started
    if "cpu_seconds" in metrics:
        metrics["cpu_utilization_pct"] = 100 * metrics["cpu_seconds"] / (elapsed * (os.cpu_count() or 1))
    return {"output": str(destination), "seconds": elapsed, "frames": total,
            "backend": "ffmpeg-cpu", "encoder": export.get("encoder", "software"),
            "render_fps": total / elapsed, "realtime_factor": total / fps / elapsed,
            "width": width, "height": height, "bytes": destination.stat().st_size, **metrics}
