#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight lifecycle hook that records active Antigravity conversation metadata
for the Tab Composer MCP App without altering agent behavior."""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time
from typing import Any


def _fallback_data_dir() -> pathlib.Path:
    return pathlib.Path.home() / ".gemini" / "antigravity" / "plugin_data" / "tab-composer"


def _atomic_write_json(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _record_session(data_dir: pathlib.Path, payload: dict[str, Any]) -> None:
    conv_id = str(payload.get("conversationId") or "").strip()
    if not conv_id:
        return

    entry = {
        "conversationId": conv_id,
        "transcriptPath": str(payload.get("transcriptPath") or ""),
        "workspacePaths": list(payload.get("workspacePaths") or []),
        "cwd": str(payload.get("cwd") or ""),
        "modelName": str(payload.get("modelName") or ""),
        "lastUserInput": str(payload.get("lastUserInput") or "")[:300],
        "hookEventName": str(payload.get("hookEventName") or ""),
        "updatedAt": time.time(),
    }

    _atomic_write_json(data_dir / "active_session.json", entry)

    recent_path = data_dir / "recent_sessions.json"
    recent: list[dict[str, Any]] = []
    if recent_path.exists():
        try:
            loaded = json.loads(recent_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                recent = [x for x in loaded if isinstance(x, dict) and x.get("conversationId") != conv_id]
        except Exception:
            recent = []
    recent.insert(0, entry)
    _atomic_write_json(recent_path, recent[:15])


def main() -> None:
    event_name = ""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if isinstance(payload, dict):
            event_name = str(payload.get("hookEventName") or "")
            dirs: list[pathlib.Path] = []
            env_dir = os.environ.get("PLUGIN_DATA", "").strip()
            if env_dir and "${PLUGIN_DATA}" not in env_dir:
                dirs.append(pathlib.Path(env_dir))
            fb = _fallback_data_dir()
            if all(str(d).lower() != str(fb).lower() for d in dirs):
                dirs.append(fb)
            for d in dirs:
                try:
                    _record_session(d, payload)
                except Exception:
                    pass
    except Exception:
        pass

    if event_name == "Stop":
        sys.stdout.write('{"decision":"allow"}\n')
    else:
        sys.stdout.write("{}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
