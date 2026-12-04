"""Tests for ARKUS Audio Studio: Minang dialect/G2P, Tutur dissection, TTS synthesis, batch queue, profiles, API routes, and ARKUS bridge."""
from __future__ import annotations

import shutil
import time
import unittest
import wave
from pathlib import Path

from audio_studio.minang import analyze_minang
from audio_studio.models import dissect_tutur_v1
from audio_studio.profiles import create_profile, delete_profile, get_profile
from audio_studio.server import BatchRequest, MinangPreviewRequest, TTSRequest, create_app
from engine.project import validate
from engine.script_import import convert_script


class TestAudioStudio(unittest.TestCase):
    def test_minang_dialect_and_ipa(self) -> None:
        padang = analyze_minang(
            "Halo teman-teman, apa kabar? Saya tidak mau pulang karena bagus sekali, harga Rp125.000.",
            dialect="padang",
            mode="auto",
        )
        self.assertIn("baa kaba", padang.minang_text.lower())
        self.assertIn("ambo indak nio", padang.minang_text.lower())
        self.assertIn("rancak bana", padang.minang_text.lower())
        self.assertIn("saratuih duo puluah limo ribu", padang.minang_text.lower())
        self.assertIn("ʔ", padang.piper_markup)
        self.assertIn("tʃ", padang.piper_markup)

        agam = analyze_minang("Saya tidak tahu kalau kanai dan pulau itu bagus.", dialect="agam", mode="auto")
        self.assertIn("denai", agam.minang_text.lower())
        self.assertIn("kane", agam.minang_text.lower())

        phonetic = analyze_minang("Duduak basamo di rumah ketek.", dialect="padang", mode="phonetic")
        self.assertIn("Duduak", phonetic.minang_text)
        self.assertIn("dˈuduəʔ", phonetic.piper_markup)

    def test_dissect_tutur(self) -> None:
        report = dissect_tutur_v1()
        self.assertTrue(report["available"])
        self.assertEqual(report["model"]["num_speakers"], 4)
        self.assertTrue(report["model"]["minang_ipa_support"]["glottal_stop_ʔ"])
        self.assertTrue(report["model"]["minang_ipa_support"]["open_mid_ɛ"])

    def test_app_routes_tts_and_batch(self) -> None:
        app = create_app()
        routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
        try:
            health = routes["/api/v1/health"]()
            self.assertTrue(health["ok"])

            voices = routes["/api/v1/voices"]()["voices"]
            self.assertTrue(any(v["id"] == "tutur-f1" and v["available"] for v in voices))

            minang_res = routes["/api/v1/dialect/minang"](
                MinangPreviewRequest(text="Rumah ini bagus sekali.", dialect="padang", mode="auto")
            )
            self.assertIn("rancak bana", minang_res["minang_text"].lower())

            # Single TTS synthesis with Minang Padang + DSP + MP3
            clip = routes["/api/v1/tts"](
                TTSRequest(
                    text="Halo semuanya, selamat datang! Makanan ini enak sekali.",
                    voice_id="tutur-f1",
                    dialect="padang",
                    dialect_mode="auto",
                    pitch_semitones=1.0,
                    speed=1.05,
                    preset="podcast",
                    format="mp3",
                )
            )
            self.assertGreater(clip["duration_sec"], 0.5)
            self.assertIn("lamak bana", clip["spoken_text"].lower())
            self.assertEqual(len(clip["peaks"]), 72)
            audio_resp = routes["/api/v1/clips/{clip_id}/audio"](clip["clip_id"], download=0)
            self.assertTrue(Path(audio_resp.path).is_file())
            self.assertGreater(Path(audio_resp.path).stat().st_size, 2000)
            shutil.rmtree(Path(clip["output_path"]).parent, ignore_errors=True)

            # Batch synthesis with SRT, VTT, and stitched WAV
            job = routes["/api/v1/tts/batch"](
                BatchRequest(
                    cues=["Apa kabar teman-teman?", "Rumah ini bagus sekali dan bersih."],
                    voice_id="tutur-m1",
                    dialect="padang",
                    gap_seconds=0.25,
                )
            )
            job_id = job["job_id"]
            for _ in range(60):
                current = routes["/api/v1/jobs/{job_id}"](job_id)
                if current["status"] in ("completed", "failed", "cancelled"):
                    job = current
                    break
                time.sleep(0.25)
            self.assertEqual(job["status"], "completed", job)
            manifest = job["manifest"]
            self.assertEqual(len(manifest["cues"]), 2)
            self.assertGreater(manifest["total_duration_sec"], 1.0)

            stitched_resp = routes["/api/v1/jobs/{job_id}/stitched"](job_id, download=0)
            stitched_bytes = Path(stitched_resp.path).read_bytes()
            self.assertEqual(stitched_bytes[:4], b"RIFF")

            srt_resp = routes["/api/v1/jobs/{job_id}/subtitles.{ext}"](job_id, "srt")
            self.assertIn("-->", Path(srt_resp.path).read_text(encoding="utf-8"))
            shutil.rmtree(Path(stitched_resp.path).parent, ignore_errors=True)
        finally:
            app.state.engine.shutdown()

    def test_profile_lifecycle_and_arkus_bridge(self) -> None:
        sample_wav = Path("demos/assets/narration/01-brand.wav")
        if not sample_wav.is_file():
            sample_wav = Path(".runtime/voice-clone/reference.wav")
        wav_bytes = sample_wav.read_bytes()
        pid = "test-unit-profile"
        delete_profile(pid)
        try:
            prof = create_profile(
                profile_id=pid,
                name="Unit Test Voice",
                reference_text="Ini adalah contoh rekaman suara untuk pengujian profil.",
                audio_bytes=wav_bytes,
                filename="sample.wav",
                dialect_hint="padang",
            )
            self.assertEqual(prof["id"], pid)
            self.assertGreaterEqual(prof["duration_sec"], 1.5)
            with wave.open(prof["reference_wav"], "rb") as w:
                self.assertEqual(w.getframerate(), 24000)
                self.assertEqual(w.getnchannels(), 1)
            self.assertIsNotNone(get_profile(pid))
        finally:
            delete_profile(pid)

        res = convert_script(
            "# Uji Integrasi\n\n## Pembuka\n\nHalo teman-teman, rumah ini bagus sekali.",
            voice="audio-studio:tutur-f1",
            dialect="padang",
        )
        project = res["project"]
        validate(project)
        audio_layers = [l for s in project["scenes"] for l in s["layers"] if l["type"] == "audio"]
        self.assertEqual(len(audio_layers), 1)
        gen_folder = Path("assets") / Path(audio_layers[0]["src"]).parent
        shutil.rmtree(gen_folder, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
