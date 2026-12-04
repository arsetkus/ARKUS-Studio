from functools import lru_cache
import json
import math
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
MAX_JSON = 512 * 1024
MAX_ASSET = 128 * 1024 * 1024
MAX_DURATION = 300
FONTS = {"regular": "segoeui.ttf", "bold": "segoeuib.ttf", "light": "segoeuil.ttf", "mono": "consola.ttf"}
NATIVE_BASE_ASPECTS = ((1920, 1080), (1080, 1920), (1080, 1080), (1440, 1080), (1080, 1350))


def is_native_resolution(width, height):
    ew, eh = (width // 2) * 2, (height // 2) * 2
    for bw, bh in NATIVE_BASE_ASPECTS:
        scale = ew / bw
        sw = max(2, round((bw * scale) / 2) * 2)
        sh = max(2, round((bh * scale) / 2) * 2)
        if sw == ew and sh == eh:
            return True
    return False
EXTENSIONS = {
    "image": {".png", ".jpg", ".jpeg", ".webp"},
    "video": {".mp4", ".mov", ".webm", ".ogv"},
    "audio": {".wav", ".mp3", ".m4a", ".aac", ".flac"},
    "waveform": {".wav", ".mp3", ".m4a", ".aac", ".flac"},
    "font": {".ttf", ".otf"},
}
DEMUXERS = {".png": "image2", ".jpg": "image2", ".jpeg": "image2", ".webp": "image2",
            ".mp4": "mov", ".mov": "mov", ".webm": "matroska", ".ogv": "ogg", ".m4a": "mov",
            ".wav": "wav", ".mp3": "mp3", ".aac": "aac", ".flac": "flac"}
SCHEMA_PATH = ROOT / "engine" / "project.schema.json"
TYPES = {"object": dict, "array": list, "string": str, "integer": int,
         "number": (int, float), "boolean": bool}


class ProjectError(ValueError):
    def __init__(self, message, location="$", code="invalid_project"):
        super().__init__(message)
        self.location = location
        self.code = code

    def as_dict(self):
        return {"code": self.code, "location": self.location, "message": str(self)}


@lru_cache(maxsize=1)
def _schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def decode(raw):
    if len(raw) > MAX_JSON:
        raise ProjectError("Ukuran JSON melebihi 512 KiB")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ProjectError(f"Properti duplikat: {key}")
            result[key] = value
        return result

    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                          parse_constant=lambda token: None)
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, ProjectError):
            raise
        raise ProjectError("JSON UTF-8 tidak dapat dibaca") from exc


def load(path):
    try:
        with Path(path).open("rb") as stream:
            return validate(decode(stream.read(MAX_JSON + 1)))
    except OSError as exc:
        raise ProjectError("File proyek tidak dapat dibaca", code="file_error") from exc


def asset(relative, kind):
    parts = relative.split("/")
    if any(part in {"", ".", ".."} or not all(c.isalnum() or c in "_-." for c in part)
           for part in parts):
        raise ProjectError("Gunakan path relatif di assets/ dengan nama file sederhana")
    candidate = ASSETS.joinpath(*parts).resolve()
    if not candidate.is_relative_to(ASSETS.resolve()) or candidate.suffix.lower() not in EXTENSIONS[kind]:
        raise ProjectError(f"Format atau lokasi aset {kind} tidak diizinkan")
    if not candidate.is_file() or not 0 < candidate.stat().st_size <= MAX_ASSET:
        raise ProjectError(f"Aset tidak tersedia atau melebihi 128 MiB: {relative}")
    return candidate


def system_font_path(alias):
    filename = FONTS[alias]
    candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / filename,
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ProjectError(f"Font sistem {filename} tidak ditemukan", code="missing_tool")


def resolve_font(font_spec):
    if font_spec in FONTS:
        return system_font_path(font_spec)
    return asset(font_spec, "font")


def check(value, rule, schema, path):
    if "$ref" in rule:
        check(value, schema["$defs"][rule["$ref"].split("/")[-1]], schema, path)
        return
    if "oneOf" in rule:
        if isinstance(value, dict):
            layer_type = value.get("type")
            if type(layer_type) is str and layer_type in schema["$defs"]:
                for choice in rule["oneOf"]:
                    if choice.get("$ref") == "#/$defs/" + layer_type:
                        check(value, choice, schema, path)
                        return
        for choice in rule["oneOf"]:
            try:
                check(value, choice, schema, path)
                return
            except ProjectError:
                continue
        raise ProjectError("Tidak ada tipe layer yang cocok", path)
    kind = rule.get("type")
    if kind and (not isinstance(value, TYPES[kind]) or kind in {"number", "integer"} and type(value) is bool):
        raise ProjectError(f"Harus bertipe {kind}", path)
    if "const" in rule and value != rule["const"] or "enum" in rule and value not in rule["enum"]:
        raise ProjectError("Nilai tidak didukung", path)
    if kind in {"integer", "number"}:
        if (type(value) is float and not math.isfinite(value) or value < rule.get("minimum", -math.inf)
                or value > rule.get("maximum", math.inf)):
            raise ProjectError("Angka di luar batas", path)
    if kind == "object":
        properties = rule.get("properties", {})
        for key in rule.get("required", ()):
            if key not in value:
                raise ProjectError("Properti wajib", f"{path}.{key}")
        for key, item in value.items():
            if key not in properties and rule.get("additionalProperties") is False:
                raise ProjectError("Properti tidak dikenal", f"{path}.{key}")
            if key in properties:
                check(item, properties[key], schema, f"{path}.{key}")
    if kind == "array":
        if not rule.get("minItems", 0) <= len(value) <= rule.get("maxItems", math.inf):
            raise ProjectError("Jumlah item di luar batas", path)
        for index, item in enumerate(value):
            check(item, rule["items"], schema, f"{path}[{index}]")
    if kind == "string":
        if (not rule.get("minLength", 0) <= len(value) <= rule.get("maxLength", math.inf)
                or any(ord(c) < 32 and c != "\n" or 0xD800 <= ord(c) <= 0xDFFF for c in value)
                or "pattern" in rule and not re.fullmatch(rule["pattern"], value)):
            raise ProjectError("Format atau panjang teks tidak valid", path)


