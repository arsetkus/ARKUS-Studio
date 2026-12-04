"""Offline Audio8 worker using the local Arset reference recording."""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from transformers import AutoModel, AutoProcessor

from .script_import import ARSET_PROFILE, AUDIO8_MODEL
from .script_voice import normalize_audio


@torch.inference_mode()
def synthesize(lines, destination):
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    torch.manual_seed(42)
    processor = AutoProcessor.from_pretrained(AUDIO8_MODEL, local_files_only=True, trust_remote_code=True)
    model = AutoModel.from_pretrained(AUDIO8_MODEL, local_files_only=True, trust_remote_code=True,
                                      dtype=torch.bfloat16).eval()
    reference_text = (ARSET_PROFILE / "reference.txt").read_text(encoding="utf-8").strip()
    reference = processor(text=lines[0], reference_text=reference_text,
                          reference_audio=str(ARSET_PROFILE / "reference.wav"), return_tensors="pt")
    codes, lengths = model.encode_audio(reference["reference_audio_values"], reference["reference_audio_lengths"])
    reference_codes = codes[0, :, :int(lengths[0])]
    # The codec uses float32 on CPU. Release it during autoregressive generation to reduce RAM use.
    model.__dict__["_arktts_codec"] = None

    generated = []
    for index, line in enumerate(lines):
        inputs = processor(text=line, reference_text=reference_text,
                           reference_codes=[reference_codes], return_tensors="pt")
        result = model.generate(**inputs, max_new_tokens=1024, temperature=0.8, top_p=0.95,
                                top_k=50, do_sample=True, return_dict_in_generate=True)
        if not bool(result.finished[0]) or int(result.code_lengths[0]) == 0:
            raise RuntimeError(f"Audio8 did not finish cue {index + 1}.")
        generated.append(result.codes)

    temporary = destination.parent / "raw.wav"
    for index, cue in enumerate(generated):
        waveforms, lengths = model.decode_audio(cue)
        audio = waveforms[0, :int(lengths[0])].cpu().numpy()
        if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 0.01:
            raise RuntimeError(f"Audio8 produced invalid audio for cue {index + 1}.")
        sf.write(temporary, audio, model.config.codec_sample_rate, subtype="FLOAT")
        normalize_audio(temporary, destination / f"cue-{index:03}.wav")


if __name__ == "__main__":
    synthesize(json.load(sys.stdin)["lines"], Path(sys.argv[1]))
