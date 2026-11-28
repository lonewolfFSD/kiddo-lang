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
import threading
import webbrowser
from pathlib import Path
from typing import Optional

from kiddo.ide.server import create_studio_server
from kiddo.ide.tk_app import KiddoStudioApp

__all__ = ["KiddoStudioApp", "launch_ide"]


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
