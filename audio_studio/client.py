"""Zero-dependency Python SDK for external video generator apps to integrate with ARKUS Audio Studio."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


class AudioStudioClient:
    """Lightweight HTTP client for ARKUS Audio Studio (default http://127.0.0.1:8770)."""

    def __init__(self, base_url: str = "http://127.0.0.1:8770", timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._opener = build_opener(ProxyHandler({}))

    def _req(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                ctype = resp.headers.get("Content-Type", "")
                raw = resp.read()
                if "application/json" in ctype:
                    return json.loads(raw.decode("utf-8"))
                return raw
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Audio Studio HTTP {exc.code}: {detail}") from exc

    def health(self) -> dict[str, Any]:
        return self._req("GET", "/api/v1/health")

    def voices(self) -> list[dict[str, Any]]:
        return self._req("GET", "/api/v1/voices")["voices"]

    def minang_preview(self, text: str, dialect: str = "padang", mode: str = "auto") -> dict[str, Any]:
        return self._req("POST", "/api/v1/dialect/minang", {"text": text, "dialect": dialect, "mode": mode})

    def speak(
        self,
        text: str,
        *,
        voice_id: str = "tutur-f1",
        dialect: str = "id",
        dialect_mode: str = "auto",
        speed: float = 1.0,
        pitch_semitones: float = 0.0,
        preset: str = "natural",
        output_format: str = "wav",
        save_to: Path | None = None,
    ) -> dict[str, Any]:
        meta = self._req(
            "POST",
            "/api/v1/tts",
            {
                "text": text,
                "voice_id": voice_id,
                "dialect": dialect,
                "dialect_mode": dialect_mode,
                "speed": speed,
                "pitch_semitones": pitch_semitones,
                "preset": preset,
                "format": output_format,
            },
        )
        if save_to is not None:
            audio_bytes = self._req("GET", meta["audio_url"])
            save_to.parent.mkdir(parents=True, exist_ok=True)
            save_to.write_bytes(audio_bytes)
            meta["saved_to"] = str(save_to)
        return meta

    def synthesize_batch(
        self,
        cues: list[str | dict[str, Any]],
        *,
        voice_id: str = "tutur-f1",
        dialect: str = "id",
        dialect_mode: str = "auto",
        gap_seconds: float = 0.35,
        preset: str = "natural",
        poll_interval: float = 0.4,
    ) -> dict[str, Any]:
        job = self._req(
            "POST",
            "/api/v1/tts/batch",
            {
                "cues": cues,
                "voice_id": voice_id,
                "dialect": dialect,
                "dialect_mode": dialect_mode,
                "gap_seconds": gap_seconds,
                "preset": preset,
            },
        )
        job_id = job["job_id"]
        while job["status"] in ("queued", "running"):
            time.sleep(poll_interval)
            job = self._req("GET", f"/api/v1/jobs/{job_id}")
        if job["status"] != "completed":
            raise RuntimeError(f"Batch gagal ({job['status']}): {job.get('error')}")
        return job

    def download_file(self, url_path: str, destination: Path) -> Path:
        data = self._req("GET", url_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        return destination
