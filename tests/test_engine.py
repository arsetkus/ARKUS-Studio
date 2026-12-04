"""Comprehensive unit and integration tests for ARKUS Video Engine."""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.native_adapter import to_native
from engine.project import ASSETS, ProjectError, decode, is_native_resolution, load, summary, validate
from engine.render import RUNTIME, build_global_audio, describe_file, ease_expr, interpolate, render, render_frame, wrap_text
from engine.script_import import convert_script, parse_script, read_script
from engine.script_visuals import scene_illustration, scene_visual


def base_project(**overrides):
    data = {
        "schemaVersion": 1,
        "project": "Unit Test Project",
        "resolution": {"width": 640, "height": 360},
        "fps": 30,
        "export": {"format": "mp4", "codec": "h264", "encoder": "software"},
        "scenes": [
            {
                "name": "Scene 1",
                "duration": 2.0,
                "transition": "cut",
                "layers": [
                    {"type": "text", "content": "Hello ARKUS", "x": 0.1, "y": 0.2, "size": 0.08}
                ],
            }
        ],
    }
    data.update(overrides)
    return data


class ProjectValidationTests(unittest.TestCase):
    def test_demos_and_examples_validate(self):
        for folder in (ROOT / "demos", ROOT / "projects-example"):
            for path in folder.glob("*.json"):
                proj = load(path)
                self.assertGreater(summary(proj)["frames"], 0, path.name)

    def test_duplicate_keys_rejected(self):
        with self.assertRaises(ProjectError):
            decode(b'{"a": 1, "a": 2}')

    def test_odd_dimensions_rejected(self):
        proj = base_project(resolution={"width": 641, "height": 360})
        with self.assertRaises(ProjectError) as ctx:
            validate(proj)
        self.assertEqual(ctx.exception.location, "$.resolution")

    def test_image_opacity_keyframes_allowed(self):
        proj = base_project()
        proj["scenes"][0]["layers"].append({
            "type": "image",
            "src": "art/orbit.jpg",
            "x": 0, "y": 0, "width": 1, "height": 1,
            "opacity": 0.8,
            "keyframes": [{"time": 0, "opacity": 0.2}, {"time": 1.5, "opacity": 1.0, "scale": 1.1, "easing": "easeOut"}],
        })
        validated = validate(proj)
        self.assertEqual(validated["scenes"][0]["layers"][1]["opacity"], 0.8)

    def test_path_traversal_rejected(self):
        proj = base_project()
        proj["scenes"][0]["layers"].append({"type": "image", "src": "../README.md", "width": 1, "height": 1})
        with self.assertRaises(ProjectError) as ctx:
            validate(proj)
        self.assertEqual(ctx.exception.code, "invalid_asset")

    def test_native_resolution_checks(self):
        self.assertTrue(is_native_resolution(1920, 1080))
        self.assertTrue(is_native_resolution(1280, 720))
        self.assertTrue(is_native_resolution(1080, 1920))
        self.assertTrue(is_native_resolution(1080, 1080))
        self.assertFalse(is_native_resolution(1000, 700))


