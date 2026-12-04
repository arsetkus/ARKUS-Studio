"""Tutur Model Replacement Workshop: guided dataset & Piper ONNX training bundle builder."""
from __future__ import annotations

import json
import subprocess
import uuid
import zipfile
from pathlib import Path
from typing import Any

from .config import FFMPEG, NO_WINDOW, WORKSHOP_DIR
from .engines import AudioEngine

TRAINING_PROMPTS_ID_MINANG = [
    ("001", "Halo semuanya, selamat datang di saluran video kami hari ini."),
    ("002", "Mari kita bahas topik menarik ini dengan santai dan jelas."),
    ("003", "Harga produk ini seratus dua puluh lima ribu rupiah saja."),
    ("004", "Jangan lupa periksa hasil render sebelum diunggah ke YouTube."),
    ("005", "Sistem ini berjalan langsung di komputer lokal tanpa koneksi internet."),
    ("006", "Salamaik datang dunsanak sadonyo, baa kaba hari ko?"),
    ("007", "Ambo indak nio pulang capek, karano kito masih banyak karajo."),
    ("008", "Rumah gadang tu rancak bana, barasiah, jo sajuak udaronyo."),
    ("009", "Pitih di saketek indak baa doh, nan pantiang ati sanang selalu."),
    ("010", "Kito duduak basamo di lapau sambia minum kopi angek."),
    ("011", "Aia janiah di batang aia tu masih tarang jo barasiah."),
    ("012", "Bisuak pagi awak ka barangkek ka Bukittinggi jo kawan-kawan."),
]

TRAIN_SCRIPT_TEMPLATE = '''"""Fine-tune Piper VITS (Tutur architecture) on your custom voice dataset."""
import importlib.util
import subprocess
import sys
import urllib.request
from pathlib import Path
from huggingface_hub import hf_hub_download

CORE_PYX = "https://raw.githubusercontent.com/OHF-Voice/piper1-gpl/v1.8.0/src/piper/train/vits/monotonic_align/core.pyx"

def build_monotonic_align():
    pkg = Path(importlib.util.find_spec("piper").submodule_search_locations[0]) / "train/vits/monotonic_align"
    if list((pkg / "monotonic_align").glob("core*.so")):
        return
    urllib.request.urlretrieve(CORE_PYX, pkg / "core.pyx")
    subprocess.run([str(Path(sys.executable).parent / "cythonize"), "-i", "core.pyx"], cwd=pkg, check=True)
    (pkg / "monotonic_align").mkdir(exist_ok=True)
    for so in pkg.glob("core*.so"):
        so.rename(pkg / "monotonic_align" / so.name)

def main():
    build_monotonic_align()
    base = hf_hub_download(
        "rhasspy/piper-checkpoints",
        "en/en_US/libritts_r/medium/best.ckpt",
        repo_type="dataset",
        local_dir="base_ckpt",
    )
    import piper.train.__main__ as cli
    cli._DEFAULT_CALLBACKS[:] = [c for c in cli._DEFAULT_CALLBACKS if getattr(c, "monitor", None) != "val_mos"]
    sys.argv = [
        "piper.train", "fit",
        "--data.voice_name", "{voice_name}",
        "--data.csv_path", "train.csv",
        "--data.audio_dir", "wavs",
        "--data.espeak_voice", "id",
        "--data.cache_dir", "cache",
        "--data.config_path", "config.json",
        "--data.batch_size", "16",
        "--model.sample_rate", "22050",
        "--model.num_speakers", "1",
        "--model.warmstart_ckpt", base,
        "--model.mos_metric", "none",
        "--trainer.max_epochs", "400",
        "--trainer.default_root_dir", "run",
    ]
    cli.main()

if __name__ == "__main__":
    main()
'''

EXPORT_SCRIPT_TEMPLATE = '''"""Export trained Piper checkpoint to int8-quantized ONNX (Tutur format)."""
import functools
import runpy
import shutil
import sys
import numpy as np
import onnx
import torch
from onnx import helper, numpy_helper

CKPT = "run/lightning_logs/version_0/checkpoints/last.ckpt"
OUT = "{voice_name}.onnx"

torch.onnx.export = functools.partial(torch.onnx.export, dynamo=False)
sys.argv = ["export_onnx", "--checkpoint", CKPT, "--output-file", "fp32.onnx"]
runpy.run_module("piper.train.export_onnx", run_name="__main__")

m = onnx.load("fp32.onnx")
g = m.graph
keep, nodes = [], []
for init in g.initializer:
    w = numpy_helper.to_array(init)
    if w.dtype != np.float32 or w.ndim < 2 or w.size < 4096:
        keep.append(init)
        continue
    axis = 1 if any(n.op_type == "MatMul" and init.name in n.input for n in g.node) else 0
    scale = np.maximum(np.abs(w).max(axis=tuple(i for i in range(w.ndim) if i != axis)), 1e-12) / 127
    shape = [1] * w.ndim
    shape[axis] = -1
    q = np.clip(np.round(w / scale.reshape(shape)), -127, 127).astype(np.int8)
    keep += [numpy_helper.from_array(q, init.name + "_q"), numpy_helper.from_array(scale, init.name + "_s")]
    nodes.append(helper.make_node("DequantizeLinear", [init.name + "_q", init.name + "_s"], [init.name], axis=axis))
del g.initializer[:]
g.initializer.extend(keep)
for n in reversed(nodes):
    g.node.insert(0, n)
onnx.save(m, OUT)
shutil.copy("config.json", OUT + ".json")
print("Exported:", OUT, "and", OUT + ".json")
'''


