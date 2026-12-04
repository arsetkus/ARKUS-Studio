"""FFmpeg audio post-processing, DSP vocal shaping, waveform peaks, and multi-format export."""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

from .config import FFMPEG, NO_WINDOW

DSP_PRESETS = {
    "natural": {"label": "Natural Studio", "filter": ""},
    "podcast": {
        "label": "Podcast Warm",
        "filter": "highpass=f=85,equalizer=f=180:t=q:w=1.2:g=2.5,equalizer=f=3200:t=q:w=1.5:g=2.0,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120",
    },
    "broadcast": {
        "label": "Broadcast Radio",
        "filter": "highpass=f=100,equalizer=f=150:t=q:w=1.0:g=3.5,equalizer=f=4500:t=q:w=1.4:g=3.0,acompressor=threshold=-20dB:ratio=3.5:attack=10:release=100",
    },
    "crisp": {
        "label": "Crisp Narration",
        "filter": "highpass=f=95,equalizer=f=2800:t=q:w=1.5:g=3.0,equalizer=f=6000:t=q:w=1.6:g=2.0",
    },
    "deep": {
        "label": "Deep & Rich",
        "filter": "highpass=f=70,equalizer=f=140:t=q:w=1.1:g=4.0,equalizer=f=2400:t=q:w=1.5:g=-1.5",
    },
}

OUTPUT_FORMATS = {
    "wav": {"ext": ".wav", "mime": "audio/wav", "codec_args": ["-c:a", "pcm_s16le"]},
    "mp3": {"ext": ".mp3", "mime": "audio/mpeg", "codec_args": ["-c:a", "libmp3lame", "-b:a", "192k"]},
    "m4a": {"ext": ".m4a", "mime": "audio/mp4", "codec_args": ["-c:a", "aac", "-b:a", "192k"]},
    "ogg": {"ext": ".ogg", "mime": "audio/ogg", "codec_args": ["-c:a", "libvorbis", "-q:a", "5"]},
}


def _atempo_chain(factor: float) -> list[str]:
    """Build chained atempo filters (each step strictly within [0.5, 2.0])."""
    parts: list[str] = []
    f = factor
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        parts.append("atempo=0.5")
        f *= 2.0
    if abs(f - 1.0) > 1e-3:
        parts.append(f"atempo={f:.5f}")
    return parts


def process_audio(
    source_wav: Path,
    destination: Path,
    *,
    sample_rate: int = 24000,
    pitch_semitones: float = 0.0,
    speed: float = 1.0,
    preset: str = "natural",
    loudness_lufs: float = -18.0,
    trim_silence: bool = True,
    output_format: str = "wav",
) -> Path:
    """Apply pitch, speed, vocal EQ/compression, loudness normalization, and encode to target format."""
    ffmpeg = FFMPEG or "ffmpeg"
    fmt = OUTPUT_FORMATS.get(output_format, OUTPUT_FORMATS["wav"])
    pitch_semitones = max(-10.0, min(10.0, float(pitch_semitones)))
    speed = max(0.6, min(1.6, float(speed)))
    loudness_lufs = max(-24.0, min(-12.0, float(loudness_lufs)))

    filters: list[str] = []

    if trim_silence:
        filters.append(
            "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-50dB,"
            "areverse,silenceremove=start_periods=1:start_silence=0.08:start_threshold=-50dB,areverse"
        )

    # Pitch shift via asetrate + compensating atempo, preserving requested speed
    pitch_ratio = 2.0 ** (pitch_semitones / 12.0)
    if abs(pitch_semitones) > 0.05:
        filters.append(f"asetrate={int(round(sample_rate * pitch_ratio))}")
        filters.append(f"aresample={sample_rate}")
        filters.extend(_atempo_chain(speed / pitch_ratio))
    elif abs(speed - 1.0) > 0.02:
        filters.extend(_atempo_chain(speed))

    preset_cfg = DSP_PRESETS.get(preset, DSP_PRESETS["natural"])
    if preset_cfg["filter"]:
        filters.append(preset_cfg["filter"])

    filters.append(f"loudnorm=I={loudness_lufs:.1f}:TP=-2.0:LRA=7")

    destination.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-nostdin",
        "-y",
        "-i",
        str(source_wav),
        "-af",
        ",".join(filters),
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        *fmt["codec_args"],
        str(destination),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        creationflags=NO_WINDOW,
    )
    if res.returncode != 0 or not destination.is_file():
        raise RuntimeError(f"FFmpeg DSP gagal: {res.stderr.strip()}")
    return destination


def concat_cues_with_gaps(cue_wavs: list[Path], destination: Path, gap_seconds: float = 0.35, sample_rate: int = 24000) -> Path:
    """Stitch multiple cue WAV files into one continuous timeline WAV with silent gaps."""
    gap_samples = max(0, int(round(gap_seconds * sample_rate)))
    silence = np.zeros(gap_samples, dtype=np.int16)
    chunks: list[np.ndarray] = []

    for idx, wav_path in enumerate(cue_wavs):
        with wave.open(str(wav_path), "rb") as w:
            if w.getframerate() != sample_rate or w.getnchannels() != 1:
                raise ValueError(f"Cue {wav_path.name} harus mono {sample_rate} Hz.")
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        chunks.append(pcm)
        if idx < len(cue_wavs) - 1 and gap_samples > 0:
            chunks.append(silence)

    merged = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(merged.tobytes())
    return destination


def wav_peaks(wav_path: Path, buckets: int = 72) -> tuple[float, list[float]]:
    """Return (duration_sec, normalized_peaks) for fast UI waveform rendering."""
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        duration = round(n / float(sr), 3) if sr else 0.0
        pcm = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if pcm.size == 0:
        return duration, [0.0] * buckets
    step = max(1, pcm.size // buckets)
    peaks = []
    for i in range(buckets):
        seg = pcm[i * step : (i + 1) * step]
        peaks.append(round(float(np.max(np.abs(seg))) if seg.size else 0.0, 3))
    return duration, peaks
