#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Always-on-top Floating Companion Window & Global Hotkey Launcher for Antigravity Tab Composer.

How it works:
- Runs a local-only HTTP bridge on 127.0.0.1 (random free port + per-launch random token)
  that serves the exact same `ui/app_template.html` powered by the shared `TabComposerEngine`
  (same config.json, API keys, active Antigravity conversation context, and local stats.json).
- Opens a sleek standalone app window via Edge / Chrome `--app=` mode with an isolated profile.
- On Windows, attaches native Win32:
  * Always-on-top (`HWND_TOPMOST`)
  * Adjustable window translucency (`SetLayeredWindowAttributes`)
  * Global system hotkey (`RegisterHotKey`, default `Ctrl+Alt+T`, live-reloaded from settings!)
  * Smart delivery: hides the floating window, restores focus to the previous window (e.g.
    Antigravity's native chat box), copies completed text via UTF-16 clipboard, and optionally
    pastes (`Ctrl+V`) / sends (`Enter`) automatically!
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import http.server
import json
import os
import pathlib
import secrets
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from typing import Any

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "mcp"))

from predictor import TabComposerEngine  # noqa: E402
from server import _handle_tool_call  # noqa: E402

WINDOW_TITLE = "Tab Composer · Floating"

# ------------------------------------------------------------------
# Cross-platform Shortcut String -> Win32 RegisterHotKey Parser
# ------------------------------------------------------------------
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

SPECIAL_VK: dict[str, int] = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "escape": 0x1B,
    "esc": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "arrowup": 0x26,
    "arrowdown": 0x28,
    "arrowleft": 0x25,
    "arrowright": 0x27,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "'": 0xDE,
    "[": 0xDB,
    "]": 0xDD,
    "-": 0xBD,
    "=": 0xBB,
    "`": 0xC0,
}
for _i in range(1, 13):
    SPECIAL_VK[f"f{_i}"] = 0x6F + _i


def parse_win32_hotkey(combo: str) -> tuple[int, int] | None:
    """Parse shortcut strings like 'Ctrl+Alt+T', 'Alt+Shift+Space', 'Ctrl+Shift+K' into (modifiers, vk)."""
    parts = [p.strip() for p in (combo or "").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key_part = ""
    for p in parts:
        pl = p.lower()
        if pl in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif pl in ("alt", "option"):
            mods |= MOD_ALT
        elif pl == "shift":
            mods |= MOD_SHIFT
        elif pl in ("meta", "win", "cmd", "super"):
            mods |= MOD_WIN
        else:
            key_part = p
    if not key_part:
        return None
    kl = key_part.lower()
    if kl in SPECIAL_VK:
        vk = SPECIAL_VK[kl]
    elif len(key_part) == 1 and ("a" <= kl <= "z" or "0" <= kl <= "9"):
        vk = ord(key_part.upper())
    else:
        return None
    # Require at least one modifier (unless Function key F1-F12) to avoid hijacking normal typing
    if mods == 0 and not (0x70 <= vk <= 0x7B):
        return None
    return mods | MOD_NOREPEAT, vk


# ------------------------------------------------------------------
# Windows Native Window Control, Clipboard & Paste-Back
# ------------------------------------------------------------------
IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    HWND_TOPMOST = -1
    HWND_NOTOPMOST = -2
    SWP_NOMOVE = 0x0002
    SWP_NOSIZE = 0x0001
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SW_HIDE = 0
    SW_SHOW = 5
    SW_RESTORE = 9
    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    LWA_ALPHA = 0x00000002
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    KEYEVENTF_KEYUP = 0x0002
    VK_CONTROL = 0x11
    VK_V = 0x56
    VK_RETURN = 0x0D
    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012
    PM_REMOVE = 0x0001

    kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wt.HGLOBAL
    kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    user32.SetClipboardData.restype = wt.HANDLE


def _find_window_by_title_substr(substr: str, expected_pid: int | None = None) -> int:
    if not IS_WINDOWS:
        return 0
    found: list[int] = []
    EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if substr in title:
            if expected_pid:
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                # Edge/Chrome may hand off to a child process, so prefer matching pid or visible top-level window
                if pid.value == expected_pid:
                    found.insert(0, hwnd)
                    return False
            found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(callback), 0)
    return found[0] if found else 0


