#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Double-click (Windows .pyw) or CLI launcher for Tab Composer Always-On-Top Floating Mode."""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "mcp"))

from floating import main  # noqa: E402

if __name__ == "__main__":
    main()
