"""Store and preview render-compatible media in the local asset library."""
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

from .project import ASSETS, DEMUXERS, EXTENSIONS, MAX_ASSET, ProjectError, asset, asset_index
from .render import FFMPEG, FFPROBE, NO_WINDOW, RUNTIME

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
        ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".ogv": "video/ogg",
        ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac"}
LABELS = {
    "art/kite/intro.png": ("Layang-layang di langit", "layang layangan kite langit terbang pembuka"),
    "art/kite/lift.png": ("Layang-layang · Angin dan gaya angkat", "layang kite angin gaya angkat terbang"),
    "art/kite/control.png": ("Layang-layang · Tali dan ekor", "layang kite tali ekor stabil sudut"),
    "art/kite/summary.png": ("Layang-layang · Ringkasan diagram", "layang kite angin gaya angkat tali ekor penutup"),
    "art/cycle.png": ("Diagram siklus air", "siklus air awan hujan evaporasi penguapan kondensasi"),
    "news/nasa-earth.jpg": ("NASA · Bumi dari Apollo 17", "bumi earth orbit antariksa foto arsip awan nasa"),
    "news/nasa-horizon.jpg": ("NASA · Cakrawala Bumi dari ISS", "bumi earth orbit antariksa cakrawala iss nasa"),
}
THUMB_SLOTS = threading.BoundedSemaphore(3)


def kind_for(suffix):
    return next((kind for kind in ("image", "video", "audio") if suffix in EXTENSIONS[kind]), None)


def library_asset(source):
    kind = kind_for(Path(source).suffix.lower())
    if not kind:
        raise ProjectError("Format aset tidak didukung.", "$.src", "invalid_asset")
    return asset(source, kind), kind


def delete_library_asset(source):
    target, _ = library_asset(source)
    if not source.startswith("library/"):
        raise ProjectError("Hanya aset di pustaka unggahan/impor (library/) yang dapat dihapus.",
                           "$.src", "invalid_asset")
    folder = target.parent
    if folder.parent != (ASSETS / "library").resolve():
        raise ProjectError("Lokasi aset pustaka tidak valid.", "$.src", "invalid_asset")
    for item in folder.iterdir():
        if item.is_file():
            item.unlink()
    folder.rmdir()
    return {"deleted": source}


def input_options(path):
    demuxer = DEMUXERS[path.suffix.lower()]
    args = ["-protocol_whitelist", "file", "-f", demuxer]
    if demuxer == "image2":
        args += ["-pattern_type", "none"]
    elif demuxer == "mov":
        args += ["-enable_drefs", "0"]
    return args


def probe_media(path, kind):
    if not FFPROBE:
        raise ProjectError("FFprobe diperlukan untuk mengimpor media.", "$.file", "missing_tool")
    command = [FFPROBE, "-v", "error", *input_options(path), "-show_streams", "-show_format", "-of", "json", str(path)]
    media = {}
    try:
        result = subprocess.run(command, capture_output=True, check=True, timeout=16, creationflags=NO_WINDOW)
        report = json.loads(result.stdout)
        stream_type = "audio" if kind == "audio" else "video"
        track = next(s for s in report["streams"] if s["codec_type"] == stream_type and
                     not s.get("disposition", {}).get("attached_pic"))
        if track.get("codec_name") in {None, "unknown"}:
            raise ValueError("unknown codec")
        if stream_type == "video":
            width, height = int(track["width"]), int(track["height"])
            if min(width, height) <= 0 or width * height > 16777216:
                raise ProjectError("Ukuran gambar atau video maksimal 16 juta piksel per frame.",
                                   "$.file", "invalid_asset")
            media.update(width=width, height=height)
        if kind != "image":
            duration = float(report["format"].get("duration", track.get("duration", 0)))
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError("unknown duration")
            media["duration"] = duration
    except (OSError, subprocess.SubprocessError, KeyError, StopIteration, ValueError) as exc:
        if isinstance(exc, ProjectError):
            raise
        raise ProjectError("Isi file tidak terbaca atau tidak cocok dengan format media.", "$.file", "invalid_asset") from exc
    return media


