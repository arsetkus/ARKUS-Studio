"""Compile a local script into a validated ARKUS storyboard."""
import base64
import io
import json
import math
import os
import re
import subprocess
import tempfile
import textwrap
import threading
import uuid
import wave
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .project import ASSETS, MAX_DURATION, ROOT, ProjectError, validate
from .render import NO_WINDOW, RUNTIME
from .script_visuals import scene_visual

THEMES = {
    "studio": ("#15141B", "#F4C66C"),
    "ocean": ("#0D1A2A", "#78DEEF"),
    "emerald": ("#0A1412", "#56EBB3"),
    "editorial": ("#181615", "#E8D5B7"),
}

MAX_FILE = 350 * 1024
MAX_TEXT = 12000
FPS = 30
def _venv_py(folder: Path) -> Path:
    return folder / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


VOICE_PYTHON = _venv_py(RUNTIME / "vo-venv")
VOICE_MODEL = RUNTIME / "vo-model"
ARSET_VOICE = "arset"
AUDIO8_PYTHON = _venv_py(RUNTIME / "audio8-venv")
AUDIO8_MODEL = RUNTIME / "audio8-realistic-air" / "ready"
ARSET_PROFILE = RUNTIME / "voice-clone"
TUTUR_PYTHON = _venv_py(RUNTIME / "tutur-venv")
TUTUR_MODEL = RUNTIME / "tutur-v1" / "tutur.onnx"
TUTUR_SPEAKERS = {"tutur-f1": 0, "tutur-f2": 1, "tutur-f3": 2, "tutur-m1": 3}
VOICE_LABELS = {
    "F1": "Supertonic F1", "M1": "Supertonic M1",
    "tutur-f1": "Tutur Perempuan 1", "tutur-f2": "Tutur Perempuan 2",
    "tutur-f3": "Tutur Perempuan 3", "tutur-m1": "Tutur Laki-laki",
    ARSET_VOICE: "Arset Kusnadi", "none": "Tanpa suara",
}
VOICE_PRESETS = tuple(VOICE_LABELS)
LAYOUTS = {"landscape": (1920, 1080), "portrait": (1080, 1920)}
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)|^((?:scene|adegan|babak)[ \t]+\d+(?:\s*[:–—-].*)?)",
                     re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+")
VOICE_SLOT = threading.BoundedSemaphore(1)


def invalid(message, field="text"):
    return ProjectError(message, f"$.{field}", "invalid_script")