def _resample_22050(src: Path, dst: Path) -> None:
    ffmpeg = FFMPEG or "ffmpeg"
    subprocess.run(
        [ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(src), "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
        check=True,
        creationflags=NO_WINDOW,
    )


def build_training_bundle(
    engine: AudioEngine,
    *,
    voice_name: str,
    source_voice_id: str | None = None,
    custom_clips: list[tuple[str, bytes, str]] | None = None,
    use_minang_prompts: bool = True,
    max_prompts: int = 8,
) -> dict[str, Any]:
    """Build a ready-to-train Piper/Tutur dataset & training bundle (.zip).

    Either synthesizes synthetic teacher clips from a Voice Profile (e.g. Audio8 'Suara Saya'
    using the exact same philosophy as Tutur's VoxCPM2 teacher pipeline) OR packages user-recorded clips.
    """
    slug = "".join(c for c in voice_name.lower() if c.isalnum() or c in "_-") or "custom-tutur"
    bundle_id = uuid.uuid4().hex[:12]
    bundle_dir = WORKSHOP_DIR / f"{slug}-{bundle_id}"
    wavs_dir = bundle_dir / "wavs"
    wavs_dir.mkdir(parents=True, exist_ok=True)

    rows: list[str] = []
    if custom_clips:
        for idx, (fname, data, transcript) in enumerate(custom_clips):
            raw = bundle_dir / f"raw_{idx}_{Path(fname).name}"
            raw.write_bytes(data)
            out_name = f"clip-{idx:03}.wav"
            _resample_22050(raw, wavs_dir / out_name)
            raw.unlink(missing_ok=True)
            rows.append(f"{out_name}|{slug}|{transcript.strip()}\n")
    elif source_voice_id:
        prompts = TRAINING_PROMPTS_ID_MINANG if use_minang_prompts else TRAINING_PROMPTS_ID_MINANG[:5]
        for pid, text in prompts[: max(1, min(len(prompts), max_prompts))]:
            tmp_wav = bundle_dir / f"tmp-{pid}.wav"
            out_name = f"clip-{pid}.wav"
            engine.synthesize_to_path(
                text=text,
                voice_id=source_voice_id,
                destination=tmp_wav,
                dialect="id",
                output_format="wav",
            )
            _resample_22050(tmp_wav, wavs_dir / out_name)
            tmp_wav.unlink(missing_ok=True)
            rows.append(f"{out_name}|{slug}|{text}\n")
    else:
        raise ValueError("Sertakan source_voice_id atau custom_clips untuk membangun dataset workshop.")

    (bundle_dir / "train.csv").write_text("".join(rows), encoding="utf-8")
    (bundle_dir / "train_tutur_custom.py").write_text(TRAIN_SCRIPT_TEMPLATE.format(voice_name=slug), encoding="utf-8")
    (bundle_dir / "export_tutur_int8.py").write_text(EXPORT_SCRIPT_TEMPLATE.format(voice_name=slug), encoding="utf-8")
    readme = (
        f"# Tutur Custom Voice Bundle: {slug}\n\n"
        "Pipeline ini mengikuti arsitektur https://github.com/faisalburhanudin/tutur.\n\n"
        "## Langkah Training (GPU / Google Colab / Linux)\n"
        "1. `pip install piper-tts[train]==1.8.0 huggingface_hub onnx cython numpy soundfile`\n"
        "2. `python train_tutur_custom.py`\n"
        "3. `python export_tutur_int8.py`\n"
        f"4. Unggah `{slug}.onnx` dan `{slug}.onnx.json` ke tab **Model Kustom Tutur** di ARKUS Audio Studio.\n"
    )
    (bundle_dir / "README.md").write_text(readme, encoding="utf-8")

    zip_path = WORKSHOP_DIR / f"{slug}-{bundle_id}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(bundle_dir))

    return {
        "bundle_id": f"{slug}-{bundle_id}",
        "voice_name": slug,
        "clip_count": len(rows),
        "zip_path": str(zip_path),
        "download_url": f"/api/v1/workshop/bundles/{slug}-{bundle_id}.zip",
    }
