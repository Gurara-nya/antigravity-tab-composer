#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Antigravity MCP App stdio server for Tab Composer.
- Exposes `ui://tab-composer/app.html` (MIME `text/html;profile=mcp-app`)
- Exposes `tab_composer_open` with `aux_pane` entrypoint
- Exposes app-only tools for low-latency ghost-text prediction, context sync,
  live official model list discovery, workspace file fuzzy search, settings persistence,
  and connection testing
- Uses ThreadPoolExecutor for concurrent non-blocking tool calls over stdio
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import traceback
from typing import Any

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "mcp"))

from predictor import TabComposerEngine  # noqa: E402

if os.name == "nt":
    import msvcrt

    msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

APP_URI = "ui://tab-composer/app.html"
APP_MIME = "text/html;profile=mcp-app"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "tab_composer_open",
        "title": "Tab Composer",
        "description": (
            "Open the Tab Composer side panel for real-time, context-aware ghost-text input autocomplete "
            "(press Tab to accept, Ctrl+Right to accept word-by-word, Enter to send directly to this conversation)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "initialDraft": {
                    "type": "string",
                    "description": "Optional starter text to prefill into the composer input box.",
                }
            },
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "Tab Composer"},
                ]
            },
        },
    },
    {
        "name": "tab_composer_get_state",
        "title": "Get Tab Composer state",
        "description": "Fetch sanitized settings, model catalog, active conversation context preview, and recent conversations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversationId": {"type": "string"},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_predict",
        "title": "Predict ghost-text completion",
        "description": "Predict inline continuation from current draft and active conversation context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefix": {"type": "string"},
                "suffix": {"type": "string"},
                "conversationId": {"type": "string"},
                "requestId": {"type": "integer"},
                "forceFresh": {"type": "boolean"},
            },
            "required": ["prefix"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_save_config",
        "title": "Save Tab Composer settings",
        "description": "Persist provider selection, API keys, model, debounce, and UX preferences.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "config": {"type": "object"},
            },
            "required": ["config"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_test_connection",
        "title": "Test completion backend",
        "description": "Verify connectivity and latency against the selected completion backend.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "config": {"type": "object"},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_list_models",
        "title": "Fetch live models from provider API",
        "description": "Query the official models endpoint (OpenAI / Gemini / OpenAI-compatible / Ollama) to discover selectable standard model IDs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "config": {"type": "object"},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_search_files",
        "title": "Search workspace files",
        "description": "Fuzzy-search files in the active workspace for @ mentions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "conversationId": {"type": "string"},
                "limit": {"type": "integer"},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_record_event",
        "title": "Record local completion usage stat",
        "description": "Record local-only accept/partial_accept/send telemetry event and return updated stats.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event": {"type": "string"},
                "chars": {"type": "integer"},
            },
            "required": ["event"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_reset_stats",
        "title": "Reset local usage stats",
        "description": "Clear accumulated local completion usage statistics.",
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "tab_composer_launch_floating",
        "title": "Launch always-on-top floating Tab Composer window",
        "description": "Spawn or bring to front the standalone always-on-top floating Tab Composer window with global hotkey support.",
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]

RESOURCES: list[dict[str, Any]] = [
    {
        "uri": APP_URI,
        "name": "Tab Composer UI",
        "description": "Interactive ghost-text autocomplete composer panel for Antigravity.",
        "mimeType": APP_MIME,
        "_meta": {"ui": {"prefersBorder": False}},
    }
]

_EXPORT_BLOCK_RE = re.compile(r"export\s*\{([^}]+)\}\s*;?\s*$")


def _transform_sdk_to_inline_js(raw_esm: str) -> str:
    """Convert the official self-contained @modelcontextprotocol/ext-apps ESM bundle
    so it exposes `window.__MCP_EXT_APPS__` cleanly inside an inline <script type="module">
    under strict CSP (`default-src 'none'`)."""
    text = raw_esm.strip()
    m = _EXPORT_BLOCK_RE.search(text)
    if not m:
        raise RuntimeError("Unexpected ext-apps bundle format: missing trailing export block")
    export_items = [item.strip() for item in m.group(1).split(",") if item.strip()]
    pairs: list[str] = []
    for item in export_items:
        if " as " in item:
            local_name, exported_name = [x.strip() for x in item.split(" as ", 1)]
            pairs.append(f"{exported_name}: {local_name}")
        else:
            pairs.append(f"{item}: {item}")
    prefix = text[: m.start()]
    transformed = f"{prefix}\nwindow.__MCP_EXT_APPS__ = {{{', '.join(pairs)}}};\n"
    return transformed.replace("</script", "<\\/script")


def _build_app_html() -> str:
    custom_html_path = os.environ.get("TAB_COMPOSER_APP_HTML", "").strip()
    template_path = pathlib.Path(custom_html_path) if custom_html_path else (PLUGIN_ROOT / "ui" / "app_template.html")
    sdk_path = PLUGIN_ROOT / "ui" / "vendor" / "ext-apps.mjs"

    template = template_path.read_text(encoding="utf-8")
    sdk_raw = sdk_path.read_text(encoding="utf-8")
    sdk_inline = _transform_sdk_to_inline_js(sdk_raw)
    if "/*__INLINE_MCP_EXT_APPS_SDK__*/" not in template:
        raise RuntimeError("Template missing /*__INLINE_MCP_EXT_APPS_SDK__*/ placeholder")
    return template.replace("/*__INLINE_MCP_EXT_APPS_SDK__*/", sdk_inline, 1)