def read_docx(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            member = package.getinfo("word/document.xml")
            if member.file_size > 1024 * 1024:
                raise invalid("Isi dokumen Word terlalu besar.")
            xml = package.read(member)
        if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", xml.replace(b"\0", b""), re.IGNORECASE):
            raise invalid("Dokumen Word memuat deklarasi XML yang tidak didukung.")
        document = ElementTree.fromstring(xml)
    except (zipfile.BadZipFile, KeyError, RuntimeError, ElementTree.ParseError, NotImplementedError) as exc:
        raise invalid("File DOCX tidak dapat dibaca.") from exc
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in document.iter(w + "p"):
        text = "".join((node.text or "") if node.tag == w + "t" else " "
                       for node in paragraph.iter() if node.tag in {w + "t", w + "tab", w + "br"})
        if text.strip():
            style = paragraph.find(f"{w}pPr/{w}pStyle")
            label = style.get(w + "val", "").lower() if style is not None else ""
            if label == "title":
                text = "# " + text
            elif label.startswith("heading"):
                text = "## " + text
            paragraphs.append(text)
    return "\n\n".join(paragraphs)


def read_script(data, suffix):
    if len(data) > MAX_FILE:
        raise invalid("Ukuran file naskah maksimal 350 KiB.")
    if suffix == ".docx":
        return read_docx(data)
    if suffix not in {".txt", ".md"}:
        raise invalid("Gunakan file TXT, Markdown (.md), atau DOCX.")
    try:
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        return data.decode(encoding)
    except UnicodeError as exc:
        raise invalid("Simpan naskah sebagai teks UTF-8 atau UTF-16.") from exc


def parse_script(text):
    if not isinstance(text, str) or len(text) > MAX_TEXT or any(
            ord(char) < 32 and char not in "\r\n\t" or 0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise invalid("Naskah harus berupa teks bersih dengan maksimum 12.000 karakter.")
    title, name, sections, paragraph = "", "", [], []
    use_headings = any(heading[1] != "#" for line in text.splitlines()
                       if (heading := HEADING.fullmatch(line.strip())))
    for raw in text.splitlines():
        line = raw.strip()
        heading = HEADING.fullmatch(line)
        if heading:
            if paragraph:
                sections.append((name, " ".join(paragraph)))
                paragraph = []
            if heading[1] == "#" and not title and not sections and not name:
                title = heading[2].strip()
            else:
                name = (heading[2] or heading[3]).strip()
        elif line:
            paragraph.append(re.sub(r"^[-*+]\s+", "", line))
        elif paragraph and not use_headings:
            sections.append((name, " ".join(paragraph)))
            paragraph = []
    if paragraph:
        sections.append((name, " ".join(paragraph)))
    if not sections:
        raise invalid("Tambahkan isi narasi setelah judul.")
    return title, sections


def utterances(text, columns):
    result = []
    for sentence in SENTENCE_BREAK.split(text):
        for spoken in textwrap.wrap(sentence, width=columns * 6, break_on_hyphens=False, break_long_words=False):
            lines = textwrap.wrap(spoken, width=columns, break_on_hyphens=False)
            cards = ["\n".join(lines[index:index + 2]) for index in range(0, len(lines), 2)]
            if len(cards) > 8:
                raise invalid("Ada kata yang terlalu panjang untuk ditampilkan sebagai caption.")
            result.append((spoken, cards))
    return result


def display_title(title, columns):
    lines = textwrap.wrap(title, width=columns, break_on_hyphens=False)
    if len(lines) > 2:
        lines[1] = lines[1][:columns - 1].rstrip() + "…"
    return "\n".join(lines[:2])


def voice_available(voice="F1"):
    if isinstance(voice, str) and voice.startswith("audio-studio:"):
        return True
    if voice in TUTUR_SPEAKERS:
        return (TUTUR_PYTHON.is_file() and TUTUR_MODEL.is_file()
                and TUTUR_MODEL.with_suffix(".onnx.json").is_file())
    if voice == ARSET_VOICE:
        required = ("config.json", "processor_config.json", "tokenizer.json", "tokenizer_config.json",
                    "configuration_arktts.py", "processing_arktts.py", "modeling_arktts.py",
                    "modeling_arktts_codec.py", "model.safetensors", "codec.pth")
        return (AUDIO8_PYTHON.is_file() and all((AUDIO8_MODEL / file).is_file() for file in required)
                and all((ARSET_PROFILE / file).is_file() for file in ("reference.wav", "reference.txt")))
    required = ("onnx/duration_predictor.onnx", "onnx/text_encoder.onnx", "onnx/vector_estimator.onnx",
                "onnx/vocoder.onnx", "onnx/tts.json", "onnx/unicode_indexer.json",
                "voice_styles/F1.json", "voice_styles/M1.json")
    return VOICE_PYTHON.is_file() and all((VOICE_MODEL / file).is_file() for file in required)


def synthesize(cues, voice, output, cancel=None, progress=None):
    if not VOICE_SLOT.acquire(blocking=False):
        raise ProjectError("Pembuatan voice-over sedang berjalan. Coba lagi setelah selesai.",
                           "$.voice", "voice_busy")
    proc = None
    try:
        python, worker, timeout = VOICE_PYTHON, "engine.script_voice", 150
        env = {**os.environ, "HF_HUB_OFFLINE": "1"}
        label = VOICE_LABELS[voice]
        if voice == ARSET_VOICE:
            python, worker = AUDIO8_PYTHON, "engine.script_voice_audio8"
            timeout = 180 + 60 * len(cues) + 10 * sum(len(cue.split()) for cue in cues)
            env.update(TRANSFORMERS_OFFLINE="1", HF_MODULES_CACHE=str(ARSET_PROFILE / "hf_modules"))
        elif voice in TUTUR_SPEAKERS:
            python, worker = TUTUR_PYTHON, "engine.script_voice_tutur"
        if progress:
            progress(1, len(cues) + 1, f"Menyiapkan {label} untuk {len(cues)} kalimat…")
        proc = subprocess.Popen(
            [str(python), "-m", worker, str(output)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=ROOT,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=NO_WINDOW,
        )
        proc.stdin.write(json.dumps({"voice": voice, "lines": cues}, ensure_ascii=True))
        proc.stdin.close()
        deadline = os.times() if False else (len(cues), timeout)
        import time as _time
        end_time = _time.monotonic() + timeout
        while proc.poll() is None:
            if cancel and cancel.is_set():
                proc.kill()
                proc.wait()
                raise ProjectError("Pembuatan voice-over dibatalkan.", "$.voice", "cancelled")
            if _time.monotonic() > end_time:
                proc.kill()
                proc.wait()
                raise subprocess.TimeoutExpired(proc.args, timeout)
            ready = len(list(output.glob("cue-*.wav")))
            if progress:
                progress(min(len(cues), ready + 1), len(cues) + 1,
                         f"Membuat narasi {label} ({ready}/{len(cues)})…")
            _time.sleep(0.35)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, proc.args, output="", stderr=proc.stderr.read())
        durations = []
        for index in range(len(cues)):
            with wave.open(str(output / f"cue-{index:03}.wav"), "rb") as audio:
                durations.append(audio.getnframes() / audio.getframerate())
        return durations
    except ProjectError:
        raise
    except (OSError, subprocess.SubprocessError, wave.Error, EOFError) as exc:
        raise ProjectError("Voice-over lokal gagal dibuat. Coba lagi atau pilih Tanpa suara.",
                           "$.voice", "voice_failed") from exc
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        VOICE_SLOT.release()


def compose(plan, title, layout, durations, voice_folder, theme="studio"):
    portrait = layout == "portrait"
    width, height = LAYOUTS[layout]
    bg_color, accent_color = THEMES.get(theme, THEMES["studio"])
    scenes, total, index = [], 0, 0
    for name, cue_list, (visual, visual_kind) in plan:
        layers = [
            {"type": "shape", "x": .085, "y": .065 if visual else .17, "width": .10,
             "height": .006, "color": accent_color},
            {"type": "text", "content": display_title(name, 21 if portrait else 30),
             "x": .085, "y": .108 if visual else .218, "size": .043 if portrait else .049, "font": "bold",
             "color": accent_color, "animation": "rise"},
        ]
        caption_y = .61 if portrait else .69
        if visual:
            visual_layer = {"type": visual_kind or "image", "src": visual, "x": .075 if portrait else .19,
                            "y": .235 if portrait else .255, "width": .85 if portrait else .62,
                            "height": .42 if portrait else .51, "fit": "contain", "animation": "fadeIn"}
            if visual_kind == "video":
                visual_layer["loop"] = True
            layers.append(visual_layer)
            caption_y = .72 if portrait else .823
        cursor = 12
        for spoken, cards in cue_list:
            seconds = durations[index] if durations is not None else max(1.75, len(spoken.split()) / 2.45)
            cue_end = cursor + max(len(cards), math.ceil(seconds * FPS)) + 3
            weights = [len("".join(card.split())) for card in cards]
            total_weight = sum(weights)
            boundary, accumulated = cursor, 0
            for card_index, (card, weight) in enumerate(zip(cards, weights)):
                accumulated += weight
                target = cursor + round((cue_end - cursor) * accumulated / total_weight)
                cutoff = min(cue_end - (len(cards) - card_index - 1), max(boundary + 1, target))
                layers.append({"type": "subtitle", "content": card, "x": .5, "y": caption_y,
                               "size": .036 if portrait else .044, "start": boundary / FPS, "end": cutoff / FPS})
                boundary = cutoff
            if voice_folder:
                layers.append({"type": "audio", "src": f"{voice_folder}/cue-{index:03}.wav",
                               "start": cursor / FPS, "end": cue_end / FPS, "role": "voice"})
            cursor = cue_end + 8
            index += 1
        total += cursor
        scenes.append({"name": name, "duration": cursor / FPS, "background": bg_color,
                       "transition": "fade", "layers": layers})
    if total > 120 * FPS:
        raise invalid(f"Naskah menghasilkan video {total / FPS:.1f} detik. Ringkas agar maksimal 120 detik.")
    return {"schemaVersion": 1, "project": title, "language": "id", "audioDucking": True,
            "resolution": {"width": width, "height": height},
            "fps": FPS, "duration": total / FPS, "scenes": scenes,
            "export": {"format": "mp4", "codec": "h264", "backend": "ffmpeg-cpu", "encoder": "software"}}


def synthesize_audio_studio(cues, voice_spec, dialect, output, progress=None):
    studio_voice = voice_spec.split(":", 1)[1] if voice_spec.startswith("audio-studio:") else voice_spec
    if progress:
        progress(1, len(cues) + 1, f"Menghubungkan ARKUS Audio Studio ({studio_voice}, {dialect})…")
    try:
        from audio_studio.client import AudioStudioClient
        client = AudioStudioClient()
        client.health()
        batch = client.synthesize_batch(cues, voice_id=studio_voice, dialect=dialect)
        durations = []
        for idx, cue_info in enumerate(batch["manifest"]["cues"]):
            dest = output / f"cue-{idx:03}.wav"
            client.download_file(cue_info["audio_url"], dest)
            durations.append(float(cue_info["duration_sec"]))
            if progress:
                progress(idx + 1, len(cues) + 1, f"Audio Studio ({idx + 1}/{len(cues)})…")
        return durations
    except Exception:
        # Fallback to direct local AudioEngine when standalone Audio Studio server is offline
        from audio_studio.engines import AudioEngine
        engine = AudioEngine()
        try:
            durations = []
            for idx, line in enumerate(cues):
                dest = output / f"cue-{idx:03}.wav"
                meta = engine.synthesize_to_path(text=line, voice_id=studio_voice, destination=dest, dialect=dialect)
                durations.append(float(meta["duration_sec"]))
                if progress:
                    progress(idx + 1, len(cues) + 1, f"Audio Studio lokal ({idx + 1}/{len(cues)})…")
            return durations
        finally:
            engine.shutdown()


def convert_script(text, title="", layout="landscape", voice="auto", theme="studio", *, fallback_title="",
                   dialect="id", cancel=None, progress=None):
    if not isinstance(title, str) or len(title) > 100 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in title):
        raise invalid("Judul harus berupa teks satu baris, maksimal 100 karakter.", "title")
    if not isinstance(layout, str) or layout not in LAYOUTS:
        raise invalid("Pilih format landscape atau portrait.", "layout")
    is_studio_voice = isinstance(voice, str) and voice.startswith("audio-studio:") and len(voice) > len("audio-studio:")
    if not isinstance(voice, str) or (voice not in ("auto", *VOICE_PRESETS) and not is_studio_voice):
        raise invalid("Pilih salah satu suara yang tersedia di menu Narasi Indonesia.", "voice")
    if dialect not in ("id", "padang", "agam", "pariaman", "payakumbuh"):
        raise invalid("Pilih dialek id, padang, agam, pariaman, atau payakumbuh.", "dialect")
    if not isinstance(theme, str) or theme not in THEMES:
        raise invalid("Pilih tema studio, ocean, emerald, atau editorial.", "theme")
    heading, sections = parse_script(text)
    title = (title.strip() or " ".join(heading.split()) or fallback_title or "Naskah ARKUS")[:100]
    plan = []
    for name, paragraph in sections:
        units = utterances(" ".join(paragraph.split()), 24 if layout == "portrait" else 39)
        groups, current, limit = [], [], 0
        for spoken, cards in units:
            if limit + len(cards) > 8:
                groups.append(current)
                current, limit = [], 0
            current.append((spoken, cards))
            limit += len(cards)
        if current:
            groups.append(current)
        visual = scene_visual(f"{heading} {title}", name, paragraph)
        for group in groups:
            label = " ".join(name.split())[:80] or (title[:80] if not plan else f"Adegan {len(plan) + 1}")
            plan.append((label, group, visual))
    if not plan or len(plan) > 16:
        raise invalid("Naskah menghasilkan terlalu banyak adegan. Batasnya 16 adegan.")
    cues = [spoken for _, items, _ in plan for spoken, _ in items]
    if len(cues) > 56 or sum(len(cue.split()) for cue in cues) > 340:
        raise invalid("Ringkas naskah untuk satu video maksimal 120 detik.")
    warnings = []
    visual_scenes = sum(visual[0] is not None for _, _, visual in plan)
    if not visual_scenes:
        warnings.append("Aset visual yang cocok belum tersedia di pustaka lokal.")
    if voice == "auto":
        voice = "F1" if voice_available() else "none"
        if voice == "none":
            warnings.append("Model suara lokal belum tersedia. Storyboard dibuat dengan caption.")
    elif voice != "none" and not voice_available(voice):
        label = VOICE_LABELS[voice]
        raise ProjectError(f"Preset {label} belum siap di komputer ini. Pilih Tanpa suara atau Otomatis.",
                           "$.voice", "voice_unavailable")
    result = {"voice": voice, "warnings": warnings, "visual_scenes": visual_scenes}
    if voice == "none":
        return {**result, "project": validate(compose(plan, title, layout, None, None, theme))}
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="script-voice-", dir=RUNTIME) as temp:
        output = Path(temp) / "cues"
        output.mkdir()
        if voice.startswith("audio-studio:") or dialect != "id":
            durations = synthesize_audio_studio(cues, voice, dialect, output, progress=progress)
        else:
            durations = synthesize(cues, voice, output, cancel=cancel, progress=progress)
        relative = f"generated-voice/{uuid.uuid4().hex}"
        project = compose(plan, title, layout, durations, relative, theme)
        destination = ASSETS / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        output.rename(destination)
        try:
            validate(project)
        except Exception:
            for clip in destination.glob("cue-*.wav"):
                clip.unlink()
            destination.rmdir()
            raise
    return {**result, "project": project}


def convert_payload(payload, *, cancel=None, progress=None):
    if not isinstance(payload, dict) or payload.keys() - {"text", "docx", "title", "layout", "voice", "theme", "filename", "dialect"}:
        raise invalid("Kirim teks naskah atau file DOCX.")
    if ("text" in payload) == ("docx" in payload):
        raise invalid("Pilih satu sumber naskah.")
    if "docx" in payload:
        try:
            data = base64.b64decode(payload["docx"], validate=True)
        except (ValueError, TypeError) as exc:
            raise invalid("File DOCX tidak dapat dibaca.", "docx") from exc
        text = read_script(data, ".docx")
    else:
        text = payload["text"]
    filename = payload.get("filename", "")
    if not isinstance(filename, str) or len(filename) > 260 or any(
            ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in filename):
        raise invalid("Nama file naskah tidak valid.", "filename")
    fallback = " ".join(Path(filename).stem.split())[:100]
    return convert_script(text, **{key: payload[key] for key in ("title", "layout", "voice", "theme", "dialect") if key in payload},
                          fallback_title=fallback, cancel=cancel, progress=progress)
