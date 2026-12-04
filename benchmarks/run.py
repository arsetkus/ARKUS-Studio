import csv
import json
from datetime import datetime
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from engine.project import ProjectError, ROOT
from engine.render import RUNTIME, describe_file, render

CASES = [(1280, 720, 30, 10), (1920, 1080, 30, 30), (1920, 1080, 60, 30),
         (1080, 1920, 30, 30), (1920, 1080, 30, 60)]


def workload(width, height, fps, duration, encoder):
    return {
        "schemaVersion": 1, "project": "ARKUS baseline", "resolution": {"width": width, "height": height},
        "fps": fps, "export": {"format": "mp4", "codec": "h264", "encoder": encoder},
        "scenes": [{"duration": duration, "background": "#121722", "layers": [
            {"type": "shape", "x": .08, "y": .15, "width": .84, "height": .7,
             "style": "stroke", "color": "#475570"},
            {"type": "shape", "x": .11, "y": .23, "width": .14, "height": .012, "color": "#FFCD56"},
            {"type": "text", "content": "ARKUS / BASELINE", "font": "bold", "x": .11, "y": .33,
             "size": .079, "keyframes": [{"time": 0, "x": .11}, {"time": duration/2, "x": .24},
                                        {"time": duration, "x": .11}]},
            {"type": "text", "content": f"{width} x {height}  /  {fps} FPS", "font": "mono",
             "x": .11, "y": .51, "size": .042, "color": "#B5C4DE"},
            {"type": "text", "content": "LOCAL COMPOSITION", "x": .11, "y": .64,
             "size": .035, "color": "#FFCD56", "animation": "rise"},
        ]}],
    }


def write_results(result):
    folder = ROOT / "benchmarks"
    rows = result["runs"]
    keys = list(dict.fromkeys(key for row in rows for key in row))
    (folder / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    with (folder / "results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def benchmark(repeats=3, progress=lambda row: None):
    result = {"date": datetime.now().astimezone().isoformat(), "workload": "ARKUS baseline v1",
              "composition": "ffmpeg-cpu",
              "runs": []}
    if (ROOT/"benchmarks"/"native-results.json").is_file():
        result["native_results"] = "native-results.json"
    if (ROOT/"benchmarks"/"gpu-telemetry.json").is_file():
        result["additional_gpu_telemetry"] = "gpu-telemetry.json"
    RUNTIME.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="benchmark-", dir=RUNTIME) as directory:
        target = Path(directory) / "baseline.mp4"
        for case, repeat, encoder in product(CASES, range(1, repeats + 1), ("software", "qsv")):
            width, height, fps, duration = case
            row = {"width": width, "height": height, "fps": fps, "duration": duration,
                   "backend": "ffmpeg-cpu", "encoder": encoder, "repeat": repeat,
                   "gpu_utilization_pct": None}
            try:
                stats = render(workload(*case, encoder), target, measure_gpu=True)
                row.update({key: value for key, value in stats.items() if key != "output"})
                probe = describe_file(target)
                video, audio = probe["streams"]
                row["video_codec"] = video["codec_name"]
                row["audio_codec"] = audio["codec_name"]
                row["audio_duration"] = float(audio["duration"])
                row["verified_frames"] = int(video["nb_frames"])
                if (video["codec_name"] != "h264" or (video["width"], video["height"]) != (width, height)
                        or row["verified_frames"] != fps * duration or audio["codec_name"] != "aac"
                        or abs(row["audio_duration"] - duration) > .06):
                    raise ProjectError("Stream output tidak memenuhi spesifikasi", code="probe_mismatch")
                row["status"] = "PASS"
            except (ProjectError, OSError, ValueError) as exc:
                row.update(status="FAIL", error=str(exc))
            result["runs"].append(row)
            write_results(result)
            progress(row)
    return result


if __name__ == "__main__":
    benchmark(progress=lambda row: print(json.dumps(row), flush=True))
