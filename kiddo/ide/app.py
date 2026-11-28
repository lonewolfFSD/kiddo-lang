"""
KIDDO Studio Launcher (`kiddo ide`).

Launches KIDDO Studio as a crisp, standalone Chromium Desktop Application window
(`msedge --app=...` / `chrome --app=...` — the same rendering engine powering VS Code)
connected to the local multi-threaded KIDDO Studio backend server.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

from kiddo.ide.server import create_studio_server
from kiddo.ide.tk_app import KiddoStudioApp

__all__ = ["KiddoStudioApp", "launch_ide"]


def _ensure_valid_stdio() -> None:
    """Ensure `sys.stdout` / `sys.stderr` are valid writable streams under `pythonw.exe`."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _find_chromium_app_binary() -> Optional[str]:
    """Locate Microsoft Edge or Google Chrome for native standalone `--app=` window mode."""
    for cmd in ("msedge", "microsoft-edge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(cmd)
        if found:
            return found

    if os.name == "nt":
        win_candidates = [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / r"Microsoft\Edge\Application\msedge.exe",
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
        ]
        for cand in win_candidates:
            if cand.is_file():
                return str(cand)
    return None


def launch_ide(path_arg: Optional[str] = None) -> int:
    _ensure_valid_stdio()

    workspace = Path.cwd()
    initial_file: Optional[Path] = None

    if path_arg:
        p = Path(path_arg).resolve()
        if p.is_file():
            initial_file = p
            workspace = p.parent
        elif p.is_dir():
            workspace = p

    server, state, url = create_studio_server(workspace_dir=workspace, initial_file=initial_file)
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    chromium_bin = _find_chromium_app_binary()
    try:
        if chromium_bin is not None:
            profile_dir = (
                Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
                / "KiddoStudioAppProfile"
            )
            profile_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                chromium_bin,
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--window-size=1440,900",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-mode",
                "--disable-extensions",
                "--disable-features=TranslateUI",
            ]
            proc = subprocess.Popen(cmd)

            # Note: On Windows, Edge/Chrome may hand off `--app=` to an already-running
            # browser broker process (e.g. Startup Boost or a second Studio window) and
            # exit `proc` immediately (<50ms). Wait for the app window to connect over HTTP
            # first, then keep the server alive until the window closes (`sendBeacon` or
            # heartbeat timeout).
            startup_deadline = time.monotonic() + 30.0
            while not state.client_connected and time.monotonic() < startup_deadline:
                if state.shutdown_event.wait(timeout=0.1):
                    break

            if state.client_connected:
                while not state.shutdown_event.wait(timeout=1.0):
                    idle_secs = time.monotonic() - state.last_heartbeat
                    if proc.poll() is not None and state.active_requests == 0 and idle_secs > 75.0:
                        break
            elif proc.poll() is None:
                proc.wait()
        else:
            print(f"KIDDO Studio running at {url} (Press Ctrl+C to stop)")
            webbrowser.open(url)
            srv_thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        state.runner.stop()
        server.shutdown()
        server.server_close()

    return 0