class RenderMathAndCompositionTests(unittest.TestCase):
    def test_easing_and_interpolation(self):
        self.assertIn("if(lt(", ease_expr("p", "easeInOut"))
        layer = {
            "start": 0.5,
            "x": 0.1,
            "easing": "easeOut",
            "keyframes": [{"time": 0, "x": 0.1}, {"time": 1.0, "x": 0.8, "easing": "easeInOut"}],
        }
        expr = interpolate(layer, "x", 0.0)
        self.assertIn("if(lt(t,1.5)", expr)

    def test_word_wrap(self):
        wrapped = wrap_text("Satu dua tiga empat lima enam tujuh delapan", Path("missing.ttf"), 30, 180)
        self.assertGreater(len(wrapped.splitlines()), 1)

    def test_global_audio_ducking_graph(self):
        RUNTIME.mkdir(exist_ok=True)
        proj = base_project(
            audioDucking=True,
            audio=[{"type": "audio", "src": "audio/brand.wav", "volume": 0.6, "fadeIn": 0.2, "fadeOut": 0.2, "role": "music"}],
        )
        proj["scenes"][0]["layers"].append(
            {"type": "audio", "src": "audio/brand.wav", "start": 0.2, "end": 1.5, "role": "voice"}
        )
        with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
            folder = Path(tmp)
            build_global_audio(proj, 2.0, folder)
            graph = (folder / "audio_graph.txt").read_text(encoding="utf-8")
            self.assertIn("sidechaincompress", graph)
            self.assertIn("afade=t=in", graph)

    def test_render_xfade_rich_shapes_counter_and_frame_preview(self):
        RUNTIME.mkdir(exist_ok=True)
        proj = base_project(
            scenes=[
                {
                    "name": "S1",
                    "duration": 1.5,
                    "transition": "cut",
                    "layers": [
                        {"type": "shape", "kind": "circle", "x": 0.1, "y": 0.1, "width": 0.25, "height": 0.4,
                         "color": "#F4C66C", "opacity": 0.75, "animation": "fadeIn"},
                        {"type": "counter", "from": 0, "to": 500, "content": "Rp {value}K",
                         "easing": "easeOut", "x": 0.5, "y": 0.4, "size": 0.12, "align": "center"},
                    ],
                },
                {
                    "name": "S2",
                    "duration": 1.5,
                    "transition": "slideLeft",
                    "transitionDuration": 0.3,
                    "layers": [
                        {"type": "image", "src": "art/orbit.jpg", "x": 0, "y": 0, "width": 1, "height": 1,
                         "zoom": 0.85, "opacity": 0.9},
                        {"type": "text", "content": "Teks panjang yang otomatis terbungkus rapi di layar",
                         "x": 0.5, "y": 0.4, "align": "center", "maxWidth": 0.55, "shadow": True,
                         "boxColor": "#101015", "boxOpacity": 0.75},
                    ],
                },
            ]
        )
        with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
            out_mp4 = Path(tmp) / "out.mp4"
            out_png = Path(tmp) / "frame.png"
            stats = render(proj, out_mp4)
            self.assertEqual(stats["frames"], 90)
            probe = describe_file(out_mp4, count=True)
            video = next(s for s in probe["streams"] if s["codec_type"] == "video")
            self.assertEqual(int(video["nb_read_frames"]), 90)
            frame_info = render_frame(proj, 2.0, out_png)
            self.assertTrue(out_png.is_file())
            self.assertEqual(out_png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(frame_info["width"], 640)


class NativeAdapterTests(unittest.TestCase):
    def test_to_native_translates_media_and_audio(self):
        proj = base_project(audioDucking=True)
        proj["scenes"][0]["layers"].extend([
            {"type": "image", "src": "art/orbit.jpg", "x": 0, "y": 0, "width": 1, "height": 1, "zoom": 1.1},
            {"type": "subtitle", "content": "Halo", "start": 0.1, "end": 1.5},
            {"type": "counter", "from": 1, "to": 10, "content": "{value}%", "x": 0.2, "y": 0.3},
            {"type": "audio", "src": "audio/brand.wav", "start": 0, "end": 2.0, "role": "music"},
        ])
        native_json = to_native(proj)
        self.assertIn("art/orbit.jpg", native_json["media"]["images"])
        self.assertIn("audio/brand.wav", native_json["media"]["audio"])
        self.assertEqual(len(native_json["audio"]), 1)
        types = [l["type"] for l in native_json["scenes"][0]["layers"]]
        self.assertEqual(types, ["text", "image", "text", "counter"])


class ScriptImportAndVisualTests(unittest.TestCase):
    def test_markdown_and_themes(self):
        title, sections = parse_script("# Judul Utama\n\n## Pembuka\n\nKalimat pertama. Kalimat kedua.")
        self.assertEqual(title, "Judul Utama")
        self.assertEqual(len(sections), 1)
        res = convert_script("# Uji Tema\n\n## Bab 1\n\nParagraf pendek untuk uji tema.", voice="none", theme="ocean")
        self.assertEqual(res["project"]["scenes"][0]["background"], "#0D1A2A")
        self.assertTrue(res["project"]["audioDucking"])

    def test_docx_rejects_xml_entity(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as arc:
            arc.writestr("word/document.xml", "<!DOCTYPE foo><w:document/>")
        with self.assertRaises(ProjectError):
            read_script(buf.getvalue(), ".docx")

    def test_visual_matching(self):
        self.assertEqual(scene_illustration("Layang-layang", "Gaya Angkat", "Angin mengangkat sayap"), "art/kite/lift.png")
        src, kind = scene_visual("Siklus Air", "Penguapan", "Air menguap ke awan")
        self.assertEqual((src, kind), ("art/cycle.png", "image"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
