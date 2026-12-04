"""Unified Compiler & Production Pipeline: VideoPlan -> Audio Studio -> Video Engine MP4."""
from __future__ import annotations

import math
import queue
import shutil
import textwrap
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from audio_studio.engines import AudioEngine
from engine.project import ASSETS, MAX_DURATION, ProjectError, validate
from engine.render import render
from engine.script_import import utterances

from .config import FORMAT_PRESETS, MOOD_PRESETS, OUTPUT_DIR, PACE_PRESETS, ensure_studio_dirs

FPS = 30


def _wrap_headline(title: str, max_cols: int) -> str:
    lines = textwrap.wrap(" ".join(title.split()), width=max_cols, break_on_hyphens=False)
    if len(lines) > 2:
        lines[1] = lines[1][: max_cols - 1].rstrip() + "…"
    return "\n".join(lines[:2]) or "Adegan"


def _resolve_bgm_src(plan: dict[str, Any], mood: dict[str, Any]) -> str | None:
    bgm = (plan.get("bgm") or "auto").strip()
    if bgm == "none":
        return None
    candidate = mood["bgm_src"] if bgm == "auto" else bgm
    if candidate and (ASSETS / candidate).is_file():
        return candidate
    return None


def compile_plan_to_project(
    plan: dict[str, Any],
    audio_engine: AudioEngine,
    *,
    cancel: threading.Event | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Synthesize voiceover via Audio Studio and compile a validated Video Engine storyboard."""
    shots = plan.get("shots") or []
    if not shots:
        raise ValueError("Rencana video belum memiliki adegan (shotlist).")

    fmt = FORMAT_PRESETS.get(plan.get("format", "portrait"), FORMAT_PRESETS["portrait"])
    mood = MOOD_PRESETS.get(plan.get("mood", "cinematic"), MOOD_PRESETS["cinematic"])
    pace = PACE_PRESETS.get(plan.get("pace", "normal"), PACE_PRESETS["normal"])

    width, height = fmt["width"], fmt["height"]
    is_portrait = fmt["id"] == "portrait"
    is_square = fmt["id"] == "square"
    cols_sub = 24 if is_portrait else (30 if is_square else 40)
    cols_title = 20 if is_portrait else (24 if is_square else 32)

    voice_id = (plan.get("voice_id") or "tutur-f1").strip()
    dialect = (plan.get("dialect") or "id").strip()
    char_map = {c.get("id"): c for c in (plan.get("characters") or []) if isinstance(c, dict) and c.get("id")}

    # Step 1: Prepare cue texts and per-shot speaker voice
    shot_cues: list[list[tuple[str, list[str]]]] = []
    flat_cues: list[tuple[str, str]] = []
    for shot in shots:
        dialogue = " ".join((shot.get("dialogue") or "").split()).strip()
        if dialogue:
            units = utterances(dialogue, cols_sub)
        else:
            units = []
        shot_cues.append(units)
        char = char_map.get(shot.get("character_id", ""))
        shot_voice = (char.get("voice_id") if char else "") or voice_id
        if shot_voice == "voice-clone-needed":
            shot_voice = voice_id
        for spoken, _cards in units:
            flat_cues.append((spoken, shot_voice))

    # Step 2: Synthesize voiceover cues via Audio Studio (if voice enabled & cues exist)
    voice_folder_rel: str | None = None
    voice_folder_abs: Path | None = None
    cue_durations: list[float] = []
    cue_spoken_texts: list[str] = []

    has_any_voice = any(v != "none" for _s, v in flat_cues)
    if has_any_voice and flat_cues:
        if any(v == "voice-clone-needed" for _s, v in flat_cues):
            raise ValueError("Anda memilih suara pribadi. Silakan rekam atau pilih profil suara terlebih dahulu.")
        rel = f"generated-voice/{uuid.uuid4().hex}"
        dest_dir = ASSETS / rel
        dest_dir.mkdir(parents=True, exist_ok=True)
        voice_folder_rel = rel
        voice_folder_abs = dest_dir
        try:
            total_cues = len(flat_cues)
            for idx, (line, cue_voice) in enumerate(flat_cues):
                if cancel and cancel.is_set():
                    raise RuntimeError("Produksi dibatalkan.")
                if cue_voice == "none":
                    cue_durations.append(max(2.0, len(line.split()) / 2.4))
                    cue_spoken_texts.append(line)
                    continue
                if progress:
                    pct = 5 + round((idx / max(1, total_cues)) * 35)
                    progress(pct, f"Membuat suara narasi ({idx + 1}/{total_cues})…")
                clip_path = dest_dir / f"cue-{idx:03}.wav"
                if cue_voice.startswith("external:"):
                    from .external_providers import synthesize_external_audio

                    meta = synthesize_external_audio(line, clip_path)
                else:
                    meta = audio_engine.synthesize_to_path(
                        text=line,
                        voice_id=cue_voice,
                        destination=clip_path,
                        dialect=dialect,
                        preset=mood["dsp_preset"],
                        output_format="wav",
                    )
                cue_durations.append(float(meta["duration_sec"]))
                cue_spoken_texts.append(meta.get("spoken_text") or line)
        except Exception:
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise
    else:
        for line, _v in flat_cues:
            cue_durations.append(max(2.0, len(line.split()) / 2.4))
            cue_spoken_texts.append(line)

    if progress:
        progress(42, "Menyusun adegan, transisi & teks…")

    # Step 3: Build scenes aligned to exact audio durations
    scenes: list[dict[str, Any]] = []
    total_frames = 0
    cue_idx = 0
    brand_name = (plan.get("brand_name") or "").strip()
    logo_src = (plan.get("logo_src") or "").strip()
    has_logo = bool(logo_src) and (ASSETS / logo_src).is_file()

    try:
        for s_idx, (shot, units) in enumerate(zip(shots, shot_cues)):
            layers: list[dict[str, Any]] = []
            has_media = bool(shot.get("asset_src")) and (ASSETS / shot["asset_src"]).is_file() and shot.get("visual_mode") != "text_only"

            # Visual backdrop / media layer
            if has_media:
                kind = shot.get("asset_kind") or ("video" if shot["asset_src"].lower().endswith((".mp4", ".mov", ".webm", ".ogv")) else "image")
                media_layer: dict[str, Any] = {
                    "type": kind,
                    "src": shot["asset_src"],
                    "x": 0.0,
                    "y": 0.0,
                    "width": 1.0,
                    "height": 1.0,
                    "fit": "cover",
                    "animation": "fadeIn",
                }
                if kind == "image":
                    media_layer["zoom"] = 1.06
                else:
                    media_layer["loop"] = True
                    media_layer["volume"] = 0.0
                layers.append(media_layer)

                # Bottom scrim for clean readability of headline + subtitles
                scrim_y = 0.62 if is_portrait else 0.64
                layers.append({
                    "type": "shape",
                    "kind": "rect",
                    "x": 0.0,
                    "y": scrim_y,
                    "width": 1.0,
                    "height": 1.0 - scrim_y,
                    "color": mood["bg"],
                    "opacity": 0.72,
                })
                # Top subtle logo or brand badge
                if has_logo:
                    layers.append({
                        "type": "image",
                        "src": logo_src,
                        "x": 0.05 if is_portrait else 0.04,
                        "y": 0.04 if is_portrait else 0.045,
                        "width": 0.14 if is_portrait else 0.09,
                        "height": 0.08 if is_portrait else 0.11,
                        "fit": "contain",
                        "opacity": 0.92,
                    })
                if brand_name:
                    badge_x = (0.21 if is_portrait else 0.145) if has_logo else 0.06
                    text_x = (0.23 if is_portrait else 0.16) if has_logo else 0.08
                    layers.append({
                        "type": "shape",
                        "kind": "rect",
                        "x": badge_x,
                        "y": 0.05,
                        "width": 0.34 if is_portrait else 0.22,
                        "height": 0.042 if is_portrait else 0.055,
                        "radius": 0.015,
                        "color": mood["surface"],
                        "opacity": 0.85,
                    })
                    layers.append({
                        "type": "text",
                        "content": brand_name[:32],
                        "x": text_x,
                        "y": 0.06 if is_portrait else 0.063,
                        "size": 0.026 if is_portrait else 0.028,
                        "font": "bold",
                        "color": mood["accent"],
                    })

                accent_y = 0.645 if is_portrait else 0.665
                title_y = 0.668 if is_portrait else 0.69
                caption_y = 0.825 if is_portrait else 0.855
            else:
                # Typography-first layout
                accent_y = 0.26 if is_portrait else 0.24
                title_y = 0.30 if is_portrait else 0.29
                caption_y = 0.70 if is_portrait else 0.74
                if brand_name:
                    layers.append({
                        "type": "text",
                        "content": brand_name[:32].upper(),
                        "x": 0.08,
                        "y": 0.08,
                        "size": 0.026,
                        "font": "mono",
                        "color": mood["accent"],
                    })

            char_obj = char_map.get(shot.get("character_id", ""))
            speaker_name = (char_obj.get("name") if char_obj else shot.get("character_name")) or ""
            if speaker_name:
                layers.append({
                    "type": "text",
                    "content": speaker_name[:32].upper(),
                    "x": 0.075,
                    "y": max(0.04, accent_y - (0.036 if is_portrait else 0.042)),
                    "size": 0.022 if is_portrait else 0.024,
                    "font": "mono",
                    "color": mood["accent"],
                })

            layers.append({
                "type": "shape",
                "kind": "rect",
                "x": 0.075,
                "y": accent_y,
                "width": 0.11,
                "height": 0.006,
                "color": mood["accent"],
                "animation": "slideLeft",
            })
            layers.append({
                "type": "text",
                "content": _wrap_headline(shot.get("title") or f"Adegan {s_idx + 1}", cols_title),
                "x": 0.075,
                "y": title_y,
                "size": 0.044 if is_portrait else 0.048,
                "font": "bold",
                "color": mood["text"],
                "maxWidth": 0.85,
                "shadow": True,
                "animation": "rise",
            })

            cursor_frames = round(0.35 * FPS)
            gap_frames = max(3, round(pace["gap_sec"] * FPS))

            if units:
                for _spoken, cards in units:
                    dur_sec = cue_durations[cue_idx]
                    spoken_caption = cue_spoken_texts[cue_idx]
                    if dialect != "id" and spoken_caption != _spoken:
                        sub_units = utterances(spoken_caption, cols_sub)
                        cards = [c for _s, cs in sub_units for c in cs] or cards

                    cue_frames = max(len(cards) + 1, math.ceil(dur_sec * FPS) + 3)
                    cue_end = cursor_frames + cue_frames

                    weights = [max(1, len("".join(c.split()))) for c in cards]
                    total_w = sum(weights)
                    boundary, acc = cursor_frames, 0
                    for c_idx, (card, w) in enumerate(zip(cards, weights)):
                        acc += w
                        target = cursor_frames + round((cue_end - cursor_frames) * acc / total_w)
                        cutoff = min(cue_end - (len(cards) - c_idx - 1), max(boundary + 1, target))
                        layers.append({
                            "type": "subtitle",
                            "content": card,
                            "x": 0.5,
                            "y": caption_y,
                            "size": 0.036 if is_portrait else 0.042,
                            "color": "#FFFFFF",
                            "boxColor": mood["bg"],
                            "boxOpacity": 0.78,
                            "boxPadding": 12,
                            "shadow": True,
                            "start": boundary / FPS,
                            "end": cutoff / FPS,
                        })
                        boundary = cutoff

                    if voice_folder_rel and flat_cues[cue_idx][1] != "none":
                        layers.append({
                            "type": "audio",
                            "src": f"{voice_folder_rel}/cue-{cue_idx:03}.wav",
                            "start": cursor_frames / FPS,
                            "end": cue_end / FPS,
                            "role": "voice",
                        })

                    cursor_frames = cue_end + gap_frames
                    cue_idx += 1
                cursor_frames += round(pace["pad_sec"] * FPS)
            else:
                cursor_frames = round((3.2 if pace["id"] == "fast" else (4.2 if pace["id"] == "normal" else 5.0)) * FPS)

            scene_dur = max(1.0, cursor_frames / FPS)
            total_frames += round(scene_dur * FPS)

            tr_type = "cut" if s_idx == 0 else mood["transition"]
            scene_obj: dict[str, Any] = {
                "name": (shot.get("title") or f"Adegan {s_idx + 1}")[:80],
                "duration": scene_dur,
                "background": mood["bg"],
                "transition": tr_type,
                "layers": layers,
            }
            if tr_type != "cut":
                max_tr = max(0.1, round(scene_dur * 0.4, 2))
                scene_obj["transitionDuration"] = min(pace["tr_dur"], max_tr)
            scenes.append(scene_obj)

        total_duration = total_frames / FPS
        if total_duration > MAX_DURATION:
            raise ValueError(
                f"Total durasi video ({total_duration:.1f} detik) melebihi batas {MAX_DURATION} detik. "
                "Ringkas dialog atau kurangi jumlah adegan di chat."
            )

        project: dict[str, Any] = {
            "schemaVersion": 1,
            "project": (plan.get("title") or "Video ARKUS")[:100],
            "description": (plan.get("concept") or "Dibuat melalui ARKUS Creative Studio")[:400],
            "language": "id",
            "audioDucking": True,
            "resolution": {"width": width, "height": height},
            "fps": FPS,
            "duration": total_duration,
            "scenes": scenes,
            "export": {
                "format": "mp4",
                "codec": "h264",
                "backend": "ffmpeg-cpu",
                "encoder": "software",
            },
        }
        if brand_name:
            project["branding"] = {"name": brand_name[:80], "accent": mood["accent"]}

        bgm_src = _resolve_bgm_src(plan, mood)
        if bgm_src and total_duration > 0.2:
            fade_out = min(1.0, round(total_duration * 0.25, 2))
            fade_in = min(0.6, round(total_duration * 0.15, 2))
            project["audio"] = [{
                "type": "audio",
                "src": bgm_src,
                "start": 0.0,
                "end": total_duration,
                "volume": 0.28,
                "fadeIn": fade_in,
                "fadeOut": fade_out,
                "loop": True,
                "role": "music",
            }]

        return validate(project)
    except Exception:
        if voice_folder_abs and voice_folder_abs.is_dir():
            shutil.rmtree(voice_folder_abs, ignore_errors=True)
        raise


class ProductionJobManager:
    """Background production queue connecting Audio Studio + Video Engine."""

    def __init__(self, audio_engine: AudioEngine) -> None:
        ensure_studio_dirs()
        self.audio_engine = audio_engine
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._queue: queue.Queue[tuple[str, dict[str, Any], bool] | None] = queue.Queue(maxsize=16)
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def submit(self, plan: dict[str, Any], *, preview: bool = False) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        row = {
            "job_id": job_id,
            "title": plan.get("title", "Video"),
            "status": "queued",
            "progress": 0,
            "stage": "Menunggu antrean produksi…",
            "preview": preview,
            "output_url": None,
            "error": None,
        }
        with self._lock:
            self._jobs[job_id] = row
            self._cancels[job_id] = threading.Event()
        self._queue.put_nowait((job_id, plan, preview))
        return dict(row)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._jobs.get(job_id)
            return dict(row) if row else None

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancels.get(job_id)
            if ev:
                ev.set()
                return True
        return False

    def _update(self, job_id: str, **changes: Any) -> None:
        with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id] = {**self._jobs[job_id], **changes}

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            job_id, plan, preview = item
            cancel = self._cancels[job_id]
            try:
                self._update(job_id, status="processing", progress=4, stage="Memulai produksi audio & video…")
                project = compile_plan_to_project(
                    plan,
                    self.audio_engine,
                    cancel=cancel,
                    progress=lambda pct, stage: self._update(job_id, progress=pct, stage=stage),
                )
                out_path = OUTPUT_DIR / f"{job_id}.mp4"
                self._update(job_id, progress=46, stage="Merender video MP4…")

                def on_render_progress(done: int, total: int) -> None:
                    pct = 46 + min(52, round(done * 52 / max(1, total)))
                    self._update(job_id, progress=pct, stage="Merender video MP4…")

                stats = render(project, out_path, preview=preview, cancel=cancel, progress=on_render_progress)
                self._update(
                    job_id,
                    status="completed",
                    progress=100,
                    stage="Video selesai dibuat!",
                    output_url=f"/api/studio/jobs/{job_id}/video",
                    duration_sec=project.get("duration", 0),
                    bytes=stats.get("bytes", 0),
                )
            except (ProjectError, OSError, ValueError, RuntimeError) as exc:
                status = "cancelled" if cancel.is_set() else "failed"
                self._update(job_id, status=status, stage="Gagal" if status == "failed" else "Dibatalkan", error=str(exc))
            finally:
                with self._lock:
                    self._cancels.pop(job_id, None)
                self._queue.task_done()

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._cancels.values():
                ev.set()
        self._queue.put(None)
        self._worker.join(timeout=6)
