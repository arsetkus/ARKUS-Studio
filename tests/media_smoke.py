"""Check video layers and HEVC against actual local MP4 streams."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.project import ASSETS, load
from engine.render import RUNTIME, describe_file, render


def main():
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="media-check-", dir=ASSETS) as media:
        original = ROOT / "output" / "upstream" / "hello-cpu.mp4"
        clip = Path(media) / "sample.mp4"
        shutil.copyfile(original, clip)
        project = load(ROOT / "projects-example" / "bumper.json")
        project.update(project="Video and audio layer smoke", resolution={"width":640,"height":360}, duration=2)
        project["scenes"] = [{"duration":2, "transition":"cut", "layers":[
            {"type":"video","src":clip.relative_to(ASSETS).as_posix(), "x":0, "y":0,
             "width":1,"height":1,"fit":"stretch","offset":1},
            {"type":"audio","src":"audio/brand.wav","offset":2,"volume":.6},
            {"type":"subtitle","content":"Source video + separate audio track", "start":.2,"end":1.8}
        ]}]
        with tempfile.TemporaryDirectory(prefix="media-output-", dir=RUNTIME) as stage:
            for encoder in ("software", "qsv"):
                project["export"] = {"format":"mp4","codec":"h265","encoder":encoder}
                output = Path(stage) / f"hevc-{encoder}.mp4"
                render(project, output)
                video,audio = describe_file(output,count=True)["streams"]
                assert video["codec_name"] == "hevc" and int(video["nb_read_frames"]) == 60
                assert audio["codec_name"] == "aac" and abs(float(audio["duration"])-2) < .05
                print(json.dumps({"status":"PASS","codec":"hevc","encoder":encoder,"frames":60,
                                  "audio":"aac","video_layer":"upstream sample"}), flush=True)


if __name__ == "__main__":
    main()
