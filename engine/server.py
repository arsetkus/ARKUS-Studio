import hmac
import json
import logging
import os
import queue
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .hardware import hardware
from .library import MIME, assets, delete_library_asset, library_asset, store_media, thumbnail
from .project import ASSETS, MAX_ASSET, MAX_JSON, ProjectError, ROOT, asset_index, decode, summary, templates, validate
from .render import RUNTIME, render, render_frame

PORT = 8765
JOBS = ROOT / "output" / "jobs"
PROJECTS = ROOT / "projects"
REGISTRY = RUNTIME / "server.json"
DASHBOARD = ROOT / "dashboard"
MAX_JOBS = 32
MAX_STORED_JOBS = 40
ACTIVE = {"queued", "rendering", "processing"}
ROUTE = re.compile(r"/api/jobs/([a-f0-9]{32})(/output|/cancel)?\Z")
PROJECT_ROUTE = re.compile(r"/api/projects/([a-f0-9]{32})\Z")
SCRIPT_JOB_ROUTE = re.compile(r"/api/script/jobs/([a-f0-9]{32})(/cancel)?\Z")
LOG = logging.getLogger("arkus")


def safe_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def cleanup_workspace():
    """Prune stale temp Chrome profiles, old terminal jobs, and orphaned voice folders."""
    now = time.time()
    # 1. Stale Chrome test profiles (> 1 hour)
    for folder in RUNTIME.glob("chrome-*"):
        try:
            if folder.is_dir() and now - folder.stat().st_mtime > 3600:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass

    # 2. Old terminal jobs beyond MAX_STORED_JOBS
    if JOBS.is_dir():
        job_dirs = sorted(
            (p for p in JOBS.iterdir() if p.is_dir() and (p / "job.json").is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in job_dirs[MAX_STORED_JOBS:]:
            try:
                meta = json.loads((old / "job.json").read_text(encoding="utf-8"))
                if meta.get("status") not in ACTIVE:
                    shutil.rmtree(old, ignore_errors=True)
            except (OSError, ValueError):
                pass

    # 3. Unreferenced generated-voice folders (> 24 hours)
    voice_root = ASSETS / "generated-voice"
    if voice_root.is_dir():
        referenced = set()
        for folder in (ROOT / "demos", PROJECTS):
            if folder.is_dir():
                for jf in folder.glob("*.json"):
                    try:
                        text = jf.read_text(encoding="utf-8")
                        for match in re.findall(r"generated-voice/([a-f0-9]{32})", text):
                            referenced.add(match)
                    except OSError:
                        pass
        if JOBS.is_dir():
            for pj in JOBS.glob("*/project.json"):
                try:
                    text = pj.read_text(encoding="utf-8")
                    for match in re.findall(r"generated-voice/([a-f0-9]{32})", text):
                        referenced.add(match)
                except OSError:
                    pass
        for vdir in voice_root.iterdir():
            try:
                if vdir.is_dir() and vdir.name not in referenced and now - vdir.stat().st_mtime > 86400:
                    shutil.rmtree(vdir, ignore_errors=True)
            except OSError:
                pass


class EventBus:
    def __init__(self):
        self.lock = threading.Lock()
        self.subscribers = set()

    def subscribe(self):
        q = queue.Queue(maxsize=64)
        with self.lock:
            self.subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subscribers.discard(q)

    def publish(self, event_name, payload):
        message = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        with self.lock:
            dead = []
            for q in self.subscribers:
                try:
                    q.put_nowait(message)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self.subscribers.discard(q)


class JobQueue:
    def __init__(self, bus=None):
        self.rows = {}
        self.cancellations = {}
        self.lock = threading.Lock()
        self.pending = queue.Queue(maxsize=MAX_JOBS)
        self.bus = bus
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.closing = False
        cleanup_workspace()
        for path in sorted(JOBS.glob("*/job.json"), key=lambda item: item.stat().st_mtime)[-100:]:
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
                if row["status"] in ACTIVE:
                    row.update(status="cancelled", error={"code": "server_restarted", "message": "Server dihentikan"})
                    safe_write(path, row)
                self.rows[path.parent.name] = row
            except (OSError, ValueError, KeyError):
                LOG.exception("Riwayat job tidak terbaca di %s", path.name)
        self.worker.start()

    def list(self):
        with self.lock:
            return list(reversed(self.rows.values()))[:100]

    def read(self, key):
        with self.lock:
            return self.rows.get(key, {}).copy()

    def delete(self, key):
        with self.lock:
            state = self.rows.get(key)
            if not state:
                return False, "not_found"
            if state["status"] in ACTIVE:
                return False, "active_job"
            self.rows.pop(key, None)
        folder = JOBS / key
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        if self.bus:
            self.bus.publish("job_deleted", {"id": key})
        return True, None

    def add(self, project, preview):
        with self.lock:
            if self.closing or self.pending.full():
                raise ProjectError("Antrean penuh atau server sedang berhenti", code="queue_full")
            key = uuid.uuid4().hex
            row = {"id": key, "name": project["project"], "created": time.time(), "status": "queued",
                   "progress": 0, "preview": preview}
            folder = JOBS / key
            safe_write(folder / "project.json", project)
            safe_write(folder / "job.json", row)
            self.rows[key] = row
            self.cancellations[key] = threading.Event()
            self.pending.put_nowait((key, project, preview))
        if self.bus:
            self.bus.publish("job", row)
        return row

    def update(self, key, persist=True, **changes):
        with self.lock:
            if key not in self.rows:
                return
            record = {**self.rows[key], **changes}
            self.rows[key] = record
            if persist:
                safe_write(JOBS / key / "job.json", record)
        if self.bus:
            self.bus.publish("job", record)

    def cancel(self, key):
        with self.lock:
            state = self.rows.get(key)
            if state and state["status"] in ACTIVE:
                self.cancellations[key].set()
                return True
            return False

    def work(self):
        while True:
            job = self.pending.get()
            if job is None:
                return
            key, project, preview = job
            event = self.cancellations[key]
            last_persisted = -10
            try:
                self.update(key, status="rendering")

                def on_progress(done, total):
                    nonlocal last_persisted
                    pct = min(99, done * 100 // max(1, total))
                    persist_now = pct - last_persisted >= 15
                    if persist_now:
                        last_persisted = pct
                    self.update(key, persist=persist_now, progress=pct)

                stats = render(project, JOBS / key / "video.mp4", preview=preview, cancel=event,
                               progress=on_progress)
                self.update(key, status="completed", progress=100, seconds=stats["seconds"], bytes=stats["bytes"],
                            backend=stats.get("backend", "ffmpeg-cpu"), encoder=stats.get("encoder", "software"))
                LOG.info("Render selesai %s dalam %.3fs", key, stats["seconds"])
            except (ProjectError, OSError, ValueError) as exc:
                failure = "cancelled" if event.is_set() else "failed"
                error = exc.as_dict() if isinstance(exc, ProjectError) else {
                    "code": "operation_failed", "message": "Operasi render gagal"}
                self.update(key, status=failure, error=error)
                LOG.warning("Render %s %s %s", key, failure, str(exc))
            finally:
                with self.lock:
                    self.cancellations.pop(key, None)
                cleanup_workspace()
                self.pending.task_done()

    def close(self):
        with self.lock:
            self.closing = True
            for event in self.cancellations.values():
                event.set()
        self.pending.put(None)
        self.worker.join(8)


class ScriptJobQueue:
    """Async background worker for script import + local TTS synthesis."""

    def __init__(self, bus=None):
        self.rows = {}
        self.cancellations = {}
        self.lock = threading.Lock()
        self.pending = queue.Queue(maxsize=16)
        self.bus = bus
        self.closing = False
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.worker.start()

    def add(self, payload):
        with self.lock:
            if self.closing or self.pending.full():
                raise ProjectError("Antrean impor naskah penuh.", code="queue_full")
            key = uuid.uuid4().hex
            row = {"id": key, "status": "queued", "progress": 0, "stage": "Menunggu antrean"}
            self.rows[key] = row
            self.cancellations[key] = threading.Event()
            self.pending.put_nowait((key, payload))
        if self.bus:
            self.bus.publish("script_job", row)
        return row

    def read(self, key):
        with self.lock:
            return self.rows.get(key, {}).copy()

    def cancel(self, key):
        with self.lock:
            state = self.rows.get(key)
            if state and state["status"] in ACTIVE:
                self.cancellations[key].set()
                return True
            return False

    def _update(self, key, **changes):
        with self.lock:
            if key not in self.rows:
                return
            row = {**self.rows[key], **changes}
            self.rows[key] = row
        if self.bus:
            self.bus.publish("script_job", row)

    def work(self):
        from .script_import import convert_payload
        while True:
            item = self.pending.get()
            if item is None:
                return
            key, payload = item
            cancel = self.cancellations[key]
            try:
                self._update(key, status="processing", progress=10, stage="Menyiapkan naskah & narasi…")
                result = convert_payload(
                    payload,
                    cancel=cancel,
                    progress=lambda done, total, stage: self._update(
                        key, progress=min(98, 10 + done * 88 // max(1, total)), stage=stage
                    ),
                )
                self._update(key, status="completed", progress=100, stage="Selesai", result=result)
            except (ProjectError, OSError, ValueError) as exc:
                failure = "cancelled" if cancel.is_set() else "failed"
                error = exc.as_dict() if isinstance(exc, ProjectError) else {
                    "code": "operation_failed", "message": str(exc)}
                self._update(key, status=failure, error=error)
            finally:
                with self.lock:
                    self.cancellations.pop(key, None)
                    if len(self.rows) > 32:
                        oldest = list(self.rows.keys())[0]
                        if self.rows[oldest]["status"] not in ACTIVE:
                            self.rows.pop(oldest, None)
                self.pending.task_done()

    def close(self):
        with self.lock:
            self.closing = True
            for ev in self.cancellations.values():
                ev.set()
        self.pending.put(None)
        self.worker.join(5)


def capabilities():
    from .script_import import VOICE_PRESETS, voice_available
    from .native_adapter import resolve_native_binary
    hw = hardware()
    native_bin = resolve_native_binary()
    custom_fonts = [row["src"] for row in asset_index() if row["type"] == "font"]
    return {
        "voices": {voice: (True if voice == "none" else voice_available(voice)) for voice in VOICE_PRESETS},
        "backends": {
            "ffmpeg-cpu": bool(hw["ffmpeg"]),
            "fframes-cpu": bool(native_bin),
            "fframes-gpu": bool(native_bin and hw.get("gpu")),
        },
        "encoders": {
            "software": bool(hw["ffmpeg"]),
            "qsv": bool(hw["h264_qsv"]["available"]),
            "hevc_qsv": bool(hw["hevc_qsv"]["available"]),
        },
        "fonts": ["regular", "bold", "light", "mono", *custom_fonts],
    }


def list_projects():
    if not PROJECTS.is_dir():
        return []
    rows = []
    for path in sorted(PROJECTS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if not re.fullmatch(r"[a-f0-9]{32}\.json", path.name):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append({
                "id": path.stem,
                "project": data.get("project", path.stem),
                "description": data.get("description", ""),
                "scenes": len(data.get("scenes", [])),
                "duration": data.get("duration") or sum(s.get("duration", 0) for s in data.get("scenes", [])),
                "resolution": data.get("resolution", {}),
                "fps": data.get("fps", 30),
                "modified": path.stat().st_mtime,
            })
        except (OSError, ValueError):
            continue
    return rows


class Handler(BaseHTTPRequestHandler):
    server_version = "ARKUS/1"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, fmt, *args):
        return

    def headers_for(self, code, kind, count, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        if count is not None:
            self.send_header("Content-Length", str(count))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "img-src 'self' blob: https://upload.wikimedia.org https://thumb.wikimedia.org; "
            "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
        )
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.headers_for(code, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def error(self, code, identifier, message, location="$"):
        self.json({"ok": False, "error": {"code": identifier, "message": message, "location": location}}, code)

    def trusted(self):
        port = self.server.server_port
        host = self.headers.get("Host", "")
        configured = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return host in configured and (origin is None or origin == "http://" + host)

    def file(self, path, mime, download=None, ranges=False):
        if not path.is_file():
            return self.error(404, "not_found", "File tidak tersedia")
        with path.open("rb") as stream:
            size = path.stat().st_size
            start, end, code = 0, size - 1, 200
            extra = {"Accept-Ranges": "bytes"} if ranges else {}
            if download:
                extra["Content-Disposition"] = f'attachment; filename="{download}"'
            clause = self.headers.get("Range") if ranges else None
            if clause:
                match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", clause)
                valid = match and any(match.groups())
                if valid:
                    lower, upper = match.groups()
                    if lower:
                        start = int(lower)
                        end = min(end, int(upper)) if upper else end
                    else:
                        start = max(0, size - int(upper))
                    valid = start <= end
                if not valid:
                    self.headers_for(416, mime, 0, {"Content-Range": f"bytes */{size}"})
                    return
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
                code = 206
            remaining = end - start + 1
            self.headers_for(code, mime, remaining, extra)
            stream.seek(start)
            while remaining > 0:
                chunk = stream.read(min(128 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def read_json(self):
        length = self.headers.get("Content-Length", "")
        if self.headers.get_content_type() != "application/json":
            raise ProjectError("Content-Type harus application/json", code="invalid_content_type")
        if not re.fullmatch(r"[0-9]{1,8}", length) or int(length) > MAX_JSON:
            raise ProjectError("Content-Length tidak valid atau melebihi 512 KiB", code="invalid_size")
        return decode(self.rfile.read(int(length)))

    def stream_events(self):
        self.connection.settimeout(None)
        self.headers_for(200, "text/event-stream; charset=utf-8", None, {"X-Accel-Buffering": "no"})
        sub = self.server.bus.subscribe()
        try:
            self.wfile.write(b"event: connected\ndata: {}\n\n")
            self.wfile.flush()
            while not getattr(self.server, "stopping", False):
                try:
                    msg = sub.get(timeout=12)
                    self.wfile.write(msg)
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.bus.unsubscribe(sub)

    def get(self, path, query):
        static = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                  "/style.css": ("style.css", "text/css")}
        if path in static:
            name, mime = static[path]
            return self.file(DASHBOARD / name, mime + "; charset=utf-8")
        if path == "/art/orbit":
            return self.file(ROOT / "assets" / "art" / "orbit.jpg", "image/jpeg")
        art = re.fullmatch(r"/art/(0[1-6]-[a-z-]+)", path)
        if art:
            return self.file(ROOT / "screenshots" / "frames" / f"{art.group(1)}.png", "image/png")
        if path == "/api/health":
            return self.json({"ok": True, "service": "arkus-video", "backend": "ffmpeg-cpu"})
        if path == "/api/capabilities":
            return self.json(capabilities())
        if path == "/api/events":
            return self.stream_events()
        if path == "/api/templates":
            return self.json(templates())
        if path == "/api/projects":
            return self.json(list_projects())
        proj_match = PROJECT_ROUTE.fullmatch(path)
        if proj_match:
            target = PROJECTS / f"{proj_match.group(1)}.json"
            if not target.is_file():
                return self.error(404, "not_found", "Proyek tidak ditemukan")
            return self.file(target, "application/json; charset=utf-8")
        if path == "/api/hardware":
            return self.json(hardware())
        if path == "/api/assets":
            return self.json(assets())
        if path in {"/api/assets/thumbnail", "/api/assets/preview"}:
            fields = parse_qs(query)
            item, kind = library_asset(fields.get("src", [""])[0])
            if path.endswith("/preview"):
                return self.file(item, MIME[item.suffix.lower()], ranges=True)
            preview = thumbnail(item, kind)
            if preview is None:
                return self.error(404, "not_found", "Thumbnail belum tersedia")
            return self.file(preview, "image/jpeg")
        if path == "/api/assets/commons":
            from .commons import search
            fields = parse_qs(query)
            return self.json(search(fields.get("q", [""])[0], fields.get("type", ["image"])[0]))
        if path == "/api/jobs":
            return self.json(self.server.jobs.list())
        script_match = SCRIPT_JOB_ROUTE.fullmatch(path)
        if script_match and script_match.group(2) is None:
            row = self.server.script_jobs.read(script_match.group(1))
            if row:
                return self.json(row)
            return self.error(404, "not_found", "Job impor naskah tidak ditemukan")
        if path == "/api/benchmark":
            return self.file(ROOT / "benchmarks" / "results.json", "application/json")
        if path == "/api/benchmark/native":
            return self.file(ROOT / "benchmarks" / "native-results.json", "application/json")
        if path == "/api/openapi.json":
            return self.file(ROOT / "api" / "openapi.json", "application/json")
        if path == "/api/project.schema.json":
            return self.file(ROOT / "engine" / "project.schema.json", "application/json")
        match = ROUTE.fullmatch(path)
        if match:
            key, action = match.groups()
            row = self.server.jobs.read(key)
            if row and action is None:
                return self.json(row)
            if row.get("status") == "completed" and action == "/output":
                fields = parse_qs(query)
                dl = f"arkus-{key}.mp4" if fields.get("download", [""])[0] == "1" else None
                self.connection.settimeout(120)
                return self.file(JOBS / key / "video.mp4", "video/mp4", download=dl, ranges=True)
        return self.error(404, "not_found", "Endpoint atau output tidak tersedia")

    def post(self, path, query):
        if path == "/api/shutdown":
            if not hmac.compare_digest(self.headers.get("X-ARKUS-Token", ""), self.server.token):
                return self.error(403, "forbidden", "Token shutdown tidak cocok")
            self.server.stopping = True
            self.json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        match = ROUTE.fullmatch(path)
        if match and match.group(2) == "/cancel":
            if not self.server.jobs.cancel(match.group(1)):
                return self.error(409, "inactive_job", "Job tidak aktif atau ID tidak tersedia")
            return self.json({"ok": True, "status": "cancellation_requested"}, 202)
        script_match = SCRIPT_JOB_ROUTE.fullmatch(path)
        if script_match and script_match.group(2) == "/cancel":
            if not self.server.script_jobs.cancel(script_match.group(1)):
                return self.error(409, "inactive_job", "Job impor naskah tidak aktif")
            return self.json({"ok": True, "status": "cancellation_requested"}, 202)
        if path == "/api/script/jobs":
            payload = self.read_json()
            row = self.server.script_jobs.add(payload)
            return self.json(row, 202)
        if path == "/api/script/import":
            payload = self.read_json()
            self.connection.settimeout(600)
            from .script_import import convert_payload
            return self.json({"ok": True, "result": convert_payload(payload)})
        if path == "/api/preview/frame":
            payload = self.read_json()
            self.connection.settimeout(45)
            fields = parse_qs(query)
            if isinstance(payload, dict) and "project" in payload and "scenes" not in payload:
                project_data = payload["project"]
                ts = float(payload.get("timestamp", fields.get("t", ["0"])[0]))
            else:
                project_data = payload
                ts = float(fields.get("t", ["0"])[0])
            RUNTIME.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="api-frame-", dir=RUNTIME) as tmp:
                out_png = Path(tmp) / "preview.png"
                render_frame(project_data, ts, out_png, max_size=960)
                return self.file(out_png, "image/png")
        if path == "/api/assets/upload":
            if self.headers.get_content_type() != "application/octet-stream":
                raise ProjectError("Kirim isi file media sebagai application/octet-stream.", code="invalid_content_type")
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"[0-9]{1,9}", size) or not 0 < int(size) <= MAX_ASSET:
                raise ProjectError("Ukuran unggahan maksimal 128 MiB.", "$.file", "invalid_size")
            self.connection.settimeout(120)
            fields = parse_qs(query)
            return self.json(store_media(fields.get("filename", [""])[0], self.rfile, int(size),
                                         tags=fields.get("tags", [""])[0]), 201)
        if path == "/api/assets/commons/import":
            self.connection.settimeout(60)
            from .commons import import_media
            return self.json(import_media(self.read_json()), 201)
        if path not in {"/api/projects", "/api/validate", "/api/render"}:
            return self.error(404, "not_found", "Endpoint tidak tersedia")
        project = validate(self.read_json())
        if path == "/api/validate":
            return self.json({"ok": True, "result": summary(project)})
        if path == "/api/projects":
            key = uuid.uuid4().hex
            safe_write(PROJECTS / f"{key}.json", project)
            return self.json({"ok": True, "id": key, "result": summary(project)}, 201)
        if query not in {"", "preview=1"}:
            raise ProjectError("Parameter render tidak dikenali")
        return self.json(self.server.jobs.add(project, query == "preview=1"), 202)

    def delete(self, path, query):
        proj_match = PROJECT_ROUTE.fullmatch(path)
        if proj_match:
            target = PROJECTS / f"{proj_match.group(1)}.json"
            if not target.is_file():
                return self.error(404, "not_found", "Proyek tidak ditemukan")
            target.unlink()
            return self.json({"ok": True, "deleted": proj_match.group(1)})
        job_match = ROUTE.fullmatch(path)
        if job_match and job_match.group(2) is None:
            ok, reason = self.server.jobs.delete(job_match.group(1))
            if not ok:
                if reason == "active_job":
                    return self.error(409, "active_job", "Job sedang berjalan. Batalkan terlebih dahulu.")
                return self.error(404, "not_found", "Job tidak ditemukan")
            return self.json({"ok": True, "deleted": job_match.group(1)})
        if path == "/api/assets":
            fields = parse_qs(query)
            src = fields.get("src", [""])[0]
            return self.json({"ok": True, **delete_library_asset(src)})
        return self.error(404, "not_found", "Endpoint tidak tersedia")

    def dispatch(self, method):
        if not self.trusted():
            return self.error(403, "untrusted_origin", "Hanya origin localhost yang diterima")
        parsed = urlsplit(self.path)
        try:
            return method(parsed.path, parsed.query)
        except ProjectError as exc:
            status = {"invalid_size": 413, "invalid_content_type": 415, "queue_full": 429, "provider_unavailable": 502,
                      "voice_busy": 429, "voice_failed": 503, "voice_unavailable": 503, "cancelled": 409}
            return self.json({"ok": False, "error": exc.as_dict()}, status.get(exc.code, 422))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            return
        except (OSError, ValueError):
            LOG.exception("Permintaan lokal gagal")
            return self.error(500, "internal_error", "Permintaan lokal gagal")

    def do_GET(self):
        self.dispatch(self.get)

    def do_POST(self):
        self.dispatch(self.post)

    def do_DELETE(self):
        self.dispatch(self.delete)


class ExclusiveHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve_local(port=PORT):
    if not 1024 <= port <= 65535:
        raise ProjectError("Port harus 1024 sampai 65535")
    folder = ROOT / "logs"
    folder.mkdir(exist_ok=True)
    from logging.handlers import RotatingFileHandler
    if not LOG.handlers:
        log_handler = RotatingFileHandler(folder / "arkus.log", maxBytes=1024 * 1024, backupCount=2, encoding="utf-8")
        log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        LOG.addHandler(log_handler)
        LOG.setLevel(logging.INFO)
    check_ports = [port]
    if REGISTRY.exists():
        try:
            info = json.loads(REGISTRY.read_text(encoding="utf-8"))
            check_ports.insert(0, int(info["port"]))
        except (OSError, KeyError, ValueError):
            pass
    for active_port in dict.fromkeys(check_ports):
        try:
            url = f"http://127.0.0.1:{active_port}/api/health"
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=.8) as response:
                if json.load(response).get("service") == "arkus-video":
                    raise ProjectError(f"Server ARKUS sudah aktif di port {active_port}. Jalankan .\\stop.bat terlebih dahulu.")
        except (OSError, KeyError, ValueError) as exc:
            if isinstance(exc, ProjectError):
                raise
    try:
        server_ctx = ExclusiveHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        raise ProjectError(f"Port {port} sudah dipakai oleh proses lain.") from exc
    with server_ctx as server:
        token = secrets.token_hex(32)
        server.token = token
        server.stopping = False
        server.bus = EventBus()
        server.jobs = JobQueue(server.bus)
        server.script_jobs = ScriptJobQueue(server.bus)
        safe_write(REGISTRY, {"port": port, "token": token})
        print(json.dumps({"ok": True, "url": f"http://127.0.0.1:{port}"}), flush=True)
        try:
            server.serve_forever(.3)
        finally:
            server.stopping = True
            server.script_jobs.close()
            server.jobs.close()
            if REGISTRY.exists() and json.loads(REGISTRY.read_text())["token"] == token:
                REGISTRY.unlink()


def stop_local():
    if not REGISTRY.is_file():
        return {"status": "already_stopped"}
    state = json.loads(REGISTRY.read_text(encoding="utf-8"))
    request = urllib.request.Request(f"http://127.0.0.1:{int(state['port'])}/api/shutdown",
                                     data=b"", method="POST", headers={"X-ARKUS-Token": state["token"]})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=5) as response:
        return json.load(response)
