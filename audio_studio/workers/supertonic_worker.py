"""One-shot Supertonic-3 worker for Audio Studio."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from supertonic import TTS


def main() -> None:
    req = json.load(sys.stdin)
    model = TTS(
        model="supertonic-3",
        model_dir=Path(req["model_dir"]),
        auto_download=False,
        intra_op_num_threads=4,
        inter_op_num_threads=1,
    )
    style = model.get_voice_style(req["style"])
    samples, _ = model.synthesize(
        req["text"],
        voice_style=style,
        lang="id",
        speed=float(req.get("speed", 1.0)),
        total_steps=int(req.get("steps", 10)),
    )
    out = Path(req["output_wav"])
    out.parent.mkdir(parents=True, exist_ok=True)
    model.save_audio(samples, out)


if __name__ == "__main__":
    main()