def describe_asset(row):
    source = row["src"]
    label, keywords = LABELS.get(source, (Path(source).stem.replace("_", " ").replace("-", " "), ""))
    result = {**row, "name": label, "tags": keywords}
    if source.startswith("library/"):
        try:
            metadata = json.loads((ASSETS / source).with_name("metadata.json").read_text(encoding="utf-8"))
            for key in ("name", "tags", "width", "height", "duration", "credit"):
                if key in metadata:
                    result[key] = metadata[key]
        except (OSError, ValueError):
            pass
    return result


def assets():
    return [describe_asset(row) for row in asset_index()]


def store_media(filename, reader, length=None, *, tags="", credit=None, duration_limit=None):
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    suffix = Path(filename).suffix.lower()
    kind = kind_for(suffix)
    if not kind:
        raise ProjectError("Gunakan gambar PNG/JPG/WebP, video MP4/MOV/WebM/OGV, atau audio WAV/MP3/M4A/AAC/FLAC.",
                           "$.file", "invalid_asset")
    if length is not None and not 0 < length <= MAX_ASSET:
        raise ProjectError("Ukuran aset harus antara 1 byte dan 128 MiB.", "$.file", "invalid_size")
    target_dir = ASSETS / "library" / uuid.uuid4().hex
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="media-upload-", dir=RUNTIME) as temporary:
        staging = Path(temporary) / "content"
        staging.mkdir()
        path = staging / ("media" + suffix)
        count = 0
        with path.open("wb") as stream:
            while length is None or count < length:
                chunk = reader.read(min(128 * 1024, length-count) if length is not None else 128 * 1024)
                if not chunk:
                    break
                count += len(chunk)
                if count > MAX_ASSET:
                    raise ProjectError("Ukuran aset melebihi 128 MiB.", "$.file", "invalid_size")
                stream.write(chunk)
        if count == 0 or length is not None and count != length:
            raise ProjectError("File kosong atau unggahan belum lengkap.", "$.file", "invalid_asset")
        metadata = {"name": Path(filename).stem[:180], "tags": tags[:240], **probe_media(path, kind)}
        if duration_limit is not None and metadata.get("duration", 0) > duration_limit:
            raise ProjectError("Pilih klip Commons berdurasi maksimal 120 detik.", "$.file", "invalid_asset")
        if credit:
            metadata["credit"] = credit
        (staging / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        staging.rename(target_dir)
    source = (target_dir / path.name).relative_to(ASSETS).as_posix()
    return {"src": source, "type": kind, "bytes": count, **metadata}


def thumbnail(path, kind):
    if kind == "audio" or not FFMPEG:
        return None
    details = path.stat()
    digest = hashlib.sha256(f"{path}|{details.st_size}|{details.st_mtime_ns}".encode()).hexdigest()
    cache = RUNTIME / "asset-thumbnails"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"{digest}.jpg"
    if target.is_file():
        return target
    with THUMB_SLOTS, tempfile.TemporaryDirectory(prefix="thumb-", dir=cache) as directory:
        if target.is_file():
            return target
        generated = Path(directory) / "frame.jpg"
        for position in ([.8, 0] if kind == "video" else [0]):
            seek = ["-ss", str(position)] if position else []
            command = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *seek,
                       *input_options(path), "-threads", "2", "-max_pixels", "16777216", "-i", str(path),
                       "-map", "0:v:0", "-frames:v", "1", "-an", "-vf",
                       "scale=360:220:force_original_aspect_ratio=decrease", "-q:v", "4", str(generated)]
            try:
                subprocess.run(command, capture_output=True, check=True, timeout=12, creationflags=NO_WINDOW)
            except (OSError, subprocess.SubprocessError):
                continue
            if generated.is_file() and generated.stat().st_size:
                os.replace(generated, target)
                return target
    return None
