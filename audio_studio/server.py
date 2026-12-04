"""FastAPI REST API & static Web UI server for ARKUS Audio Studio."""
from __future__ import annotations

import json
import os
import secrets
import signal
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    GENERATED_DIR,
    JOBS_DIR,
    MAX_UPLOAD_BYTES,
    SERVER_STATE_FILE,
    STUDIO_DIR,
    WORKSHOP_DIR,
    ensure_dirs,
)
from .dsp import DSP_PRESETS, OUTPUT_FORMATS
from .engines import AudioEngine, BatchJobQueue
from .minang import MINANG_DIALECTS, MINANG_MODES, analyze_minang
from .models import delete_custom_model, dissect_tutur_v1, import_custom_model, list_custom_models
from .profiles import create_profile, delete_profile, list_profiles
from .workshop import TRAINING_PROMPTS_ID_MINANG, build_training_bundle

STATIC_DIR = STUDIO_DIR / "static"


class MinangPreviewRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=12000)
    dialect: str = Field("padang", description="padang | agam | pariaman | payakumbuh")
    mode: str = Field("auto", description="auto | translate | phonetic | id")


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=12000)
    voice_id: str = Field("tutur-f1")
    dialect: str = Field("id", description="id | padang | agam | pariaman | payakumbuh")
    dialect_mode: str = Field("auto", description="auto | translate | phonetic | id")
    speed: float = Field(1.0, ge=0.6, le=1.6)
    pitch_semitones: float = Field(0.0, ge=-10.0, le=10.0)
    noise_scale: float = Field(0.667, ge=0.1, le=1.2)
    noise_w: float = Field(0.8, ge=0.1, le=1.4)
    preset: str = Field("natural", description="natural | podcast | broadcast | crisp | deep")
    loudness_lufs: float = Field(-18.0, ge=-24.0, le=-12.0)
    format: str = Field("wav", description="wav | mp3 | m4a | ogg")


class BatchRequest(BaseModel):
    cues: list[Any] | None = None
    script: str | None = None
    voice_id: str = Field("tutur-f1")
    dialect: str = Field("id")
    dialect_mode: str = Field("auto")
    gap_seconds: float = Field(0.35, ge=0.0, le=3.0)
    speed: float = Field(1.0, ge=0.6, le=1.6)
    pitch_semitones: float = Field(0.0, ge=-10.0, le=10.0)
    preset: str = Field("natural")


class WorkshopBundleRequest(BaseModel):
    voice_name: str = Field("suara-saya", min_length=2, max_length=40)
    source_voice_id: str = Field(..., description="Voice profile ID (e.g. profile:andi or arset)")
    use_minang_prompts: bool = True
    max_prompts: int = Field(6, ge=1, le=12)


