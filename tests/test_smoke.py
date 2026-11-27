#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end smoke tests for Antigravity Tab Composer:
- Lifecycle hooks
- MCP stdio server + UI assembly + DOM ID integrity
- Multi-provider settings persistence (OpenAI GPT, Gemini, OpenAI-compat, Ollama)
- Live official model list fetching against mock OpenAI / Gemini / Ollama HTTP endpoints
- GPT-5 reasoning parameter compatibility (`max_completion_tokens`)
"""

from __future__ import annotations

import http.server
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class _MockApiHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path.startswith("/v1/models"):
            body = {
                "data": [
                    {"id": "text-embedding-3-small", "owned_by": "openai"},
                    {"id": "gpt-4o", "owned_by": "openai"},
                    {"id": "gpt-5.4-mini", "owned_by": "openai"},
                    {"id": "gpt-5-nano", "owned_by": "openai"},
                    {"id": "whisper-1", "owned_by": "openai"},
                ]
            }
        elif self.path.startswith("/v1beta/models"):
            body = {
                "models": [
                    {
                        "name": "models/gemini-2.5-flash-lite",
                        "displayName": "Gemini 2.5 Flash-Lite",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/text-embedding-004",
                        "displayName": "Embedding",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            }
        elif self.path.startswith("/api/tags"):
            body = {
                "models": [
                    {"name": "qwen2.5:1.5b", "size": 1073741824, "details": {"parameter_size": "1.5B"}},
                ]
            }
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        req_body = json.loads(self.rfile.read(length).decode("utf-8"))
        if self.path.endswith("/chat/completions"):
            model = req_body.get("model", "")
            if model.startswith("gpt-5.4"):
                assert req_body.get("reasoning_effort") == "none"
                assert "max_completion_tokens" in req_body and "max_tokens" not in req_body
            elif model.startswith("gpt-5"):
                assert req_body.get("reasoning_effort") == "minimal"
                assert "max_completion_tokens" in req_body and "max_tokens" not in req_body
            resp = {"choices": [{"message": {"content": json.dumps({"sentence": "帮我检查一下这个函数的边界情况和错误处理逻辑"}, ensure_ascii=False)}}]}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def test_hooks() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, PLUGIN_ROOT=str(REPO_ROOT), PLUGIN_DATA=tmp)
        for event, expected_key in [("SessionStart", None), ("PreInvocation", None), ("Stop", "decision")]:
            payload = {
                "conversationId": "test-conv-1234",
                "transcriptPath": "",
                "workspacePaths": [str(REPO_ROOT)],
                "cwd": str(REPO_ROOT),
                "hookEventName": event,
            }
            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / "hooks" / "track_context.py")],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                cwd=str(REPO_ROOT),
                env=env,
                timeout=5,
                check=True,
            )
            out = json.loads(proc.stdout.strip())
            if expected_key:
                assert out.get(expected_key) == "allow", f"Unexpected Stop output: {out}"
            else:
                assert out == {}, f"Unexpected {event} output: {out}"
        assert (pathlib.Path(tmp) / "active_session.json").exists()
    print("[PASS] lifecycle hooks")


def test_mcp_server_and_models() -> None:
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockApiHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(REPO_ROOT / "mcp" / "server.py"), "--data-dir", tmp],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            def rpc(method: str, params: dict | None = None, rid: int = 1) -> dict:
                assert proc.stdin and proc.stdout
                req = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
                proc.stdin.write((json.dumps(req) + "\n").encode("utf-8"))
                proc.stdin.flush()
                line = proc.stdout.readline()
                assert line, f"EOF on {method}"
                return json.loads(line.decode("utf-8"))

            r_init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}, 1)
            assert "tools" in r_init["result"]["capabilities"]
            assert "resources" in r_init["result"]["capabilities"]

            r_tools = rpc("tools/list", {}, 2)
            names = [tool["name"] for tool in r_tools["result"]["tools"]]
            assert "tab_composer_open" in names and "tab_composer_list_models" in names

            r_res = rpc("resources/list", {}, 3)
            assert r_res["result"]["resources"][0]["mimeType"] == "text/html;profile=mcp-app"

            r_read = rpc("resources/read", {"uri": "ui://tab-composer/app.html"}, 4)
            html = r_read["result"]["contents"][0]["text"]
            assert "window.__MCP_EXT_APPS__" in html
            assert "/*__INLINE_MCP_EXT_APPS_SDK__*/" not in html
            ids_in_html = set(re.findall(r'\bid="([^"]+)"', html))
            ids_in_js = set(re.findall(r"\$\(\s*'([^']+)'\s*\)", html))
            assert not (ids_in_js - ids_in_html), f"Missing DOM IDs: {ids_in_js - ids_in_html}"

            r_open = rpc("tools/call", {"name": "tab_composer_open", "arguments": {}}, 5)
            osc = r_open["result"]["structuredContent"]
            assert "openai" in osc["modelCatalog"] and "gemini" in osc["modelCatalog"]

            # Test local heuristic fallback before any API key is configured
            r_pred = rpc(
                "tools/call",
                {"name": "tab_composer_predict", "arguments": {"prefix": "帮我", "requestId": 1}},
                6,
            )
            assert r_pred["result"]["structuredContent"]["completion"]

            # Test live model listing for OpenAI (filters out embedding & whisper, ranks nano first!)
            r_list_oa = rpc(
                "tools/call",
                {
                    "name": "tab_composer_list_models",
                    "arguments": {
                        "config": {
                            "provider": "openai",
                            "providers": {
                                "openai": {"apiKey": "sk-test", "baseUrl": f"http://127.0.0.1:{port}/v1"}
                            },
                        }
                    },
                },
                7,
            )
            oa_models = r_list_oa["result"]["structuredContent"]["models"]
            oa_ids = [m["id"] for m in oa_models]
            assert oa_ids == ["gpt-5.4-mini", "gpt-5-nano", "gpt-4o"], f"Unexpected OpenAI list: {oa_ids}"

            # Test live model listing for Gemini
            r_list_gem = rpc(
                "tools/call",
                {
                    "name": "tab_composer_list_models",
                    "arguments": {
                        "config": {
                            "provider": "gemini",
                            "providers": {
                                "gemini": {"apiKey": "test-gem", "baseUrl": f"http://127.0.0.1:{port}/v1beta"}
                            },
                        }
                    },
                },
                8,
            )
            gem_ids = [m["id"] for m in r_list_gem["result"]["structuredContent"]["models"]]
            assert gem_ids == ["gemini-2.5-flash-lite"], f"Unexpected Gemini list: {gem_ids}"

            # Test live model listing for Ollama
            r_list_ol = rpc(
                "tools/call",
                {
                    "name": "tab_composer_list_models",
                    "arguments": {
                        "config": {
                            "provider": "ollama",
                            "providers": {"ollama": {"baseUrl": f"http://127.0.0.1:{port}"}},
                        }
                    },
                },
                9,
            )
            ol_ids = [m["id"] for m in r_list_ol["result"]["structuredContent"]["models"]]
            assert ol_ids == ["qwen2.5:1.5b"], f"Unexpected Ollama list: {ol_ids}"

            # Test GPT-5.4 live connection (checks reasoning_effort=none + sentence-anchored slicing)
            r_test_gpt5 = rpc(
                "tools/call",
                {
                    "name": "tab_composer_test_connection",
                    "arguments": {
                        "config": {
                            "provider": "openai",
                            "providers": {
                                "openai": {
                                    "apiKey": "sk-test",
                                    "baseUrl": f"http://127.0.0.1:{port}/v1",
                                    "model": "gpt-5.4-mini",
                                }
                            },
                        }
                    },
                },
                10,
            )
            t5 = r_test_gpt5["result"]["structuredContent"]
            assert t5["ok"] and t5["sample"] == "边界情况和错误处理逻辑", f"GPT-5.4 test failed: {t5}"

            # Test full parameter persistence & clamping (temperature, topP, maxTokens, reasoningEffort, minChars, animations)
            r_save = rpc(
                "tools/call",
                {
                    "name": "tab_composer_save_config",
                    "arguments": {
                        "config": {
                            "temperature": 0.4,
                            "topP": 0.9,
                            "maxTokens": 128,
                            "reasoningEffort": "none",
                            "timeoutSec": 10.0,
                            "minChars": 3,
                            "contextTurns": 0,
                            "autoTriggerAfterAccept": False,
                            "enableAnimations": True,
                            "customPromptHint": "保持简洁口语",
                        }
                    },
                },
                11,
            )
            scfg = r_save["result"]["structuredContent"]["config"]
            assert scfg["temperature"] == 0.4 and scfg["topP"] == 0.9 and scfg["maxTokens"] == 128
            assert scfg["reasoningEffort"] == "none" and scfg["minChars"] == 3 and scfg["contextTurns"] == 0
            assert scfg["autoTriggerAfterAccept"] is False and scfg["customPromptHint"] == "保持简洁口语"

            # Verify minChars=3 skips 2-char auto prediction
            r_short = rpc(
                "tools/call",
                {"name": "tab_composer_predict", "arguments": {"prefix": "帮我", "requestId": 2}},
                12,
            )
            assert r_short["result"]["structuredContent"]["mode"] == "idle"

            # Verify local usage stats recording & reset
            r_ev = rpc(
                "tools/call",
                {"name": "tab_composer_record_event", "arguments": {"event": "accept", "chars": 18}},
                13,
            )
            st = r_ev["result"]["structuredContent"]["stats"]
            assert st["accepts"] == 1 and st["charsAccepted"] == 18

            r_rst = rpc("tools/call", {"name": "tab_composer_reset_stats", "arguments": {}}, 14)
            assert r_rst["result"]["structuredContent"]["stats"]["charsAccepted"] == 0

            # Verify customizable shortcuts & floating config persistence
            r_sc = rpc(
                "tools/call",
                {
                    "name": "tab_composer_save_config",
                    "arguments": {
                        "config": {
                            "shortcuts": {"acceptAll": "Tab", "globalFloat": "Alt+Shift+Space", "cycleStyle": "Alt+K"},
                            "floating": {"alwaysOnTop": True, "opacity": 0.92, "sendMode": "paste_and_send", "hideOnEsc": True},
                        }
                    },
                },
                15,
            )
            fcfg = r_sc["result"]["structuredContent"]["config"]
            assert fcfg["shortcuts"]["globalFloat"] == "Alt+Shift+Space"
            assert fcfg["shortcuts"]["cycleStyle"] == "Alt+K"
            assert fcfg["floating"]["opacity"] == 0.92 and fcfg["floating"]["sendMode"] == "paste_and_send"
        finally:
            proc.terminate()
            proc.wait(timeout=3)
            httpd.shutdown()
    print("[PASS] MCP stdio server, UI assembly, OpenAI/Gemini/Ollama model discovery, GPT-5 compat, stats & shortcuts")


def test_floating_bridge() -> None:
    import urllib.error
    import urllib.request

    sys.path.insert(0, str(REPO_ROOT / "mcp"))
    import floating

    assert floating.parse_win32_hotkey("Ctrl+Alt+T") is not None
    assert floating.parse_win32_hotkey("Alt+Shift+Space") is not None
    assert floating.parse_win32_hotkey("F9") is not None
    assert floating.parse_win32_hotkey("T") is None  # bare letter safely rejected

    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(REPO_ROOT / "mcp" / "floating.py"), "--data-dir", tmp, "--no-browser"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout
            line = proc.stdout.readline().strip()
            info = json.loads(line)
            port, token = info["port"], info["token"]

            # Unauthorized request must be rejected (403)
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3)
                raise AssertionError("Expected 403 for missing token")
            except urllib.error.HTTPError as err:
                assert err.code == 403

            # Authorized HTML fetch must succeed and inject FloatingAppBridge
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/?token={token}", timeout=3) as r:
                html = r.read().decode("utf-8")
                assert "FloatingAppBridge" in html and "window.__TC_FLOATING_MODE__ = true" in html

            # Authorized tool call over localhost HTTP bridge
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/tool",
                data=json.dumps({"name": "tab_composer_get_state", "arguments": {}}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-TC-Token": token},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as r:
                data = json.loads(r.read().decode("utf-8"))
                assert "shortcuts" in data["structuredContent"]["config"]
        finally:
            proc.terminate()
            proc.wait(timeout=3)
    print("[PASS] Floating companion HTTP bridge, token auth, and Win32 hotkey parser")


if __name__ == "__main__":
    test_hooks()
    test_mcp_server_and_models()
    test_floating_bridge()
    print("All smoke tests passed.")
