"""Unified FastAPI Server for ARKUS Creative Studio."""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import signal
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from audio_studio.config import GENERATED_DIR, MAX_UPLOAD_BYTES
from audio_studio.dsp import OUTPUT_FORMATS
from audio_studio.engines import AudioEngine
from audio_studio.profiles import create_profile
from engine.commons import import_media as commons_import_media
from engine.commons import search as commons_search
from engine.hardware import hardware
from engine.library import MIME, assets as list_library_assets, library_asset, store_media, thumbnail
from engine.project import MAX_ASSET, ProjectError

from . import __version__
from .compiler import ProductionJobManager
from .config import (
    BGM_CATALOG,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DIALECT_CHOICES,
    FORMAT_PRESETS,
    MOOD_PRESETS,
    OUTPUT_DIR,
    PACE_PRESETS,
    SERVER_STATE_FILE,
    SESSIONS_DIR,
    STATIC_DIR,
    ensure_studio_dirs,
    load_ai_settings,
    load_llm_config,
    mask_ai_settings,
    save_ai_settings,
    save_llm_config,
)
from .external_providers import (
    external_audio_voice_entry,
    generate_external_visual,
    synthesize_external_audio,
    test_provider_connection,
)
from .gaps import analyze_missing_materials, generate_mood_visual_card
from .llm import default_plan, detect_llm_status, discuss_with_producer, normalize_plan
from .series import (
    default_series_payload,
    delete_series,
    get_series,
    list_series,
    plan_defaults_from_series,
    save_series,
)

SESSION_ID_RE = re.compile(r"^[a-f0-9]{8,32}$")


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(..., min_length=1, max_length=4000)
    history: list[dict[str, str]] = Field(default_factory=list)
    plan: dict[str, Any] = Field(default_factory=dict)


class PlanRequest(BaseModel):
    plan: dict[str, Any] = Field(default_factory=dict)


class AutoVisualRequest(BaseModel):
    title: str = Field("Visual", max_length=120)
    visual_description: str = Field("", max_length=300)
    mood: str = Field("cinematic")
    format: str = Field("portrait")
    shot_index: int = Field(0, ge=0, le=32)
    source: str = Field("card")  # card | external


class VoicePreviewRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1500)
    voice_id: str = Field("tutur-f1")
    dialect: str = Field("id")
    mood: str = Field("cinematic")


class ProduceRequest(BaseModel):
    plan: dict[str, Any]
    preview: bool = False


class SessionSaveRequest(BaseModel):
    session_id: str | None = None
    history: list[dict[str, str]] = Field(default_factory=list)
    plan: dict[str, Any] = Field(default_factory=dict)


class LLMConfigRequest(BaseModel):
    provider: str = Field("auto")
    base_url: str = Field("http://127.0.0.1:11434/v1")
    api_key: str = Field("")
    model: str = Field("")


class AllSettingsRequest(BaseModel):
    llm: dict[str, Any] = Field(default_factory=dict)
    audio: dict[str, Any] = Field(default_factory=dict)
    video: dict[str, Any] = Field(default_factory=dict)


class TestProviderRequest(BaseModel):
    section: str = Field(..., pattern="^(llm|audio|video)$")
    config: dict[str, Any] = Field(default_factory=dict)


class SeriesSaveRequest(BaseModel):
    series: dict[str, Any] = Field(default_factory=dict)


def _session_path(session_id: str) -> Path:
    if not SESSION_ID_RE.fullmatch(session_id):
        raise HTTPException(status_code=400, detail="ID sesi tidak valid.")
    return SESSIONS_DIR / f"{session_id}.json"


def _save_session_record(session_id: str | None, history: list[dict[str, str]], plan: dict[str, Any]) -> dict[str, Any]:
    sid = session_id if (session_id and SESSION_ID_RE.fullmatch(session_id)) else uuid.uuid4().hex[:16]
    record = {
        "session_id": sid,
        "title": plan.get("title", "Proyek Baru"),
        "updated_at": time.time(),
        "history": history[-40:],
        "plan": plan,
    }
    _session_path(sid).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def _list_sessions() -> list[dict[str, Any]]:
    ensure_studio_dirs()
    rows = []
    for path in sorted(SESSIONS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:25]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append({
                "session_id": data.get("session_id", path.stem),
                "title": data.get("title", "Proyek Video"),
                "shots_count": len(data.get("plan", {}).get("shots", [])),
                "updated_at": data.get("updated_at", path.stat().st_mtime),
            })
        except (OSError, ValueError):
            continue
    return rows