def _resolve_repo_url() -> str:
    try:
        manifest = json.loads((PLUGIN_ROOT / "plugin.json").read_text(encoding="utf-8"))
        repo = manifest.get("repository")
        if isinstance(repo, dict) and repo.get("url"):
            return str(repo["url"])
        if isinstance(repo, str) and repo.startswith("http"):
            return repo
        hp = manifest.get("homepage")
        if isinstance(hp, str) and hp.startswith("http"):
            return hp
    except Exception:
        pass
    return "https://github.com/Gurara-nya/antigravity-tab-composer"


def _handle_tool_call(engine: TabComposerEngine, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "tab_composer_open":
        ctx = engine.resolve_active_context()
        cfg = engine.get_sanitized_config()
        active_conv = ctx.get("conversation") or {}
        structured = {
            "initialDraft": str(args.get("initialDraft") or ""),
            "config": cfg,
            "stats": engine.get_stats(),
            "repoUrl": _resolve_repo_url(),
            "modelCatalog": engine.get_model_catalog(),
            "activeConversation": active_conv,
            "conversations": ctx.get("conversations") or [],
            "workspacePaths": ctx.get("workspacePaths") or [],
            "recentTurnsCount": len(ctx.get("recentTurns") or []),
            "recentPreview": [
                {"role": t["role"], "text": t["text"][:180]} for t in (ctx.get("recentTurns") or [])[-4:]
            ],
        }
        provider = cfg.get("provider", "openai")
        has_key = cfg["providers"].get(provider, {}).get("hasApiKey", False)
        summary = (
            f"Tab Composer side panel opened (backend: {provider}, "
            f"{'ready' if has_key else 'API key not set yet — local fallback active'})."
        )
        return {
            "content": [{"type": "text", "text": summary}],
            "structuredContent": structured,
            "isError": False,
        }

    if name == "tab_composer_get_state":
        conv_id = args.get("conversationId") or None
        ctx = engine.resolve_active_context(conv_id)
        cfg = engine.get_sanitized_config()
        structured = {
            "config": cfg,
            "stats": engine.get_stats(),
            "repoUrl": _resolve_repo_url(),
            "modelCatalog": engine.get_model_catalog(),
            "activeConversation": ctx.get("conversation") or {},
            "conversations": ctx.get("conversations") or [],
            "workspacePaths": ctx.get("workspacePaths") or [],
            "recentTurnsCount": len(ctx.get("recentTurns") or []),
            "recentPreview": [
                {"role": t["role"], "text": t["text"][:180]} for t in (ctx.get("recentTurns") or [])[-4:]
            ],
        }
        return {
            "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
            "structuredContent": structured,
            "isError": False,
        }

    if name == "tab_composer_predict":
        res = engine.predict(
            prefix=str(args.get("prefix") or ""),
            suffix=str(args.get("suffix") or ""),
            conversation_id=args.get("conversationId") or None,
            force_fresh=bool(args.get("forceFresh", False)),
        )
        res["requestId"] = args.get("requestId")
        res["stats"] = engine.get_stats()
        return {
            "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
            "structuredContent": res,
            "isError": False,
        }

    if name == "tab_composer_save_config":
        patch = args.get("config")
        if not isinstance(patch, dict):
            raise ValueError("config must be an object")
        saved = engine.update_config(patch)
        return {
            "content": [{"type": "text", "text": json.dumps({"ok": True, "config": saved}, ensure_ascii=False)}],
            "structuredContent": {"ok": True, "config": saved},
            "isError": False,
        }

    if name == "tab_composer_test_connection":
        override = args.get("config") if isinstance(args.get("config"), dict) else None
        res = engine.test_connection(override)
        return {
            "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
            "structuredContent": res,
            "isError": False,
        }

    if name == "tab_composer_list_models":
        override = args.get("config") if isinstance(args.get("config"), dict) else None
        res = engine.list_models(override)
        return {
            "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
            "structuredContent": res,
            "isError": False,
        }

    if name == "tab_composer_search_files":
        files = engine.search_workspace_files(
            query=str(args.get("query") or ""),
            conversation_id=args.get("conversationId") or None,
            limit=int(args.get("limit") or 15),
        )
        return {
            "content": [{"type": "text", "text": json.dumps({"files": files}, ensure_ascii=False)}],
            "structuredContent": {"files": files},
            "isError": False,
        }

    if name == "tab_composer_record_event":
        stats = engine.record_event(
            event=str(args.get("event") or ""),
            chars=int(args.get("chars") or 0),
        )
        return {
            "content": [{"type": "text", "text": json.dumps({"ok": True, "stats": stats}, ensure_ascii=False)}],
            "structuredContent": {"ok": True, "stats": stats},
            "isError": False,
        }

    if name == "tab_composer_reset_stats":
        stats = engine.reset_stats()
        return {
            "content": [{"type": "text", "text": json.dumps({"ok": True, "stats": stats}, ensure_ascii=False)}],
            "structuredContent": {"ok": True, "stats": stats},
            "isError": False,
        }

    if name == "tab_composer_launch_floating":
        from floating import try_wake_existing_floating  # noqa: E402

        cfg = engine.get_sanitized_config()
        hotkey = (cfg.get("shortcuts") or {}).get("globalFloat") or "Ctrl+Alt+T"
        if try_wake_existing_floating(engine.data_dir):
            out = {"ok": True, "alreadyRunning": True, "hotkey": hotkey}
            return {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                "structuredContent": out,
                "isError": False,
            }
        script = PLUGIN_ROOT / "mcp" / "floating.py"
        py_exe = sys.executable
        if os.name == "nt":
            pyw = pathlib.Path(py_exe).with_name("pythonw.exe")
            if pyw.exists():
                py_exe = str(pyw)
        cmd = [py_exe, str(script), "--data-dir", str(engine.data_dir)]
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = (
                subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            )
        else:
            popen_kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **popen_kwargs)
        out = {"ok": True, "alreadyRunning": False, "hotkey": hotkey}
        return {
            "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
            "structuredContent": out,
            "isError": False,
        }

    raise ValueError(f"Unknown tool: {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Tab Composer MCP App Server")
    parser.add_argument("--data-dir", default="", help="Persistent plugin data directory")
    cli_args, _ = parser.parse_known_args()

    engine = TabComposerEngine(data_dir=cli_args.data_dir)
    write_lock = threading.Lock()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)

    def write_msg(msg: dict[str, Any], use_content_length: bool) -> None:
        raw = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        with write_lock:
            if use_content_length:
                header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
                sys.stdout.buffer.write(header + raw)
            else:
                sys.stdout.buffer.write(raw + b"\n")
            sys.stdout.buffer.flush()

    def dispatch_request(req: dict[str, Any], use_content_length: bool) -> None:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}
        if req_id is None:
            return
        try:
            if method == "initialize":
                client_proto = params.get("protocolVersion") or "2024-11-05"
                supported = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
                proto = client_proto if client_proto in supported else "2025-06-18"
                res = {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {},
                        "resources": {},
                    },
                    "serverInfo": {"name": "tab-composer", "version": "1.5.0"},
                }
                write_msg({"jsonrpc": "2.0", "id": req_id, "result": res}, use_content_length)
            elif method == "ping":
                write_msg({"jsonrpc": "2.0", "id": req_id, "result": {}}, use_content_length)
            elif method == "tools/list":
                write_msg({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}, use_content_length)
            elif method == "tools/call":
                tname = str(params.get("name") or "")
                targs = params.get("arguments") or {}
                try:
                    out = _handle_tool_call(engine, tname, targs)
                    write_msg({"jsonrpc": "2.0", "id": req_id, "result": out}, use_content_length)
                except Exception as tool_err:
                    write_msg(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [{"type": "text", "text": f"Error: {tool_err}"}],
                                "isError": True,
                            },
                        },
                        use_content_length,
                    )
            elif method == "resources/list":
                write_msg({"jsonrpc": "2.0", "id": req_id, "result": {"resources": RESOURCES}}, use_content_length)
            elif method == "resources/read":
                uri = str(params.get("uri") or "")
                if uri != APP_URI:
                    write_msg(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32002, "message": f"Resource not found: {uri}"},
                        },
                        use_content_length,
                    )
                else:
                    html = _build_app_html()
                    write_msg(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "contents": [
                                    {
                                        "uri": APP_URI,
                                        "mimeType": APP_MIME,
                                        "text": html,
                                        "_meta": {"ui": {"prefersBorder": False}},
                                    }
                                ]
                            },
                        },
                        use_content_length,
                    )
            elif method == "prompts/list":
                write_msg({"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}, use_content_length)
            else:
                write_msg(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"},
                    },
                    use_content_length,
                )
        except Exception as exc:
            sys.stderr.write(f"[tab-composer mcp] Unhandled error: {traceback.format_exc()}\n")
            write_msg(
                {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32603, "message": str(exc)}},
                use_content_length,
            )

    use_content_length = False
    try:
        while True:
            line = sys.stdin.buffer.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue

            if stripped.lower().startswith(b"content-length:"):
                use_content_length = True
                length = int(stripped.split(b":", 1)[1].strip())
                while True:
                    hdr = sys.stdin.buffer.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = sys.stdin.buffer.read(length)
                if not body:
                    break
            else:
                body = stripped

            try:
                req = json.loads(body.decode("utf-8"))
            except Exception as e:
                sys.stderr.write(f"[tab-composer mcp] JSON parse error: {e}\n")
                continue

            method = req.get("method")
            if method == "tools/call":
                pool.submit(dispatch_request, req, use_content_length)
            else:
                dispatch_request(req, use_content_length)
    finally:
        pool.shutdown(wait=False)


if __name__ == "__main__":
    main()
