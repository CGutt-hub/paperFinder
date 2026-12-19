#!/usr/bin/env python3
"""Desktop entry point (Nuitka onefile target).

Double-click = autostart: live poll starts immediately and the local
web UI opens in the browser. With arguments it behaves as the CLI
(paperfinder poll/inbox/doctor/...). Real API data only.
"""
import sys

from paperfinder.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