def create_app() -> FastAPI:
    ensure_studio_dirs()
    audio_engine = AudioEngine()
    jobs = ProductionJobManager(audio_engine)
    shutdown_token = secrets.token_hex(16)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        jobs.shutdown()
        audio_engine.shutdown()

    app = FastAPI(
        title="ARKUS Creative Studio",
        version=__version__,
        description="Satu aplikasi terpadu: AI Producer (LLM) + Audio Studio + Video Engine.",
        lifespan=lifespan,
    )
    app.state.audio_engine = audio_engine
    app.state.jobs = jobs
    app.state.shutdown_token = shutdown_token

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|https://studio\.arkus\.cc)$",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def no_cache_static(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index():
        page = STATIC_DIR / "index.html"
        if not page.is_file():
            return HTMLResponse("<h1>ARKUS Creative Studio</h1><p>UI belum tersedia.</p>")
        return HTMLResponse(page.read_text(encoding="utf-8"))

    @app.get("/api/studio/health")
    def health():
        hw = hardware()
        return {
            "ok": True,
            "service": "arkus-creative-studio",
            "version": __version__,
            "video_ready": bool(hw.get("ffmpeg") and hw.get("ffprobe")),
            "audio": audio_engine.capabilities(),
            "llm": detect_llm_status(),
        }

    def _build_bgm_catalog() -> list[dict[str, str]]:
        catalog = list(BGM_CATALOG)
        known = {item["src"] for item in catalog if item["src"]}
        for item in list_library_assets():
            if item["type"] == "audio" and item["src"] not in known:
                catalog.append({
                    "id": item["src"],
                    "label": f"🎵 {item.get('name', 'Musik Unggahan')}",
                    "src": item["src"],
                    "mood": "Musik tema unggahan sendiri",
                })
        return catalog

    @app.get("/api/studio/bootstrap")
    def bootstrap():
        settings = load_ai_settings()
        voices = [v for v in audio_engine.list_voices() if v.get("available")]
        ext_voice = external_audio_voice_entry(settings)
        if ext_voice:
            voices.append(ext_voice)
        return {
            "formats": list(FORMAT_PRESETS.values()),
            "moods": list(MOOD_PRESETS.values()),
            "paces": list(PACE_PRESETS.values()),
            "dialects": DIALECT_CHOICES,
            "bgm_catalog": _build_bgm_catalog(),
            "voices": voices,
            "series": list_series(),
            "default_series": default_series_payload(),
            "llm": detect_llm_status(),
            "external": {
                "audio_enabled": settings["audio"]["provider"] != "local",
                "audio_provider": settings["audio"]["provider"],
                "video_enabled": settings["video"]["provider"] != "local",
                "video_provider": settings["video"]["provider"],
            },
            "sessions": _list_sessions(),
            "default_plan": default_plan(),
        }

    @app.post("/api/studio/chat")
    def chat(req: ChatRequest):
        try:
            res = discuss_with_producer(req.message, req.history, req.plan)
            plan = res["plan"]
            gaps = analyze_missing_materials(plan, audio_engine)
            new_history = [
                *req.history,
                {"role": "user", "content": req.message},
                {"role": "assistant", "content": res["reply"]},
            ]
            session = _save_session_record(req.session_id, new_history, plan)
            return {
                "ok": True,
                "session_id": session["session_id"],
                "reply": res["reply"],
                "plan": plan,
                "gaps": gaps,
                "llm": res["llm"],
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/studio/gaps")
    def check_gaps(req: PlanRequest):
        plan = normalize_plan(req.plan)
        gaps = analyze_missing_materials(plan, audio_engine)
        return {"ok": True, "plan": plan, "gaps": gaps}

    @app.post("/api/studio/auto-visual")
    def auto_visual(req: AutoVisualRequest):
        try:
            if req.source == "external":
                prompt = f"{req.title}. {req.visual_description}".strip(". ")
                asset = generate_external_visual(
                    prompt=prompt,
                    format_id=req.format,
                    shot_index=req.shot_index,
                )
            else:
                asset = generate_mood_visual_card(
                    title=req.title,
                    visual_description=req.visual_description,
                    mood_id=req.mood,
                    format_id=req.format,
                    shot_index=req.shot_index,
                )
            return {
                "ok": True,
                "asset": {
                    **asset,
                    "thumb_url": f"/api/studio/assets/thumbnail?src={asset['src']}",
                },
            }
        except (ProjectError, ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/studio/assets/upload")
    async def upload_asset(file: UploadFile = File(...), tags: str = Form("")):
        data = await file.read(MAX_ASSET + 1)
        if len(data) > MAX_ASSET:
            raise HTTPException(status_code=413, detail="Ukuran file maksimal 128 MiB.")
        try:
            stored = store_media(file.filename or "media.png", io.BytesIO(data), len(data), tags=tags)
            return {
                "ok": True,
                "asset": {
                    **stored,
                    "thumb_url": (
                        f"/api/studio/assets/thumbnail?src={stored['src']}"
                        if stored["type"] != "audio"
                        else ""
                    ),
                },
            }
        except ProjectError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/studio/assets/commons")
    def search_commons(q: str = Query(..., min_length=2, max_length=160), type: str = Query("image")):
        try:
            return {"ok": True, "items": commons_search(q, type)}
        except ProjectError as exc:
            raise HTTPException(status_code=502 if exc.code == "provider_unavailable" else 400, detail=str(exc)) from exc

    @app.post("/api/studio/assets/commons/import")
    def import_commons(payload: dict[str, Any]):
        try:
            stored = commons_import_media(payload)
            return {
                "ok": True,
                "asset": {
                    **stored,
                    "thumb_url": f"/api/studio/assets/thumbnail?src={stored['src']}",
                },
            }
        except ProjectError as exc:
            raise HTTPException(status_code=502 if exc.code == "provider_unavailable" else 400, detail=str(exc)) from exc

    @app.get("/api/studio/assets/thumbnail")
    def get_thumbnail(src: str = Query(...)):
        try:
            item, kind = library_asset(src)
            thumb = thumbnail(item, kind)
            if not thumb or not thumb.is_file():
                raise HTTPException(status_code=404, detail="Thumbnail tidak tersedia.")
            return FileResponse(thumb, media_type="image/jpeg")
        except ProjectError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/studio/assets/preview")
    def get_asset_preview(src: str = Query(...)):
        try:
            item, _kind = library_asset(src)
            mime = MIME.get(item.suffix.lower(), "application/octet-stream")
            return FileResponse(item, media_type=mime)
        except ProjectError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/studio/voice/preview")
    def voice_preview(req: VoicePreviewRequest):
        if req.voice_id in {"none", "voice-clone-needed"}:
            raise HTTPException(status_code=400, detail="Pilih atau rekam suara terlebih dahulu untuk pratinjau.")
        mood = MOOD_PRESETS.get(req.mood, MOOD_PRESETS["cinematic"])
        try:
            if req.voice_id.startswith("external:"):
                clip_id = uuid.uuid4().hex[:12]
                clip_dir = GENERATED_DIR / clip_id
                clip_dir.mkdir(parents=True, exist_ok=True)
                meta = synthesize_external_audio(req.text, clip_dir / "audio.wav")
                (clip_dir / "meta.json").write_text(json.dumps({"format": "wav", **meta}), encoding="utf-8")
                return {
                    "ok": True,
                    "clip_id": clip_id,
                    "duration_sec": meta["duration_sec"],
                    "spoken_text": meta["spoken_text"],
                    "audio_url": f"/api/studio/clips/{clip_id}/audio",
                }
            meta = audio_engine.synthesize_clip({
                "text": req.text,
                "voice_id": req.voice_id,
                "dialect": req.dialect,
                "preset": mood["dsp_preset"],
                "format": "wav",
            })
            return {
                "ok": True,
                "clip_id": meta["clip_id"],
                "duration_sec": meta["duration_sec"],
                "spoken_text": meta["spoken_text"],
                "audio_url": f"/api/studio/clips/{meta['clip_id']}/audio",
            }
        except (ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/studio/clips/{clip_id}/audio")
    def clip_audio(clip_id: str):
        folder = GENERATED_DIR / clip_id
        meta_path = folder / "meta.json"
        if not meta_path.is_file():
            raise HTTPException(status_code=404, detail="Audio tidak ditemukan.")
        fmt = json.loads(meta_path.read_text(encoding="utf-8")).get("format", "wav")
        ext = OUTPUT_FORMATS.get(fmt, OUTPUT_FORMATS["wav"])["ext"]
        audio_path = folder / f"audio{ext}"
        if not audio_path.is_file():
            raise HTTPException(status_code=404, detail="File audio tidak ditemukan.")
        return FileResponse(audio_path, media_type=OUTPUT_FORMATS[fmt]["mime"])

    @app.post("/api/studio/voice/profile")
    async def upload_voice_profile(
        name: str = Form(...),
        reference_text: str = Form(...),
        dialect_hint: str = Form("id"),
        audio: UploadFile = File(...),
    ):
        data = await audio.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Ukuran audio maksimal 64 MiB.")
        slug_base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "suara"
        pid = f"{slug_base}-{uuid.uuid4().hex[:6]}"
        try:
            prof = create_profile(
                profile_id=pid,
                name=name.strip()[:60],
                reference_text=reference_text.strip(),
                audio_bytes=data,
                filename=audio.filename or "recording.webm",
                dialect_hint=dialect_hint,
            )
            return {"ok": True, "profile": prof, "voice_id": f"profile:{prof['id']}"}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/studio/characters/voice-sample")
    async def upload_character_voice_sample(
        name: str = Form(...),
        reference_text: str = Form("Halo semuanya, selamat datang di ARKUS Keluarga Podcast."),
        dialect_hint: str = Form("id"),
        audio: UploadFile = File(...),
    ):
        data = await audio.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Ukuran audio maksimal 64 MiB.")
        slug_base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "tokoh"
        pid = f"{slug_base}-{uuid.uuid4().hex[:6]}"
        try:
            prof = create_profile(
                profile_id=pid,
                name=name.strip()[:60],
                reference_text=reference_text.strip() or "Contoh suara tokoh.",
                audio_bytes=data,
                filename=audio.filename or "sample.webm",
                dialect_hint=dialect_hint,
            )
            wav_bytes = Path(prof["reference_wav"]).read_bytes()
            stored = store_media(
                f"tokoh-{slug_base}.wav",
                io.BytesIO(wav_bytes),
                len(wav_bytes),
                tags=f"tokoh voice {name}",
            )
            return {
                "ok": True,
                "voice_id": f"profile:{prof['id']}",
                "voice_sample_src": stored["src"],
                "profile": prof,
            }
        except (ProjectError, ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/studio/produce", status_code=202)
    def produce_video(req: ProduceRequest):
        plan = normalize_plan(req.plan)
        gaps = analyze_missing_materials(plan, audio_engine)
        if not gaps["ready"]:
            raise HTTPException(status_code=400, detail=gaps["summary"])
        job = jobs.submit(plan, preview=req.preview)
        return {"ok": True, "job": job}

    @app.get("/api/studio/jobs/{job_id}")
    def job_status(job_id: str):
        row = jobs.get(job_id)
        if not row:
            raise HTTPException(status_code=404, detail="Job produksi tidak ditemukan.")
        return {"ok": True, "job": row}

    @app.post("/api/studio/jobs/{job_id}/cancel")
    def job_cancel(job_id: str):
        if not jobs.cancel(job_id):
            raise HTTPException(status_code=404, detail="Job tidak ditemukan atau sudah selesai.")
        return {"ok": True}

    @app.get("/api/studio/jobs/{job_id}/video")
    def job_video(job_id: str, download: int = Query(0)):
        row = jobs.get(job_id)
        if not row or row.get("status") != "completed":
            raise HTTPException(status_code=404, detail="Video belum tersedia.")
        video_path = OUTPUT_DIR / f"{job_id}.mp4"
        if not video_path.is_file():
            raise HTTPException(status_code=404, detail="File video tidak ditemukan.")
        safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "-", row.get("title", "video")).strip("-") or "arkus-video"
        headers = {"Content-Disposition": f'attachment; filename="{safe_title}.mp4"'} if download else None
        return FileResponse(video_path, media_type="video/mp4", headers=headers)

    @app.get("/api/studio/sessions")
    def sessions_list():
        return {"ok": True, "sessions": _list_sessions()}

    @app.get("/api/studio/sessions/{session_id}")
    def session_load(session_id: str):
        path = _session_path(session_id)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Proyek tidak ditemukan.")
        data = json.loads(path.read_text(encoding="utf-8"))
        plan = normalize_plan(data.get("plan"))
        gaps = analyze_missing_materials(plan, audio_engine)
        return {"ok": True, "session": {**data, "plan": plan}, "gaps": gaps}

    @app.post("/api/studio/sessions")
    def session_save(req: SessionSaveRequest):
        plan = normalize_plan(req.plan)
        saved = _save_session_record(req.session_id, req.history, plan)
        return {"ok": True, "session": saved}

    @app.delete("/api/studio/sessions/{session_id}")
    def session_delete(session_id: str):
        path = _session_path(session_id)
        if path.is_file():
            path.unlink()
        return {"ok": True}

    @app.get("/api/studio/series")
    def api_list_series():
        return {"ok": True, "series": list_series(), "default_series": default_series_payload()}

    @app.get("/api/studio/series/{series_id}")
    def api_get_series(series_id: str):
        item = get_series(series_id)
        if not item:
            raise HTTPException(status_code=404, detail="Serial projek tidak ditemukan.")
        return {"ok": True, "series": item, "plan_defaults": plan_defaults_from_series(item)}

    @app.post("/api/studio/series")
    def api_save_series(req: SeriesSaveRequest):
        try:
            saved = save_series(req.series)
            return {"ok": True, "series": saved, "plan_defaults": plan_defaults_from_series(saved)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/studio/series/{series_id}")
    def api_delete_series(series_id: str):
        try:
            if not delete_series(series_id):
                raise HTTPException(status_code=404, detail="Serial projek tidak ditemukan.")
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/studio/settings")
    def get_all_settings():
        settings = load_ai_settings()
        return {
            "ok": True,
            "settings": mask_ai_settings(settings),
            "llm_status": detect_llm_status(settings["llm"]),
        }

    @app.post("/api/studio/settings")
    def update_all_settings(req: AllSettingsRequest):
        saved = save_ai_settings(req.model_dump())
        return {
            "ok": True,
            "settings": mask_ai_settings(saved),
            "llm_status": detect_llm_status(saved["llm"]),
        }

    @app.post("/api/studio/settings/test")
    def test_settings_conn(req: TestProviderRequest):
        return test_provider_connection(req.section, req.config)

    @app.get("/api/studio/llm-config")
    def get_llm_cfg():
        cfg = load_llm_config()
        return {
            "ok": True,
            "config": {**cfg, "has_api_key": bool(cfg.get("api_key")), "api_key": ""},
            "status": detect_llm_status(cfg),
        }

    @app.post("/api/studio/llm-config")
    def set_llm_cfg(req: LLMConfigRequest):
        patch = req.model_dump()
        if not patch.get("api_key"):
            patch.pop("api_key", None)
        saved = save_llm_config(patch)
        return {"ok": True, "config": saved, "status": detect_llm_status()}

    @app.post("/api/studio/admin/shutdown")
    def api_shutdown(token: str = Query("")):
        if token != app.state.shutdown_token:
            raise HTTPException(status_code=403, detail="Token tidak valid.")

        def _stop():
            time.sleep(0.25)
            os.kill(os.getpid(), signal.SIGTERM)

        threading.Thread(target=_stop, daemon=True).start()
        return {"ok": True}

    return app


def serve_local(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST) -> None:
    ensure_studio_dirs()
    app = create_app()
    SERVER_STATE_FILE.write_text(
        json.dumps({"host": host, "port": port, "pid": os.getpid(), "token": app.state.shutdown_token}),
        encoding="utf-8",
    )
    print(f"ARKUS Studio aktif di http://{host}:{port}", flush=True)
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        SERVER_STATE_FILE.unlink(missing_ok=True)


def stop_local() -> dict[str, Any]:
    if not SERVER_STATE_FILE.is_file():
        return {"stopped": False, "detail": "ARKUS Creative Studio tidak sedang berjalan."}
    state = json.loads(SERVER_STATE_FILE.read_text(encoding="utf-8"))
    opener = build_opener(ProxyHandler({}))
    url = f"http://{state['host']}:{state['port']}/api/studio/admin/shutdown?token={state['token']}"
    try:
        with opener.open(Request(url, method="POST"), timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except URLError:
        SERVER_STATE_FILE.unlink(missing_ok=True)
        return {"stopped": False, "detail": "Server sudah tidak merespons."}
