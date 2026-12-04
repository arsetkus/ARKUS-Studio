"""Benchmark the pinned fframes Rust sample without compiling between runs."""
import argparse
import csv
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from engine.gpu_metrics import GpuMeter
from engine.project import ROOT, ProjectError
from engine.render import FFMPEG, NO_WINDOW, RUNTIME, describe_file, process_usage, render
from .run import CASES, workload

BUILD = RUNTIME / "fframes-cold" / "debug" / "arkus-native-benchmark.exe"
SHARED = RUNTIME / "sdk" / "ffmpeg" / "ffmpeg-9.0-full_build-shared" / "bin"
NAMES = ["720p30", "1080p30", "1080p60", "portrait30", "1080p30"]


def run(executable, case, backend, encoder, duration, output):
    env = {**os.environ, "PATH": str(SHARED) + os.pathsep + os.environ["PATH"]}
    command = [str(executable), case, backend, encoder, str(duration), str(output)]
    started = time.perf_counter()
    with TemporaryDirectory(prefix="native-logs-", dir=RUNTIME) as directory:
        log = Path(directory) / "native.log"
        with log.open("wb") as stream:
            process = subprocess.Popen(command, env=env, cwd=RUNTIME, stdout=stream,
                                       stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            meter = GpuMeter(process.pid)
            try:
                while process.poll() is None:
                    try:
                        process.wait(timeout=.4)
                    except subprocess.TimeoutExpired:
                        meter.tick()
                    if time.perf_counter() - started > 360:
                        process.kill()
                        process.wait()
                        raise ProjectError("Native render melewati 360 detik", code="render_timeout")
                usage = process_usage(process)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                meter.close()
        elapsed = time.perf_counter() - started
        row = {"seconds": elapsed, "exit_code": process.returncode, **usage, **meter.stats()}
        if "cpu_seconds" in usage:
            row["cpu_utilization_pct"] = 100 * usage["cpu_seconds"] / (elapsed * (os.cpu_count() or 1))
        if process.returncode:
            row["error"] = log.read_bytes()[-2400:].decode("utf-8", errors="replace")
        return row


def output_report(rows, filename):
    folder = ROOT / "benchmarks"
    (folder / f"{filename}.json").write_text(json.dumps({"runs": rows}, indent=2)+"\n", encoding="utf-8")
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with (folder / f"{filename}.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: json.dumps(value) if isinstance(value, dict) else value
                          for key, value in row.items()} for row in rows)


def native(args):
    plans = [(name, case, "software") for name, case in zip(NAMES, CASES)]
    if args.only_common:
        plans = [("1080p30", CASES[1], "software")]
    if args.qsv_only:
        plans = []
    if args.qsv_matrix:
        plans = [(name, case, "qsv") for name, case in zip(NAMES, CASES)]
    else:
        plans += [("720p30", (1280,720,30,3), "qsv")]
    results = ROOT / "benchmarks" / "native-results.json"
    rows = json.loads(results.read_text(encoding="utf-8"))["runs"] if args.append and results.exists() else []
    if args.append:
        for row in rows:
            row.setdefault("requested_pixel_format", "yuv420p")
    silhouettes = ROOT / "screenshots" / "benchmark"
    silhouettes.mkdir(parents=True, exist_ok=True)
    for name, case, encoder in plans:
        width, height, fps, duration = case
        repeats = args.repeats
        if encoder == "qsv" and not args.qsv_only:
            repeats = args.repeats if args.qsv_matrix and case == CASES[1] else 1
        for backend in args.backends:
            for repeat in range(1, repeats+1):
                with TemporaryDirectory(prefix="native-", dir=RUNTIME) as directory:
                    target = Path(directory) / "render.mp4"
                    row = {"backend": f"fframes-{backend}", "encoder": encoder, "repeat": repeat,
                           "width": width, "height": height, "fps": fps, "duration": duration,
                           "requested_pixel_format": "nv12" if encoder == "qsv" else "yuv420p"}
                    try:
                        row.update(run(args.exe, name, backend, encoder, duration, target))
                        if row["exit_code"] != 0:
                            raise ProjectError(row.get("error", "native render failed"))
                        info = describe_file(target)
                        video = info["streams"][0]
                        row.update(bytes=target.stat().st_size, frames=int(video["nb_frames"]),
                                   video_codec=video["codec_name"], video_duration=float(video["duration"]))
                        if ((video["width"], video["height"]) != (width,height)
                                or row["frames"] != fps*duration or video["codec_name"] != "h264"
                                or abs(row["video_duration"]-duration) > .06):
                            raise ProjectError("FFprobe did not match expected native frame format")
                        row["render_fps"] = row["frames"] / row["seconds"]
                        row["realtime_factor"] = duration / row["seconds"]
                        row["status"] = "PASS"
                        if width == 1920 and fps == 30 and duration == 30 and repeat == 1:
                            frame = silhouettes / f"{backend}-{encoder}.png"
                            subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", "11", "-i", str(target),
                                            "-frames:v", "1", "-vf", "scale=960:-2", str(frame)], check=True)
                    except (ProjectError, OSError, ValueError, subprocess.SubprocessError) as exc:
                        row.update(status="FAIL", error=str(exc))
                    rows.append(row)
                    output_report(rows, "native-results")
                    print(json.dumps(row), flush=True)


def telemetry():
    rows = []
    for encoder in ("software", "qsv"):
        for repeat in range(1,4):
            with TemporaryDirectory(prefix="telemetry-", dir=RUNTIME) as folder:
                width, height, fps, duration = CASES[1]
                result = render(workload(width,height,fps,duration,encoder), Path(folder)/"render.mp4", measure_gpu=True)
                result.pop("output")
                rows.append({"encoder": encoder, "repeat": repeat, "backend": "ffmpeg-cpu", **result})
                print(json.dumps(rows[-1]), flush=True)
    output_report(rows, "gpu-telemetry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=BUILD)
    parser.add_argument("--backends", nargs="+", choices=("cpu","skia-cpu","gpu"), default=["cpu","gpu"])
    parser.add_argument("--repeats", type=int, choices=(1,2,3), default=3)
    parser.add_argument("--only-common", action="store_true")
    parser.add_argument("--telemetry", action="store_true")
    parser.add_argument("--qsv-only", action="store_true")
    parser.add_argument("--qsv-matrix", action="store_true")
    parser.add_argument("--append", action="store_true")
    arguments = parser.parse_args()
    if arguments.telemetry:
        telemetry()
    else:
        native(arguments)