def _apply_window_style(hwnd: int, always_on_top: bool, opacity: float) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    try:
        z_order = HWND_TOPMOST if always_on_top else HWND_NOTOPMOST
        user32.SetWindowPos(hwnd, z_order, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if opacity < 0.995:
            if not (ex & WS_EX_LAYERED):
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            alpha = max(160, min(255, int(round(opacity * 255))))
            user32.SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
        elif ex & WS_EX_LAYERED:
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
    except Exception:
        pass


def _copy_text_win32(text: str) -> bool:
    if not IS_WINDOWS:
        return False
    encoded = (text + "\0").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(0):
            try:
                user32.EmptyClipboard()
                hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
                if not hmem:
                    return False
                ptr = kernel32.GlobalLock(hmem)
                if not ptr:
                    return False
                ctypes.memmove(ptr, encoded, len(encoded))
                kernel32.GlobalUnlock(hmem)
                user32.SetClipboardData(CF_UNICODETEXT, hmem)
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    return False


def _send_ctrl_v_and_optional_enter(auto_enter: bool) -> None:
    if not IS_WINDOWS:
        return
    # Release any stuck modifier keys first, then send clean Ctrl+V
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    time.sleep(0.025)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    if auto_enter:
        time.sleep(0.09)
        user32.keybd_event(VK_RETURN, 0, 0, 0)
        time.sleep(0.02)
        user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)


