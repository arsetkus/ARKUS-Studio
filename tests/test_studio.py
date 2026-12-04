"""End-to-end tests for ARKUS Creative Studio (LLM Producer + Gaps + Audio Studio + Video Engine)."""
from __future__ import annotations

import shutil
import time
import unittest
from pathlib import Path

from engine.project import ASSETS
from engine.render import describe_file
from studio.config import CONFIG_FILE, OUTPUT_DIR, SESSIONS_DIR
from studio.server import (
    AllSettingsRequest,
    AutoVisualRequest,
    ChatRequest,
    PlanRequest,
    ProduceRequest,
    SeriesSaveRequest,
    TestProviderRequest,
    VoicePreviewRequest,
    create_app,
)


class TestCreativeStudio(unittest.TestCase):
    def test_chat_gaps_auto_visual_and_end_to_end_production(self) -> None:
        app = create_app()
        routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
        created_assets: list[Path] = []
        session_id: str | None = None
        job_id: str | None = None
        voice_clip_dir: Path | None = None

        try:
            health = routes["/api/studio/health"]()
            self.assertTrue(health["ok"])
            self.assertTrue(health["video_ready"])

            boot = routes["/api/studio/bootstrap"]()
            self.assertGreaterEqual(len(boot["formats"]), 3)
            self.assertGreaterEqual(len(boot["moods"]), 5)
            self.assertTrue(any(v["id"] == "tutur-f1" for v in boot["voices"]))

            # 1. Discuss initial idea with AI Producer
            chat1 = routes["/api/studio/chat"](
                ChatRequest(
                    message="Buatkan video TikTok promosi kedai kopi hangat kekinian",
                    history=[],
                    plan={},
                )
            )
            self.assertTrue(chat1["ok"])
            session_id = chat1["session_id"]
            plan = chat1["plan"]
            self.assertEqual(plan["format"], "portrait")
            self.assertGreaterEqual(len(plan["shots"]), 3)
            self.assertFalse(chat1["gaps"]["ready"])
            self.assertGreater(chat1["gaps"]["blocking_count"], 0)

            # 2. Iterative discussion: switch to Minang dialect & shorten to 3 shots
            chat2 = routes["/api/studio/chat"](
                ChatRequest(
                    session_id=session_id,
                    message="Pakai dialek Minang Padang dan persingkat videonya",
                    history=[
                        {"role": "user", "content": "Buatkan video TikTok promosi kedai kopi"},
                        {"role": "assistant", "content": chat1["reply"]},
                    ],
                    plan=plan,
                )
            )
            plan = chat2["plan"]
            self.assertEqual(plan["dialect"], "padang")
            self.assertEqual(len(plan["shots"]), 3)

            # 3. Check voice cloning gap when user asks for "Suara Saya"
            plan_clone = {**plan, "voice_id": "voice-clone-needed"}
            gaps_clone = routes["/api/studio/gaps"](PlanRequest(plan=plan_clone))
            self.assertTrue(any(g["kind"] == "voice_profile" for g in gaps_clone["gaps"]["gaps"]))

            # 4. Audition one shot voice via Audio Studio
            preview_voice = routes["/api/studio/voice/preview"](
                VoicePreviewRequest(
                    text="Halo teman-teman, kopi ini enak sekali!",
                    voice_id="tutur-f1",
                    dialect="padang",
                    mood=plan["mood"],
                )
            )
            self.assertTrue(preview_voice["ok"])
            self.assertGreater(preview_voice["duration_sec"], 0.4)
            clip_resp = routes["/api/studio/clips/{clip_id}/audio"](preview_voice["clip_id"])
            voice_clip_dir = Path(clip_resp.path).parent
            self.assertTrue(Path(clip_resp.path).is_file())

            # 5. Fill missing shot visuals using Auto Visual Card Generator (except last shot text_only)
            for idx, shot in enumerate(plan["shots"]):
                if idx == len(plan["shots"]) - 1:
                    shot["visual_mode"] = "text_only"
                    continue
                res_vis = routes["/api/studio/auto-visual"](
                    AutoVisualRequest(
                        title=shot["title"],
                        visual_description=shot["visual_description"],
                        mood=plan["mood"],
                        format=plan["format"],
                        shot_index=idx,
                    )
                )
                self.assertTrue(res_vis["ok"])
                src = res_vis["asset"]["src"]
                created_assets.append((ASSETS / src).parent)
                shot["asset_src"] = src
                shot["asset_kind"] = "image"
                shot["visual_mode"] = "card"

            gaps_ready = routes["/api/studio/gaps"](PlanRequest(plan=plan))
            self.assertTrue(gaps_ready["gaps"]["ready"], gaps_ready["gaps"])

            # 6. Produce final preview MP4 (Audio Studio + Video Engine combined)
            prod = routes["/api/studio/produce"](ProduceRequest(plan=plan, preview=True))
            job_id = prod["job"]["job_id"]
            job = prod["job"]
            for _ in range(180):
                current = routes["/api/studio/jobs/{job_id}"](job_id)["job"]
                if current["status"] in {"completed", "failed", "cancelled"}:
                    job = current
                    break
                time.sleep(0.3)

            self.assertEqual(job["status"], "completed", job)
            video_resp = routes["/api/studio/jobs/{job_id}/video"](job_id, download=0)
            out_mp4 = Path(video_resp.path)
            self.assertTrue(out_mp4.is_file())
            probe = describe_file(out_mp4, count=True)
            streams = {s["codec_type"]: s for s in probe["streams"]}
            self.assertIn("video", streams)
            self.assertIn("audio", streams)
            self.assertGreater(int(streams["video"]["nb_read_frames"]), 30)
        finally:
            app.state.jobs.shutdown()
            app.state.audio_engine.shutdown()
            for folder in created_assets:
                shutil.rmtree(folder, ignore_errors=True)
            if voice_clip_dir and voice_clip_dir.is_dir():
                shutil.rmtree(voice_clip_dir, ignore_errors=True)
            if session_id:
                (SESSIONS_DIR / f"{session_id}.json").unlink(missing_ok=True)
            if job_id:
                (OUTPUT_DIR / f"{job_id}.mp4").unlink(missing_ok=True)

    def test_external_ai_settings_and_masking(self) -> None:
        app = create_app()
        routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
        prev_cfg = CONFIG_FILE.read_text(encoding="utf-8") if CONFIG_FILE.is_file() else None
        try:
            saved = routes["/api/studio/settings"](
                AllSettingsRequest(
                    llm={"provider": "groq", "base_url": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile", "api_key": "secret-llm"},
                    audio={"provider": "elevenlabs", "label": "Suara Eleven", "voice_id": "21m00Tcm4TlvDq8ikWAM", "api_key": "secret-aud"},
                    video={"provider": "custom_http", "base_url": "http://127.0.0.1:9000/generate", "model": "wan2.1"},
                )
            )
            self.assertTrue(saved["ok"])
            self.assertEqual(saved["settings"]["llm"]["api_key"], "")
            self.assertTrue(saved["settings"]["llm"]["has_api_key"])
            self.assertTrue(saved["settings"]["audio"]["has_api_key"])

            boot = routes["/api/studio/bootstrap"]()
            self.assertTrue(boot["external"]["audio_enabled"])
            self.assertTrue(boot["external"]["video_enabled"])
            self.assertTrue(any(v["id"] == "external:elevenlabs" for v in boot["voices"]))

            test_res = routes["/api/studio/settings/test"](
                TestProviderRequest(section="llm", config={"provider": "builtin"})
            )
            self.assertTrue(test_res["ok"])

            missing_key = routes["/api/studio/settings/test"](
                TestProviderRequest(section="llm", config={"provider": "gemini", "api_key": ""})
            )
            # Clear saved key first to verify missing-key error
            routes["/api/studio/settings"](
                AllSettingsRequest(llm={"provider": "gemini", "clear_api_key": True})
            )
            missing_key = routes["/api/studio/settings/test"](
                TestProviderRequest(section="llm", config={"provider": "gemini", "api_key": ""})
            )
            self.assertFalse(missing_key["ok"])
            self.assertIn("API key", missing_key["message"])

            from studio.llm import _normalize_openai_base
            self.assertEqual(_normalize_openai_base("http://127.0.0.1:11434"), "http://127.0.0.1:11434/v1")
            self.assertEqual(_normalize_openai_base("https://api.groq.com/openai/v1/chat/completions"), "https://api.groq.com/openai/v1")
        finally:
            app.state.jobs.shutdown()
            app.state.audio_engine.shutdown()
            if prev_cfg is None:
                CONFIG_FILE.unlink(missing_ok=True)
            else:
                CONFIG_FILE.write_text(prev_cfg, encoding="utf-8")

    def test_series_brief_and_reusable_properties(self) -> None:
        app = create_app()
        routes = {r.path: r.endpoint for r in app.routes if hasattr(r, "endpoint")}
        created_series_id: str | None = None
        session_id: str | None = None
        try:
            boot = routes["/api/studio/bootstrap"]()
            arkus_series = next((s for s in boot["series"] if s["series_id"] == "arkus-keluarga-podcast"), None)
            self.assertIsNotNone(arkus_series)
            self.assertTrue(any(c["name"] == "Arkus" for c in arkus_series.get("characters", [])))

            saved = routes["/api/studio/series"](
                SeriesSaveRequest(
                    series={
                        "name": "Test Keluarga Serial",
                        "brief": "Serial diskusi keluarga ringan setiap pekan.",
                        "audience": "Orang tua muda",
                        "opening_phrase": "Halo Ayah Bunda!",
                        "closing_phrase": "Sampai jumpa minggu depan!",
                        "format": "landscape",
                        "mood": "cinematic",
                        "pace": "relaxed",
                        "voice_id": "tutur-f1",
                        "dialect": "id",
                        "bgm": "audio/brand.wav",
                        "brand_name": "Keluarga Kita",
                        "logo_src": "art/orbit.jpg",
                        "cover_src": "art/orbit.jpg",
                        "closing_src": "art/cycle.png",
                        "characters": [
                            {
                                "id": "tokoh-arkus",
                                "name": "Arkus",
                                "role": "Host Utama",
                                "personality": "Hangat dan bijak",
                                "photo_src": "art/velocity.jpg",
                                "voice_id": "tutur-m1",
                            },
                            {
                                "id": "tokoh-sari",
                                "name": "Sari",
                                "role": "Co-Host",
                                "personality": "Ceria dan praktis",
                                "photo_src": "art/north-ridge.jpg",
                                "voice_id": "tutur-f1",
                            },
                        ],
                    }
                )
            )
            self.assertTrue(saved["ok"])
            created_series_id = saved["series"]["series_id"]
            plan_defaults = saved["plan_defaults"]
            self.assertEqual(plan_defaults["series_id"], created_series_id)
            self.assertEqual(plan_defaults["logo_src"], "art/orbit.jpg")
            self.assertEqual(len(plan_defaults["characters"]), 2)

            chat = routes["/api/studio/chat"](
                ChatRequest(
                    message="Episode 1 tentang cara menemani anak belajar di rumah",
                    history=[],
                    plan=plan_defaults,
                )
            )
            session_id = chat["session_id"]
            ep_plan = chat["plan"]
            self.assertEqual(ep_plan["format"], "landscape")
            self.assertEqual(ep_plan["bgm"], "audio/brand.wav")
            self.assertEqual(ep_plan["logo_src"], "art/orbit.jpg")
            self.assertIn("Halo Ayah Bunda!", ep_plan["shots"][0]["dialogue"])
            self.assertIn("Sampai jumpa minggu depan!", ep_plan["shots"][-1]["dialogue"])
            # Reusable cover and closing visuals auto-attached, and middle shot gets character photo
            self.assertEqual(ep_plan["shots"][0]["asset_src"], "art/orbit.jpg")
            self.assertEqual(ep_plan["shots"][1]["character_id"], "tokoh-sari")
            self.assertEqual(ep_plan["shots"][1]["asset_src"], "art/north-ridge.jpg")
            self.assertEqual(ep_plan["shots"][-1]["asset_src"], "art/cycle.png")

            # Verify multi-character compilation produces valid storyboard without error
            from studio.compiler import compile_plan_to_project
            compiled = compile_plan_to_project(ep_plan, app.state.audio_engine)
            self.assertEqual(len(compiled["scenes"]), len(ep_plan["shots"]))
            voice_dirs = {
                Path(layer["src"]).parent
                for sc in compiled["scenes"]
                for layer in sc["layers"]
                if layer["type"] == "audio" and layer["src"].startswith("generated-voice/")
            }
            for vd in voice_dirs:
                shutil.rmtree(ASSETS / vd, ignore_errors=True)
        finally:
            if created_series_id:
                routes["/api/studio/series/{series_id}"](created_series_id)
            if session_id:
                (SESSIONS_DIR / f"{session_id}.json").unlink(missing_ok=True)
            app.state.jobs.shutdown()
            app.state.audio_engine.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