def create_app() -> FastAPI:
    ensure_dirs()
    engine = AudioEngine()
    jobs = BatchJobQueue(engine)
    shutdown_token = secrets.token_hex(16)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        engine.shutdown()

    app = FastAPI(
        title="ARKUS Audio Studio API",
        version=__version__,
        description=(
            "Modular local Audio Studio untuk integrasi multi-aplikasi video generator: "
            "Tutur ONNX, Voice Cloning (Suara Saya / Audio8), Custom Piper Models, dan Dialek Bahasa Minang."
        ),
        openapi_url="/api/v1/openapi.json",
        docs_url="/docs",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.jobs = jobs
    app.state.shutdown_token = shutdown_token

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index():
        page = STATIC_DIR / "index.html"
        if not page.is_file():
            return HTMLResponse("<h1>ARKUS Audio Studio</h1><p>UI static belum tersedia.</p>")
        return HTMLResponse(page.read_text(encoding="utf-8"))

    @app.get("/api/v1/health")
    def health():
        return {"ok": True, "service": "arkus-audio-studio", "version": __version__, "host": DEFAULT_HOST}

    @app.get("/api/v1/capabilities")
    def capabilities():
        return {
            **engine.capabilities(),
            "minang_dialects": MINANG_DIALECTS,
            "minang_modes": MINANG_MODES,
            "dsp_presets": {k: v["label"] for k, v in DSP_PRESETS.items()},
            "training_prompts": [{"id": pid, "text": txt} for pid, txt in TRAINING_PROMPTS_ID_MINANG],
        }

    @app.get("/api/v1/voices")
    def voices():
        return {"voices": engine.list_voices()}

    @app.post("/api/v1/dialect/minang")
    def preview_minang(req: MinangPreviewRequest):
        return analyze_minang(req.text, dialect=req.dialect, mode=req.mode).to_dict()

    @app.post("/api/v1/tts")
    def synthesize_tts(req: TTSRequest):
        try:
            meta = engine.synthesize_clip(req.model_dump())
            return meta
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/v1/clips/{clip_id}/meta")
    def clip_meta(clip_id: str):
        path = GENERATED_DIR / clip_id / "meta.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Clip tidak ditemukan.")
        return json.loads(path.read_text(encoding="utf-8"))

    @app.get("/api/v1/clips/{clip_id}/audio")
    def clip_audio(clip_id: str, download: int = Query(0)):
        folder = GENERATED_DIR / clip_id
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail="Clip tidak ditemukan.")
        meta_path = folder / "meta.json"
        fmt = "wav"
        if meta_path.is_file():
            fmt = json.loads(meta_path.read_text(encoding="utf-8")).get("format", "wav")
        ext = OUTPUT_FORMATS.get(fmt, OUTPUT_FORMATS["wav"])["ext"]
        audio_path = folder / f"audio{ext}"
        if not audio_path.is_file():
            raise HTTPException(status_code=404, detail="File audio tidak ditemukan.")
        headers = {"Content-Disposition": f'attachment; filename="{clip_id}{ext}"'} if download else None
        return FileResponse(audio_path, media_type=OUTPUT_FORMATS[fmt]["mime"], headers=headers)

    @app.post("/api/v1/tts/batch", status_code=202)
    def submit_batch(req: BatchRequest):
        try:
            return jobs.submit(req.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/jobs")
    def list_jobs():
        return {"jobs": jobs.list_jobs()}

    @app.get("/api/v1/jobs/{job_id}")
    def get_job(job_id: str):
        row = jobs.get(job_id)
        if not row:
            raise HTTPException(status_code=404, detail="Job tidak ditemukan.")
        return row

    @app.post("/api/v1/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        if not jobs.cancel(job_id):
            raise HTTPException(status_code=404, detail="Job tidak dapat dibatalkan.")
        return {"ok": True, "job_id": job_id}

    @app.get("/api/v1/jobs/{job_id}/cues/{index}")
    def get_job_cue(job_id: str, index: int):
        path = JOBS_DIR / job_id / "cues" / f"cue-{index:03}.wav"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Cue audio tidak ditemukan.")
        return FileResponse(path, media_type="audio/wav")

    @app.get("/api/v1/jobs/{job_id}/stitched")
    def get_job_stitched(job_id: str, download: int = Query(0)):
        path = JOBS_DIR / job_id / "stitched.wav"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Stitched audio belum tersedia.")
        headers = {"Content-Disposition": f'attachment; filename="{job_id}-stitched.wav"'} if download else None
        return FileResponse(path, media_type="audio/wav", headers=headers)

    @app.get("/api/v1/jobs/{job_id}/subtitles.{ext}")
    def get_job_subtitles(job_id: str, ext: str):
        if ext not in {"srt", "vtt"}:
            raise HTTPException(status_code=400, detail="Ekstensi subtitle harus srt atau vtt.")
        path = JOBS_DIR / job_id / f"subtitles.{ext}"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Subtitle belum tersedia.")
        return FileResponse(path, media_type="text/plain; charset=utf-8")

    @app.get("/api/v1/profiles")
    def api_list_profiles():
        return {"profiles": list_profiles()}

    @app.post("/api/v1/profiles")
    async def api_create_profile(
        profile_id: str = Form(...),
        name: str = Form(...),
        reference_text: str = Form(...),
        dialect_hint: str = Form("id"),
        notes: str = Form(""),
        audio: UploadFile = File(...),
    ):
        data = await audio.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Ukuran audio maksimal 64 MiB.")
        try:
            profile = create_profile(
                profile_id=profile_id,
                name=name,
                reference_text=reference_text,
                audio_bytes=data,
                filename=audio.filename or "recording.webm",
                dialect_hint=dialect_hint,
                notes=notes,
            )
            return {"ok": True, "profile": profile}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/profiles/{profile_id}/audio")
    def api_profile_audio(profile_id: str):
        for p in list_profiles():
            if p["id"] == profile_id:
                return FileResponse(p["reference_wav"], media_type="audio/wav")
        raise HTTPException(status_code=404, detail="Profil suara tidak ditemukan.")

    @app.delete("/api/v1/profiles/{profile_id}")
    def api_delete_profile(profile_id: str):
        if not delete_profile(profile_id):
            raise HTTPException(status_code=404, detail="Profil tidak ditemukan atau bawaan tidak bisa dihapus.")
        return {"ok": True}

    @app.get("/api/v1/models/tutur-dissect")
    def api_tutur_dissect():
        return dissect_tutur_v1()

    @app.get("/api/v1/models")
    def api_list_models():
        return {"models": list_custom_models()}

    @app.post("/api/v1/models/import")
    async def api_import_model(
        model_id: str = Form(...),
        name: str = Form(...),
        description: str = Form(""),
        onnx_file: UploadFile = File(...),
        config_file: UploadFile = File(...),
    ):
        onnx_bytes = await onnx_file.read(MAX_UPLOAD_BYTES + 1)
        cfg_bytes = await config_file.read(2 * 1024 * 1024)
        try:
            res = import_custom_model(model_id, name, onnx_bytes, cfg_bytes, description=description)
            return {"ok": True, "model": res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/v1/models/{model_id}")
    def api_delete_model(model_id: str):
        if not delete_custom_model(model_id):
            raise HTTPException(status_code=404, detail="Model kustom tidak ditemukan.")
        return {"ok": True}

    @app.post("/api/v1/workshop/bundle")
    def api_workshop_bundle(req: WorkshopBundleRequest):
        try:
            return build_training_bundle(
                engine,
                voice_name=req.voice_name,
                source_voice_id=req.source_voice_id,
                use_minang_prompts=req.use_minang_prompts,
                max_prompts=req.max_prompts,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/workshop/bundles/{filename}")
    def api_download_bundle(filename: str):
        safe_name = Path(filename).name
        target = WORKSHOP_DIR / safe_name
        if not target.is_file() or target.suffix != ".zip":
            raise HTTPException(status_code=404, detail="Bundle workshop tidak ditemukan.")
        return FileResponse(target, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{safe_name}"'})

    @app.post("/api/v1/admin/shutdown")
    def api_shutdown(token: str = Query("")):
        if token != app.state.shutdown_token:
            raise HTTPException(status_code=403, detail="Token tidak valid.")

        def _stop():
            time.sleep(0.25)
            os.kill(os.getpid(), signal.SIGTERM)

        threading.Thread(target=_stop, daemon=True).start()
        return {"ok": True}

    return app


def serve_local(port: int = DEFAULT_PORT) -> None:
    ensure_dirs()
    app = create_app()
    SERVER_STATE_FILE.write_text(
        json.dumps({"host": DEFAULT_HOST, "port": port, "pid": os.getpid(), "token": app.state.shutdown_token}),
        encoding="utf-8",
    )
    print(f"ARKUS Audio Studio aktif di http://{DEFAULT_HOST}:{port}", flush=True)
    try:
        uvicorn.run(app, host=DEFAULT_HOST, port=port, log_level="warning")
    finally:
        SERVER_STATE_FILE.unlink(missing_ok=True)


def stop_local() -> dict[str, Any]:
    if not SERVER_STATE_FILE.is_file():
        return {"stopped": False, "detail": "Audio Studio server tidak sedang berjalan."}
    state = json.loads(SERVER_STATE_FILE.read_text(encoding="utf-8"))
    opener = build_opener(ProxyHandler({}))
    url = f"http://{state['host']}:{state['port']}/api/v1/admin/shutdown?token={state['token']}"
    try:
        with opener.open(Request(url, method="POST"), timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except URLError:
        SERVER_STATE_FILE.unlink(missing_ok=True)
        return {"stopped": False, "detail": "Server sudah tidak merespons."}
