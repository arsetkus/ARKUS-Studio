import argparse
import json
import sys
from pathlib import Path

from engine.hardware import hardware
from engine.project import ProjectError, ROOT, load, summary, templates
from engine.render import render


def emit(payload, stream=None):
    print(json.dumps(payload, ensure_ascii=True), file=stream or sys.stdout, flush=True)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        emit({"ok": False, "error": {"code": "usage", "message": message}}, sys.stderr)
        self.exit(2)


def main():
    from engine.script_import import VOICE_PRESETS

    parser = Parser(prog="arkus-video")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    for name in ("validate", "render", "preview"):
        command = commands.add_parser(name)
        command.add_argument("project", type=Path)
        if name != "validate":
            command.add_argument("-o", "--output", type=Path)
    commands.add_parser("templates")
    commands.add_parser("status")
    script = commands.add_parser("import-script")
    script.add_argument("script", type=Path)
    script.add_argument("-o", "--output", type=Path)
    script.add_argument("--title")
    script.add_argument("--layout", choices=("landscape", "portrait"), default="landscape")
    script.add_argument("--voice", default="auto")
    script.add_argument("--dialect", choices=("id", "padang", "agam", "pariaman", "payakumbuh"), default="id")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--repeats", type=int, choices=range(1, 4), default=3)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    commands.add_parser("stop")
    args = parser.parse_args()
    try:
        match args.command:
            case "validate":
                result = summary(load(args.project))
            case "render" | "preview":
                destination = args.output or ROOT / "output" / f"{args.project.stem}-{args.command}.mp4"
                if destination.suffix.lower() != ".mp4":
                    raise ProjectError("Ekstensi output harus .mp4")
                previous = -1

                def progress(frame, total):
                    nonlocal previous
                    percent = min(99, (frame * 100 // total) // 5 * 5)
                    if percent > previous:
                        emit({"event": "progress", "frame": frame, "total": total, "percent": percent}, sys.stderr)
                        previous = percent

                result = render(load(args.project), destination, args.command == "preview", progress=progress)
            case "templates":
                result = templates()
            case "status":
                result = hardware()
            case "import-script":
                from engine.script_import import MAX_FILE, convert_script, read_script
                if args.output and args.output.suffix.lower() != ".json":
                    raise ProjectError("Ekstensi output storyboard harus .json")
                with args.script.open("rb") as source:
                    text = read_script(source.read(MAX_FILE + 1), args.script.suffix.lower())
                result = convert_script(text, args.title or "", args.layout, args.voice,
                                        fallback_title=args.script.stem, dialect=args.dialect)
                if args.output:
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    args.output.write_text(json.dumps(result["project"], ensure_ascii=False, indent=2)+"\n",
                                           encoding="utf-8")
                    result["output"] = str(args.output.resolve())
            case "benchmark":
                from benchmarks.run import benchmark
                result = benchmark(args.repeats, lambda row: emit({"event": "benchmark", **row}, sys.stderr))
                if any(row["status"] != "PASS" for row in result["runs"]):
                    emit({"ok": False, "result": result})
                    return 3
            case "serve" | "stop":
                from engine.server import serve_local, stop_local
                if args.command == "serve":
                    serve_local(args.port)
                    return 0
                result = stop_local()
        emit({"ok": True, "result": result})
        return 0
    except ProjectError as exc:
        emit({"ok": False, "error": exc.as_dict()})
        return 3 if exc.code.startswith(("render", "missing", "probe", "cancel")) else 2
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as exc:
        emit({"ok": False, "error": {"code": "operation_failed", "message": str(exc)}})
        return 3


if __name__ == "__main__":
    sys.exit(main())
