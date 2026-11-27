#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cross-platform 1-command installer for the Antigravity Tab Composer plugin.

Usage:
  python install.py              # Install / update into ~/.gemini/config/plugins/tab-composer
  python install.py --uninstall  # Remove the installed plugin (keeps your saved API config in plugin_data)
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent
PLUGIN_ITEMS = [
    "plugin.json",
    "mcp_config.json",
    "hooks.json",
    "launch_float.pyw",
    "assets",
    "hooks",
    "mcp",
    "ui",
]


def default_target_dir() -> pathlib.Path:
    return pathlib.Path.home() / ".gemini" / "config" / "plugins" / "tab-composer"


def install(target: pathlib.Path, python_exe: str) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for rel in PLUGIN_ITEMS:
        src = REPO_ROOT / rel
        dst = target / rel
        if src.is_dir():
            shutil.copytree(
                src,
                dst,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        else:
            shutil.copy2(src, dst)

    # Pin the exact current Python interpreter so Antigravity launches cleanly even with a minimal PATH
    mcp_cfg_path = target / "mcp_config.json"
    mcp_cfg = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
    mcp_cfg["mcpServers"]["composer"]["command"] = python_exe
    mcp_cfg_path.write_text(json.dumps(mcp_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    hooks_path = target / "hooks.json"
    hooks_cfg = json.loads(hooks_path.read_text(encoding="utf-8"))
    quoted_py = f'"{python_exe}"' if " " in python_exe or "\\" in python_exe else python_exe
    hook_cmd = f'{quoted_py} "./hooks/track_context.py"'
    for event_list in hooks_cfg.get("tab-composer-context-tracker", {}).values():
        if isinstance(event_list, list):
            for handler in event_list:
                if isinstance(handler, dict) and "command" in handler:
                    handler["command"] = hook_cmd
    hooks_path.write_text(json.dumps(hooks_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Installed Tab Composer to: {target}")
    print(f"Python executable pinned to: {python_exe}")
    print("\nNext steps:")
    print("  1. Open Antigravity App (no restart required — plugin auto-discovers).")
    print("  2. Open the side panel '+' menu (or Overview > Plugins) and launch 'Tab Composer'.")
    print("  3. Click the gear icon in Tab Composer to configure Gemini API / OpenAI-compatible API / Ollama.")


def uninstall(target: pathlib.Path) -> None:
    if target.exists():
        shutil.rmtree(target)
        print(f"Removed Tab Composer from: {target}")
        print("Note: your saved settings under ~/.gemini/antigravity/plugin_data/tab-composer/ were preserved.")
    else:
        print(f"Tab Composer is not installed at: {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Install or uninstall Antigravity Tab Composer plugin")
    parser.add_argument("--target", type=pathlib.Path, default=default_target_dir(), help="Target plugin directory")
    parser.add_argument("--python", default=sys.executable, help="Python interpreter path to bind")
    parser.add_argument("--uninstall", action="store_true", help="Uninstall the plugin")
    parser.add_argument("--float", dest="launch_float", action="store_true", help="Launch always-on-top floating window after install")
    args = parser.parse_args()

    if args.uninstall:
        uninstall(args.target)
    else:
        install(args.target, args.python)
        if args.launch_float:
            import subprocess
            script = args.target / "mcp" / "floating.py"
            subprocess.Popen([args.python, str(script)])
            print("Launched Tab Composer Floating Companion (toggle anytime with Ctrl+Alt+T).")


if __name__ == "__main__":
    main()
