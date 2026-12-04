"""Unified launcher & CLI for ARKUS Creative Studio."""
from __future__ import annotations

import argparse
import sys

from studio.config import DEFAULT_HOST, DEFAULT_PORT
from studio.server import serve_local, stop_local


def main() -> int:
    parser = argparse.ArgumentParser(prog="arkus-studio", description="ARKUS Creative Studio")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Jalankan ARKUS Studio")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument("--host", default=DEFAULT_HOST)

    sub.add_parser("stop", help="Hentikan server ARKUS Studio")

    args = parser.parse_args()
    if args.command == "serve":
        serve_local(port=args.port, host=args.host)
        return 0
    if args.command == "stop":
        print(stop_local())
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