def _find_chromium_browser() -> str | None:
    if IS_WINDOWS:
        candidates = [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
        for c in candidates:
            if os.path.isfile(c):
                return c
    elif sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        for c in candidates:
            if os.path.isfile(c):
                return c
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                return found
    return None


# ------------------------------------------------------------------
# Floating Bridge HTML Adapter (reuses exact ui/app_template.html!)
# ------------------------------------------------------------------
def build_floating_html(token: str) -> str:
    template = (PLUGIN_ROOT / "ui" / "app_template.html").read_text(encoding="utf-8")
    bridge_js = f"""
      const __TC_TOKEN__ = {json.dumps(token)};
      async function __tcPost(path, body) {{
        const res = await fetch(path, {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json', 'X-TC-Token': __TC_TOKEN__ }},
          body: JSON.stringify(body || {{}}),
        }});
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return await res.json();
      }}
      class FloatingAppBridge {{
        async connect() {{ return; }}
        getHostContext() {{
          const dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
          return {{ theme: dark ? 'dark' : 'light', displayMode: 'floating' }};
        }}
        getHostCapabilities() {{ return {{ message: true, openLinks: true, floatingHost: true }}; }}
        async callServerTool({{ name, arguments: args }}) {{
          return await __tcPost('/api/tool', {{ name, arguments: args || {{}} }});
        }}
        async sendMessage(params) {{
          const text = params?.content?.[0]?.text || '';
          return await __tcPost('/api/deliver', {{ text }});
        }}
        async openLink({{ url }}) {{
          return await __tcPost('/api/open-link', {{ url }});
        }}
        async hideFloating() {{
          return await __tcPost('/api/hide', {{}});
        }}
      }}
      window.__TC_FLOATING_MODE__ = true;
      window.__MCP_EXT_APPS__ = {{
        App: FloatingAppBridge,
        applyDocumentTheme: (t) => document.documentElement.setAttribute('data-theme', t),
        applyHostStyleVariables: () => {{}},
        applyHostFonts: () => {{}},
      }};
      document.title = {json.dumps(WINDOW_TITLE)};
      if (window.matchMedia) {{
        window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {{
          document.documentElement.setAttribute('data-theme', e.matches ? 'dark' : 'light');
        }});
      }}
    """
    return template.replace("/*__INLINE_MCP_EXT_APPS_SDK__*/", bridge_js, 1)


# ------------------------------------------------------------------
# Floating Companion Controller
# ------------------------------------------------------------------
class FloatingController:
    def __init__(self, engine: TabComposerEngine) -> None:
        self.engine = engine
        self.token = secrets.token_urlsafe(24)
        self.port = 0
        self.hwnd = 0
        self.prev_hwnd = 0
        self.browser_proc: subprocess.Popen[Any] | None = None
        self.visible = True
        self.stop_event = threading.Event()
        self.state_file = self.engine.data_dir / "floating_state.json"
        self._lock = threading.RLock()
        self._current_hotkey_str = ""

    def save_runtime_state(self) -> None:
        try:
            self.state_file.write_text(
                json.dumps({"pid": os.getpid(), "port": self.port, "token": self.token, "ts": time.time()}),
                encoding="utf-8",
            )
        except Exception:
            pass

    def clear_runtime_state(self) -> None:
        try:
            if self.state_file.exists():
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                if data.get("pid") == os.getpid():
                    self.state_file.unlink(missing_ok=True)
        except Exception:
            pass

    def _ensure_hwnd(self) -> int:
        if IS_WINDOWS and self.hwnd and user32.IsWindow(self.hwnd):
            return self.hwnd
        pid = self.browser_proc.pid if self.browser_proc else None
        h = _find_window_by_title_substr(WINDOW_TITLE, expected_pid=pid)
        if h:
            self.hwnd = h
        return self.hwnd

    def apply_current_style(self) -> None:
        cfg = self.engine.get_sanitized_config()
        fl = cfg.get("floating") or {}
        hwnd = self._ensure_hwnd()
        if hwnd:
            _apply_window_style(hwnd, bool(fl.get("alwaysOnTop", True)), float(fl.get("opacity", 0.96)))

    def show_window(self) -> None:
        if not IS_WINDOWS:
            return
        with self._lock:
            hwnd = self._ensure_hwnd()
            if not hwnd:
                return
            fg = user32.GetForegroundWindow()
            if fg and fg != hwnd:
                self.prev_hwnd = fg
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.ShowWindow(hwnd, SW_SHOW)
            self.apply_current_style()
            user32.SetForegroundWindow(hwnd)
            self.visible = True

    def hide_window(self, restore_prev: bool = True) -> None:
        if not IS_WINDOWS:
            return
        with self._lock:
            hwnd = self._ensure_hwnd()
            if hwnd:
                user32.ShowWindow(hwnd, SW_HIDE)
            self.visible = False
            if restore_prev and self.prev_hwnd and user32.IsWindow(self.prev_hwnd):
                try:
                    user32.SetForegroundWindow(self.prev_hwnd)
                except Exception:
                    pass

    def toggle_window(self) -> None:
        if not IS_WINDOWS:
            return
        hwnd = self._ensure_hwnd()
        if not hwnd:
            return
        fg = user32.GetForegroundWindow()
        if self.visible and user32.IsWindowVisible(hwnd) and fg == hwnd:
            self.hide_window(restore_prev=True)
        else:
            self.show_window()

    def deliver_text(self, text: str) -> dict[str, Any]:
        cfg = self.engine.get_sanitized_config()
        send_mode = (cfg.get("floating") or {}).get("sendMode", "paste_only")
        if IS_WINDOWS:
            _copy_text_win32(text)
            if send_mode in ("paste_only", "paste_and_send"):
                self.hide_window(restore_prev=True)
                time.sleep(0.12)
                _send_ctrl_v_and_optional_enter(auto_enter=(send_mode == "paste_and_send"))
                return {"ok": True, "mode": send_mode}
            return {"ok": True, "mode": "copy_only"}
        return {"ok": True, "mode": "copy_only"}

    def start_http_server(self) -> None:
        ctrl = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_json(self, status: int, obj: Any) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def _auth_ok(self) -> bool:
                return self.headers.get("X-TC-Token") == ctrl.token

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path in ("/", "/index.html"):
                    qs = urllib.parse.parse_qs(parsed.query)
                    if (qs.get("token") or [""])[0] != ctrl.token:
                        self.send_response(403)
                        self.end_headers()
                        return
                    html = build_floating_html(ctrl.token).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(html)
                    return
                if parsed.path == "/health":
                    self._send_json(200, {"ok": True, "pid": os.getpid()})
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:
                if not self._auth_ok():
                    self._send_json(403, {"error": "forbidden"})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

                if self.path == "/api/tool":
                    tname = str(body.get("name") or "")
                    targs = body.get("arguments") or {}
                    try:
                        res = _handle_tool_call(ctrl.engine, tname, targs)
                        if tname == "tab_composer_save_config":
                            ctrl.apply_current_style()
                        self._send_json(200, res)
                    except Exception as exc:
                        self._send_json(500, {"isError": True, "error": str(exc)})
                    return

                if self.path == "/api/deliver":
                    text = str(body.get("text") or "")
                    res = ctrl.deliver_text(text)
                    self._send_json(200, res)
                    return

                if self.path == "/api/open-link":
                    url = str(body.get("url") or "")
                    if url.startswith(("http://", "https://")):
                        webbrowser.open(url)
                    self._send_json(200, {"ok": True})
                    return

                if self.path == "/api/show":
                    ctrl.show_window()
                    self._send_json(200, {"ok": True})
                    return

                if self.path == "/api/hide":
                    ctrl.hide_window(restore_prev=True)
                    self._send_json(200, {"ok": True})
                    return

                self._send_json(404, {"error": "not found"})

        class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

        self.httpd = ThreadedHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.save_runtime_state()
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def launch_browser_window(self) -> None:
        browser = _find_chromium_browser()
        url = f"http://127.0.0.1:{self.port}/?token={urllib.parse.quote(self.token)}"
        cfg = self.engine.get_sanitized_config()
        fl = cfg.get("floating") or {}
        w = int(fl.get("width", 500))
        h = int(fl.get("height", 580))

        if browser:
            profile_dir = self.engine.data_dir / "float_profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                browser,
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                f"--window-size={w},{h}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=TranslateUI",
            ]
            if IS_WINDOWS:
                self.prev_hwnd = user32.GetForegroundWindow()
            self.browser_proc = subprocess.Popen(cmd)
        else:
            webbrowser.open(url)

    def run_win32_hotkey_loop(self) -> None:
        if not IS_WINDOWS:
            while not self.stop_event.is_set():
                if self.browser_proc and self.browser_proc.poll() is not None:
                    break
                time.sleep(0.4)
            return

        # Wait briefly for the Chromium app window to appear, then pin always-on-top & opacity
        for _ in range(40):
            if self._ensure_hwnd():
                self.apply_current_style()
                break
            time.sleep(0.15)

        hotkey_id = 1
        registered = False

        def sync_hotkey() -> None:
            nonlocal registered
            # Reload config from disk in case the user changed hotkey in the Antigravity side pane
            self.engine._config = self.engine._load_config()
            cfg = self.engine.get_sanitized_config()
            desired = (cfg.get("shortcuts") or {}).get("globalFloat") or "Ctrl+Alt+T"
            if desired == self._current_hotkey_str:
                return
            if registered:
                user32.UnregisterHotKey(None, hotkey_id)
                registered = False
            parsed = parse_win32_hotkey(desired)
            if parsed:
                mods, vk = parsed
                if user32.RegisterHotKey(None, hotkey_id, mods, vk):
                    registered = True
                    self._current_hotkey_str = desired
            self.apply_current_style()

        sync_hotkey()
        msg = wt.MSG()
        last_sync = time.time()
        try:
            while not self.stop_event.is_set():
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_HOTKEY and msg.wParam == hotkey_id:
                        self.toggle_window()
                    elif msg.message == WM_QUIT:
                        self.stop_event.set()
                        break
                if self.browser_proc and self.browser_proc.poll() is not None:
                    # Wait briefly in case browser handed off to existing process; exit if window is gone
                    if not self._ensure_hwnd():
                        break
                now = time.time()
                if now - last_sync >= 1.5:
                    sync_hotkey()
                    last_sync = now
                time.sleep(0.04)
        finally:
            if registered:
                user32.UnregisterHotKey(None, hotkey_id)


def try_wake_existing_floating(data_dir: pathlib.Path) -> bool:
    state_file = data_dir / "floating_state.json"
    if not state_file.exists():
        return False
    try:
        info = json.loads(state_file.read_text(encoding="utf-8"))
        port = int(info.get("port") or 0)
        token = str(info.get("token") or "")
        if not port or not token:
            return False
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/show",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-TC-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Tab Composer Always-On-Top Floating Companion")
    parser.add_argument("--data-dir", default="", help="Persistent plugin data directory")
    parser.add_argument("--no-browser", action="store_true", help="Run HTTP bridge only (for testing)")
    args, _ = parser.parse_known_args()

    engine = TabComposerEngine(data_dir=args.data_dir)
    if not args.no_browser and try_wake_existing_floating(engine.data_dir):
        return

    ctrl = FloatingController(engine)
    ctrl.start_http_server()
    try:
        if not args.no_browser:
            ctrl.launch_browser_window()
            ctrl.run_win32_hotkey_loop()
        else:
            print(json.dumps({"port": ctrl.port, "token": ctrl.token}), flush=True)
            time.sleep(60)
    finally:
        ctrl.clear_runtime_state()
        ctrl.httpd.shutdown()


if __name__ == "__main__":
    main()