def frame_count(seconds, fps):
    return round(seconds * fps)


def validate(project):
    schema = _schema()
    check(project, schema, schema, "$")
    width, height = (project["resolution"][key] for key in ("width", "height"))
    if width % 2 or height % 2:
        raise ProjectError("Dimensi harus genap untuk YUV 4:2:0", "$.resolution")
    fps = project["fps"]
    export = project["export"]
    native = export.get("backend", "ffmpeg-cpu").startswith("fframes-")
    if native:
        if not is_native_resolution(width, height):
            raise ProjectError("Native fframes mendukung rasio 16:9, 9:16, 1:1, 4:3, dan 4:5", "$.resolution")
    frames = sum(frame_count(s["duration"], fps) for s in project["scenes"])
    if frames > MAX_DURATION * fps:
        raise ProjectError(f"Durasi total maksimum {MAX_DURATION} detik", "$.scenes")
    total_duration = frames / fps
    if "duration" in project and abs(project["duration"] - total_duration) > 0.05:
        raise ProjectError("Durasi harus sama dengan total scene setelah pembulatan frame", "$.duration")
    referenced_assets = set()
    for ai, track in enumerate(project.get("audio", [])):
        path = f"$.audio[{ai}]"
        if not 0 <= track.get("start", 0) < track.get("end", total_duration) <= total_duration + 0.000001:
            raise ProjectError("Rentang audio global berada di luar durasi proyek", path)
        try:
            referenced_assets.add(asset(track["src"], "audio"))
        except ProjectError as exc:
            raise ProjectError(str(exc), f"{path}.src", "invalid_asset") from exc
    for si, scene in enumerate(project["scenes"]):
        duration = frame_count(scene["duration"], fps) / fps
        if scene.get("transitionDuration", 0) > duration / 2 + 0.000001:
            raise ProjectError("Durasi transisi melebihi setengah durasi scene", f"$.scenes[{si}].transitionDuration")
        for li, layer in enumerate(scene["layers"]):
            path = f"$.scenes[{si}].layers[{li}]"
            if not 0 <= layer.get("start", 0) < layer.get("end", duration) <= duration + 0.000001:
                raise ProjectError("Rentang layer berada di luar scene", path)
            if layer["type"] in EXTENSIONS:
                try:
                    referenced_assets.add(asset(layer["src"], layer["type"]))
                except ProjectError as exc:
                    raise ProjectError(str(exc), f"{path}.src", "invalid_asset") from exc
            if "font" in layer:
                font_spec = layer["font"]
                if font_spec not in FONTS:
                    try:
                        referenced_assets.add(asset(font_spec, "font"))
                    except ProjectError as exc:
                        raise ProjectError(
                            f"Font tidak dikenal atau bukan aset .ttf/.otf di assets/: {font_spec}",
                            f"{path}.font", "invalid_asset"
                        ) from exc
            times = [key["time"] for key in layer.get("keyframes", [])]
            length = layer.get("end", duration) - layer.get("start", 0)
            if times and (times != sorted(set(times)) or times[-1] > length + 0.000001):
                raise ProjectError("Waktu keyframe harus meningkat dan berada dalam layer", path)
    if sum(path.stat().st_size for path in referenced_assets) > 256 * 1024 * 1024:
        raise ProjectError("Total aset unik melebihi 256 MiB", code="invalid_asset")
    return project


def summary(project):
    frames = sum(frame_count(scene["duration"], project["fps"]) for scene in project["scenes"])
    return {"project": project["project"], "frames": frames, "duration": frames / project["fps"],
            "resolution": project["resolution"], "fps": project["fps"],
            "backend": project["export"].get("backend", "ffmpeg-cpu"),
            "encoder": project["export"].get("encoder", "software")}


def templates():
    return [{"id": path.stem, "project": load(path)} for path in sorted((ROOT / "demos").glob("*.json"))]


def asset_index():
    rows = []
    for path in sorted(ASSETS.rglob("*")):
        for kind in ("image", "video", "audio", "font"):
            if path.suffix.lower() in EXTENSIONS[kind]:
                relative = path.relative_to(ASSETS).as_posix()
                try:
                    checked = asset(relative, kind)
                except ProjectError:
                    break
                rows.append({"src": relative, "type": kind, "bytes": checked.stat().st_size})
                break
    return rows
