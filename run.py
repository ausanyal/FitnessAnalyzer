#!/usr/bin/env python3
"""Entrypoint to launch the PulseCoach Pixel Watch Health Tracker web dashboard."""

import argparse
from backend.server import run_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PulseCoach Pixel Watch Health Tracker")
    parser.add_argument("--host", default=None, help="Host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Port to bind (default: 8765)")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
