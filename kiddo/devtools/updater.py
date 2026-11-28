"""
Self-Updater & Version Checker for KIDDO (`kiddo upgrade`).

Supports checking and upgrading from:
1. A GitHub Releases / HTTPS `version.json` feed URL (`KIDDO_UPDATE_URL` or configured repo)
2. A local or downloaded `KIDDO-Installer-vX.Y.Z.exe` or `KIDDO-Portable-vX.Y.Z.zip` file (`--from`)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from kiddo import __version__

DEFAULT_UPDATE_FEED = os.environ.get(
    "KIDDO_UPDATE_URL",
    "https://raw.githubusercontent.com/lonewolfFSD/kiddo-lang/main/dist/releases/version.json",
)


def parse_semver(ver_str: str) -> tuple[int, int, int]:
    cleaned = ver_str.strip().lstrip("vV").split("-")[0]
    parts = cleaned.split(".")
    nums = [int(p) if p.isdigit() else 0 for p in (parts + ["0", "0", "0"])[:3]]
    return (nums[0], nums[1], nums[2])


def is_newer_version(candidate: str, current: str = __version__) -> bool:
    return parse_semver(candidate) > parse_semver(current)


def run_upgrade(
    source: Optional[str] = None,
    check_only: bool = False,
    out_fn: Optional[Callable[[str], None]] = None,
) -> int:
    out = out_fn if out_fn is not None else print
    out(f"Current KIDDO version: v{__version__}")

    # Case 1: Upgrade directly from a local `.exe` or `.zip` release artifact (`--from`)
    if source and Path(source).exists():
        artifact = Path(source).resolve()
        if check_only:
            out(f"Local update artifact ready: {artifact}")
            return 0
        return _apply_local_artifact(artifact, out)

    # Case 2: Check remote HTTPS `version.json` manifest
    feed_url = source if (source and source.startswith(("http://", "https://"))) else DEFAULT_UPDATE_FEED
    try:
        req = urllib.request.Request(feed_url, headers={"User-Agent": f"KIDDO-Updater/{__version__}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        out(f"Could not reach update feed ({feed_url}): {exc}")
        out("Tip: Pass a local installer with 'kiddo upgrade --from KIDDO-Installer-vX.Y.Z.exe' or set KIDDO_UPDATE_URL.")
        return 1

    latest = str(meta.get("version", __version__))
    if not is_newer_version(latest, __version__):
        out(f"KIDDO is already up to date (v{__version__}).")
        return 0

    out(f"New KIDDO update available: v{__version__} -> v{latest}!")
    if check_only:
        return 0

    download_url = meta.get("download_url")
    if not download_url:
        base = feed_url.rsplit("/", 1)[0]
        artifact_name = meta.get("installer_exe") if os.name == "nt" else meta.get("portable_zip")
        download_url = f"{base}/{artifact_name}"

    out(f"Downloading {download_url} ...")
    with tempfile.TemporaryDirectory() as tmp:
        suffix = ".exe" if str(download_url).endswith(".exe") else ".zip"
        dest = Path(tmp) / f"kiddo_update{suffix}"
        with urllib.request.urlopen(str(download_url), timeout=30) as resp:
            dest.write_bytes(resp.read())
        return _apply_local_artifact(dest, out)


def _apply_local_artifact(artifact: Path, out: Callable[[str], None]) -> int:
    if artifact.suffix.lower() == ".exe" and os.name == "nt":
        out(f"Running installer '{artifact.name}'...")
        res = subprocess.run([str(artifact), "--silent"])
        return res.returncode

    if artifact.suffix.lower() == ".zip":
        install_root = Path(__file__).resolve().parent.parent.parent
        out(f"Extracting update '{artifact.name}' into {install_root}...")
        with zipfile.ZipFile(artifact, "r") as zf:
            for member in zf.infolist():
                if member.filename == "_setup_install.py":
                    continue
                zf.extract(member, install_root)
        out("Update applied successfully!")
        return 0

    out(f"Unsupported update file format: {artifact.name}")
    return 1
