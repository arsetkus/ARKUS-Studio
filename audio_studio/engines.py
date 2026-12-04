"""Unified synthesis orchestrator, persistent worker manager, and async batch job queue."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import (
    AUDIO8_IDLE_UNLOAD_SECONDS,
    AUDIO8_MODEL_DIR,
    AUDIO8_PYTHON,
    CUSTOM_MODELS_DIR,
    GENERATED_DIR,
    JOBS_DIR,
    MAX_BATCH_CUES,
    MAX_TEXT_CHARS,
    NO_WINDOW,
    PROFILES_DIR,
    ROOT,
    SUPERTONIC_BUILTINS,
    SUPERTONIC_MODEL_DIR,
    SUPERTONIC_PYTHON,
    TUTUR_BUILTINS,
    TUTUR_CONFIG,
    TUTUR_MODEL,
    TUTUR_PYTHON,
    ensure_dirs,
)
from .dsp import OUTPUT_FORMATS, concat_cues_with_gaps, process_audio, wav_peaks
from .minang import analyze_minang
from .models import list_custom_models
from .profiles import get_profile, list_profiles


class PersistentWorker:
    """Thread-safe JSON-lines daemon wrapper with optional idle auto-unload."""

    def __init__(self, python_exe: Path, module_name: str, env: dict[str, str], idle_seconds: float = 0.0):
        self.python_exe = python_exe
        self.module_name = module_name
        self.env = env
        self.idle_seconds = idle_seconds
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._last_used = 0.0

    def _start(self) -> subprocess.Popen[str]:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [str(self.python_exe), "-m", self.module_name],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=ROOT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self.env,
                creationflags=NO_WINDOW,
            )
        self._last_used = time.monotonic()
        return self._proc

    def request(self, payload: dict[str, Any], timeout: float = 180.0) -> dict[str, Any]:
        with self._lock:
            proc = self._start()
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()

            result_box: list[str] = []
            err_box: list[Exception] = []

            def _read():
                try:
                    line = proc.stdout.readline()  # type: ignore[union-attr]
                    result_box.append(line)
                except Exception as exc:  # noqa: BLE001
                    err_box.append(exc)

            reader = threading.Thread(target=_read, daemon=True)
            reader.start()
            reader.join(timeout=timeout)
            if reader.is_alive():
                self.stop()
                raise TimeoutError(f"Worker {self.module_name} melewati batas waktu {timeout}s.")
            if err_box:
                self.stop()
                raise RuntimeError(str(err_box[0]))
            raw = result_box[0].strip() if result_box else ""
            if not raw:
                stderr = proc.stderr.read() if proc.stderr else ""
                self.stop()
                raise RuntimeError(f"Worker {self.module_name} berhenti tak terduga: {stderr[:300]}")
            self._last_used = time.monotonic()
            data = json.loads(raw)
            if not data.get("ok"):
                raise RuntimeError(data.get("error", "Sintesis gagal."))
            return data

    def maybe_unload(self) -> None:
        if self.idle_seconds <= 0:
            return
        with self._lock:
            if self._proc and self._proc.poll() is None:
                if time.monotonic() - self._last_used > self.idle_seconds:
                    self.stop()

    def stop(self) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.kill()
                self._proc.wait(timeout=5)
            for stream in (self._proc.stdin, self._proc.stdout, self._proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
        self._proc = None


def _tutur_available() -> bool:
    return TUTUR_PYTHON.is_file() and TUTUR_MODEL.is_file() and TUTUR_CONFIG.is_file()


def _audio8_available() -> bool:
    required = ("config.json", "model.safetensors", "codec.pth", "tokenizer.json")
    return AUDIO8_PYTHON.is_file() and all((AUDIO8_MODEL_DIR / f).is_file() for f in required)


def _supertonic_available() -> bool:
    return SUPERTONIC_PYTHON.is_file() and (SUPERTONIC_MODEL_DIR / "onnx" / "vocoder.onnx").is_file()


class AudioEngine:
    """Routes synthesis across Tutur ONNX, Custom ONNX, Audio8 Voice Profiles, and Supertonic."""

    def __init__(self) -> None:
        ensure_dirs()
        self._tutur = PersistentWorker(
            TUTUR_PYTHON,
            "audio_studio.workers.tutur_daemon",
            {**os.environ, "PYTHONUTF8": "1"},
            idle_seconds=0.0,
        )
        self._audio8 = PersistentWorker(
            AUDIO8_PYTHON,
            "audio_studio.workers.audio8_daemon",
            {
                **os.environ,
                "PYTHONUTF8": "1",
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
                "HF_MODULES_CACHE": str(PROFILES_DIR / ".hf_modules"),
            },
            idle_seconds=AUDIO8_IDLE_UNLOAD_SECONDS,
        )
        self._reaper = threading.Thread(target=self._idle_loop, daemon=True)
        self._reaper.start()

    def _idle_loop(self) -> None:
        while True:
            time.sleep(30)
            self._audio8.maybe_unload()

    def shutdown(self) -> None:
        self._tutur.stop()
        self._audio8.stop()

    def capabilities(self) -> dict[str, Any]:
        return {
            "engines": {
                "tutur": {"available": _tutur_available(), "latency": "fast (<1s CPU)", "sample_rate": 22050},
                "custom_onnx": {"available": _tutur_available(), "models_count": len(list_custom_models())},
                "audio8_clone": {"available": _audio8_available(), "latency": "heavy (~15-40s CPU)", "sample_rate": 44100},
                "supertonic": {"available": _supertonic_available(), "latency": "fast (<1s CPU)", "sample_rate": 24000},
            },
            "dialects": ["id", "padang", "agam", "pariaman", "payakumbuh"],
            "formats": list(OUTPUT_FORMATS.keys()),
        }

    def list_voices(self) -> list[dict[str, Any]]:
        voices: list[dict[str, Any]] = []
        tutur_ok = _tutur_available()
        for vid, info in TUTUR_BUILTINS.items():
            voices.append({
                "id": vid,
                "name": info["label"],
                "engine": "tutur",
                "gender": info["gender"],
                "languages": ["id", "minang"],
                "available": tutur_ok,
                "speed_class": "realtime",
            })

        for model in list_custom_models():
            for sp in model["speakers"]:
                vid = f"custom:{model['id']}:{sp['speaker_id']}"
                voices.append({
                    "id": vid,
                    "name": f"{model['name']} · {sp['name']} (Custom ONNX)",
                    "engine": "custom-onnx",
                    "model_id": model["id"],
                    "speaker_id": sp["speaker_id"],
                    "languages": ["id", "minang"],
                    "available": tutur_ok,
                    "speed_class": "realtime",
                })

        audio8_ok = _audio8_available()
        for prof in list_profiles():
            vid = prof["id"] if prof["id"] == "arset" else f"profile:{prof['id']}"
            voices.append({
                "id": vid,
                "name": f"{prof['name']} (Voice Clone)",
                "engine": "audio8",
                "profile_id": prof["id"],
                "dialect_hint": prof.get("dialect_hint", "id"),
                "languages": ["id", "minang"],
                "available": audio8_ok,
                "speed_class": "cloning",
            })

        st_ok = _supertonic_available()
        for vid, info in SUPERTONIC_BUILTINS.items():
            voices.append({
                "id": vid,
                "name": info["label"],
                "engine": "supertonic",
                "gender": info["gender"],
                "languages": ["id"],
                "available": st_ok,
                "speed_class": "realtime",
            })
        return voices

    def _resolve_voice(self, voice_id: str) -> dict[str, Any]:
        if voice_id in TUTUR_BUILTINS:
            if not _tutur_available():
                raise RuntimeError("Runtime Tutur ONNX belum tersedia.")
            return {
                "engine": "tutur",
                "model_path": str(TUTUR_MODEL),
                "speaker_id": TUTUR_BUILTINS[voice_id]["speaker_id"],
            }

        if voice_id.startswith("custom:"):
            if not _tutur_available():
                raise RuntimeError("Runtime Tutur/Piper belum tersedia untuk model kustom.")
            parts = voice_id.split(":")
            model_id = parts[1]
            sid = int(parts[2]) if len(parts) > 2 else 0
            for m in list_custom_models():
                if m["id"] == model_id:
                    return {"engine": "tutur", "model_path": m["model_path"], "speaker_id": sid}
            raise ValueError(f"Model kustom '{model_id}' tidak ditemukan.")

        if voice_id == "arset" or voice_id.startswith("profile:"):
            if not _audio8_available():
                raise RuntimeError("Model Audio8 Voice Cloning belum tersedia di .runtime/.")
            pid = "arset" if voice_id == "arset" else voice_id.split(":", 1)[1]
            prof = get_profile(pid)
            if not prof:
                raise ValueError(f"Profil suara '{pid}' tidak ditemukan.")
            return {"engine": "audio8", "profile": prof}

        if voice_id in SUPERTONIC_BUILTINS:
            if not _supertonic_available():
                raise RuntimeError("Runtime Supertonic belum tersedia.")
            return {"engine": "supertonic", "style": SUPERTONIC_BUILTINS[voice_id]["style"]}

        raise ValueError(f"Suara '{voice_id}' tidak dikenali.")

    def synthesize_to_path(
        self,
        text: str,
        voice_id: str,
        destination: Path,
        *,
        dialect: str = "id",
        dialect_mode: str = "auto",
        speed: float = 1.0,
        pitch_semitones: float = 0.0,
        noise_scale: float = 0.667,
        noise_w: float = 0.8,
        preset: str = "natural",
        loudness_lufs: float = -18.0,
        output_format: str = "wav",
        wav_companion: Path | None = None,
    ) -> dict[str, Any]:
        clean_text = " ".join(text.split()).strip()
        if not clean_text or len(clean_text) > MAX_TEXT_CHARS:
            raise ValueError(f"Teks harus 1 sampai {MAX_TEXT_CHARS} karakter.")
        if output_format not in OUTPUT_FORMATS:
            raise ValueError(f"Format output tidak didukung: {output_format}")

        target = self._resolve_voice(voice_id)
        effective_mode = "id" if dialect == "id" else dialect_mode
        analysis = analyze_minang(clean_text, dialect=("padang" if dialect == "id" else dialect), mode=effective_mode)

        with tempfile.TemporaryDirectory(prefix="arkus-tts-") as tmp:
            raw_wav = Path(tmp) / "raw.wav"
            phonemes = ""
            if target["engine"] == "tutur":
                # Use Piper [[...]] IPA markup for Minang dialects; length_scale handles base speed cleanly in VITS too
                resp = self._tutur.request(
                    {
                        "model_path": target["model_path"],
                        "speaker_id": target["speaker_id"],
                        "text": analysis.piper_markup if dialect != "id" else analysis.minang_text,
                        "noise_scale": noise_scale,
                        "length_scale": 1.0,
                        "noise_w": noise_w,
                        "output_wav": str(raw_wav),
                    },
                    timeout=90.0,
                )
                phonemes = resp.get("phonemes", "")
            elif target["engine"] == "audio8":
                prof = target["profile"]
                resp = self._audio8.request(
                    {
                        "model_dir": str(AUDIO8_MODEL_DIR),
                        "reference_wav": prof["reference_wav"],
                        "reference_text": prof["reference_text"],
                        "text": analysis.minang_text,
                        "output_wav": str(raw_wav),
                    },
                    timeout=240.0,
                )
            else:
                res = subprocess.run(
                    [str(SUPERTONIC_PYTHON), "-m", "audio_studio.workers.supertonic_worker"],
                    input=json.dumps(
                        {
                            "model_dir": str(SUPERTONIC_MODEL_DIR),
                            "style": target["style"],
                            "text": analysis.minang_text,
                            "speed": 1.0,
                            "output_wav": str(raw_wav),
                        }
                    ),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=ROOT,
                    timeout=120,
                    creationflags=NO_WINDOW,
                )
                if res.returncode != 0 or not raw_wav.is_file():
                    raise RuntimeError(f"Supertonic gagal: {res.stderr.strip()}")

            process_audio(
                raw_wav,
                destination,
                sample_rate=24000,
                pitch_semitones=pitch_semitones,
                speed=speed,
                preset=preset,
                loudness_lufs=loudness_lufs,
                trim_silence=True,
                output_format=output_format,
            )

            # Always provide a 24kHz WAV companion for peak extraction & stitching
            if wav_companion is not None:
                if output_format == "wav":
                    shutil.copy2(destination, wav_companion)
                else:
                    process_audio(
                        raw_wav,
                        wav_companion,
                        sample_rate=24000,
                        pitch_semitones=pitch_semitones,
                        speed=speed,
                        preset=preset,
                        loudness_lufs=loudness_lufs,
                        trim_silence=True,
                        output_format="wav",
                    )

        peak_source = wav_companion if wav_companion and wav_companion.is_file() else (destination if output_format == "wav" else None)
        duration_sec, peaks = wav_peaks(peak_source) if peak_source else (0.0, [])

        return {
            "voice_id": voice_id,
            "engine": target["engine"],
            "dialect": dialect,
            "dialect_mode": effective_mode,
            "source_text": clean_text,
            "spoken_text": analysis.minang_text,
            "piper_markup": analysis.piper_markup,
            "phonemes": phonemes,
            "phoneme_overrides": analysis.phoneme_overrides,
            "duration_sec": duration_sec,
            "peaks": peaks,
            "format": output_format,
            "output_path": str(destination),
        }

    def synthesize_clip(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Generate a persisted audio clip under assets/audio-studio/<clip_id>/."""
        clip_id = uuid.uuid4().hex[:16]
        clip_dir = GENERATED_DIR / clip_id
        clip_dir.mkdir(parents=True, exist_ok=True)
        fmt = payload.get("format", "wav")
        ext = OUTPUT_FORMATS.get(fmt, OUTPUT_FORMATS["wav"])["ext"]
        dest = clip_dir / f"audio{ext}"
        wav_comp = clip_dir / "waveform.wav"

        meta = self.synthesize_to_path(
            text=payload["text"],
            voice_id=payload.get("voice_id", "tutur-f1"),
            destination=dest,
            dialect=payload.get("dialect", "id"),
            dialect_mode=payload.get("dialect_mode", "auto"),
            speed=float(payload.get("speed", 1.0)),
            pitch_semitones=float(payload.get("pitch_semitones", 0.0)),
            noise_scale=float(payload.get("noise_scale", 0.667)),
            noise_w=float(payload.get("noise_w", 0.8)),
            preset=payload.get("preset", "natural"),
            loudness_lufs=float(payload.get("loudness_lufs", -18.0)),
            output_format=fmt,
            wav_companion=wav_comp,
        )
        meta["clip_id"] = clip_id
        meta["audio_url"] = f"/api/v1/clips/{clip_id}/audio"
        meta["created_at"] = datetime.now(timezone.utc).isoformat()
        (clip_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return meta


def _srt_ts(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    hh, rem = divmod(ms, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss, milli = divmod(rem, 1000)
    return f"{hh:02}:{mm:02}:{ss:02},{milli:03}"


def _vtt_ts(sec: float) -> str:
    return _srt_ts(sec).replace(",", ".")


class BatchJobQueue:
    """Async queue for multi-cue video narration batches with SRT/VTT and stitched track."""

    def __init__(self, engine: AudioEngine) -> None:
        self.engine = engine
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._worker = threading.Thread(target=self._run_loop, daemon=True)
        self._worker.start()

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        cues = payload.get("cues")
        if isinstance(payload.get("script"), str) and not cues:
            cues = [line.strip() for line in payload["script"].splitlines() if line.strip() and not line.strip().startswith("#")]
        if not isinstance(cues, list) or not cues or len(cues) > MAX_BATCH_CUES:
            raise ValueError(f"Batch harus berisi 1 sampai {MAX_BATCH_CUES} baris cue.")

        normalized_cues: list[dict[str, Any]] = []
        for idx, item in enumerate(cues):
            if isinstance(item, str):
                normalized_cues.append({"id": f"cue-{idx:03}", "text": item})
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                normalized_cues.append({**item, "id": item.get("id") or f"cue-{idx:03}"})
            else:
                raise ValueError(f"Format cue ke-{idx + 1} tidak valid.")

        job_id = uuid.uuid4().hex[:16]
        row = {
            "job_id": job_id,
            "status": "queued",
            "total_cues": len(normalized_cues),
            "completed_cues": 0,
            "message": "Menunggu antrean...",
            "payload": {**payload, "cues": normalized_cues},
            "cues": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
        }
        with self._lock:
            self._jobs[job_id] = row
            self._cancels[job_id] = threading.Event()
        self._queue.put(job_id)
        return self._public_view(row)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._jobs.get(job_id)
            return self._public_view(row) if row else None

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public_view(row) for row in reversed(list(self._jobs.values()))]

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancels.get(job_id)
            row = self._jobs.get(job_id)
            if not ev or not row or row["status"] in {"completed", "failed", "cancelled"}:
                return False
            ev.set()
            if row["status"] == "queued":
                row["status"] = "cancelled"
                row["message"] = "Dibatalkan sebelum dimulai."
            return True

    def _public_view(self, row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if k != "payload"}

    def _run_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                self._process(job_id)
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._queue.task_done()

    def _process(self, job_id: str) -> None:
        with self._lock:
            row = self._jobs[job_id]
            cancel = self._cancels[job_id]
            if cancel.is_set():
                row["status"] = "cancelled"
                return
            row["status"] = "running"
            row["message"] = "Memulai sintesis batch..."
            payload = row["payload"]

        job_dir = JOBS_DIR / job_id
        cues_dir = job_dir / "cues"
        cues_dir.mkdir(parents=True, exist_ok=True)
        gap_seconds = max(0.0, min(3.0, float(payload.get("gap_seconds", 0.35))))
        default_voice = payload.get("voice_id", "tutur-f1")
        default_dialect = payload.get("dialect", "id")
        default_mode = payload.get("dialect_mode", "auto")
        speed = float(payload.get("speed", 1.0))
        pitch = float(payload.get("pitch_semitones", 0.0))
        preset = payload.get("preset", "natural")

        results: list[dict[str, Any]] = []
        wav_paths: list[Path] = []
        cursor = 0.0
        srt_lines: list[str] = []
        vtt_lines: list[str] = ["WEBVTT\n"]

        try:
            for idx, item in enumerate(payload["cues"]):
                if cancel.is_set():
                    with self._lock:
                        row["status"] = "cancelled"
                        row["message"] = "Job dibatalkan."
                    return
                wav_path = cues_dir / f"cue-{idx:03}.wav"
                meta = self.engine.synthesize_to_path(
                    text=item["text"],
                    voice_id=item.get("voice_id", default_voice),
                    destination=wav_path,
                    dialect=item.get("dialect", default_dialect),
                    dialect_mode=item.get("dialect_mode", default_mode),
                    speed=float(item.get("speed", speed)),
                    pitch_semitones=float(item.get("pitch_semitones", pitch)),
                    preset=item.get("preset", preset),
                    output_format="wav",
                )
                dur = meta["duration_sec"]
                start = round(cursor, 3)
                end = round(cursor + dur, 3)
                cursor = end + gap_seconds

                cue_entry = {
                    "index": idx,
                    "id": item["id"],
                    "source_text": meta["source_text"],
                    "spoken_text": meta["spoken_text"],
                    "voice_id": meta["voice_id"],
                    "dialect": meta["dialect"],
                    "duration_sec": dur,
                    "start_sec": start,
                    "end_sec": end,
                    "audio_url": f"/api/v1/jobs/{job_id}/cues/{idx}",
                    "file": f"cues/cue-{idx:03}.wav",
                }
                results.append(cue_entry)
                wav_paths.append(wav_path)

                srt_lines.append(f"{idx + 1}\n{_srt_ts(start)} --> {_srt_ts(end)}\n{meta['spoken_text']}\n")
                vtt_lines.append(f"{_vtt_ts(start)} --> {_vtt_ts(end)}\n{meta['spoken_text']}\n")

                with self._lock:
                    row["completed_cues"] = idx + 1
                    row["message"] = f"Selesai {idx + 1}/{row['total_cues']} cue..."
                    row["cues"] = list(results)

            stitched_path = job_dir / "stitched.wav"
            concat_cues_with_gaps(wav_paths, stitched_path, gap_seconds=gap_seconds, sample_rate=24000)
            (job_dir / "subtitles.srt").write_text("\n".join(srt_lines), encoding="utf-8")
            (job_dir / "subtitles.vtt").write_text("\n".join(vtt_lines), encoding="utf-8")
            manifest = {
                "job_id": job_id,
                "total_duration_sec": round(max(0.0, cursor - gap_seconds), 3) if results else 0.0,
                "gap_seconds": gap_seconds,
                "stitched_audio_url": f"/api/v1/jobs/{job_id}/stitched",
                "srt_url": f"/api/v1/jobs/{job_id}/subtitles.srt",
                "vtt_url": f"/api/v1/jobs/{job_id}/subtitles.vtt",
                "cues": results,
            }
            (job_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

            with self._lock:
                row["status"] = "completed"
                row["message"] = "Batch narasi selesai."
                row["manifest"] = manifest
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                row["status"] = "failed"
                row["error"] = str(exc)
                row["message"] = f"Gagal: {exc}"
