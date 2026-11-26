#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Download or refresh the vendored @modelcontextprotocol/ext-apps single-file bundle."""

from __future__ import annotations

import argparse
import pathlib
import urllib.request

DEFAULT_VERSION = "2.0.4"
DEST = pathlib.Path(__file__).resolve().parent.parent / "ui" / "vendor" / "ext-apps.mjs"


def main() -> None:
    parser = argparse.ArgumentParser(description="Update vendored @modelcontextprotocol/ext-apps bundle")
    parser.add_argument("--version", default=DEFAULT_VERSION, help=f"Package version (default: {DEFAULT_VERSION})")
    args = parser.parse_args()

    url = f"https://cdn.jsdelivr.net/npm/@modelcontextprotocol/ext-apps@{args.version}/dist/src/app-with-deps.js"
    print(f"Fetching {url} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "antigravity-tab-composer"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        code = resp.read().decode("utf-8")

    DEST.parent.mkdir(parents=True, exist_ok=True)
    DEST.write_text(code, encoding="utf-8")
    print(f"Saved {len(code):,} bytes to {DEST}")


if __name__ == "__main__":
    main()
