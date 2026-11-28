"""
KIDDO Release & Version Manager (`python scripts/release.py`).

Usage:
  python scripts/release.py --bump patch     # 1.0.0 -> 1.0.1
  python scripts/release.py --bump minor     # 1.0.0 -> 1.1.0
  python scripts/release.py --bump major     # 1.0.0 -> 2.0.0
  python scripts/release.py --set 1.2.0      # Explicit version
  python scripts/release.py                  # Package current version without bumping

Automatically:
1. Updates the version across `kiddo/__init__.py`, `pyproject.toml`, `vscode-kiddo/package.json`, and `CHANGELOG.md`.
2. Runs the full automated test suite (`unittest`) to block broken releases.
3. Generates brand icons, builds the VS Code `.vsix`, rebuilds `KiddoStudio.exe`, and builds
   `dist/releases/KIDDO-Installer-v<ver>.exe` + `KIDDO-Portable-v<ver>.zip` + `version.json`!
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def read_current_version() -> str:
    init_txt = (REPO_ROOT / "kiddo" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init_txt)
    if not m:
        raise RuntimeError("Could not locate __version__ in kiddo/__init__.py")
    return m.group(1)


def compute_bumped(cur: str, part: str) -> str:
    major, minor, patch = [int(x) for x in cur.split(".")[:3]]
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def apply_version_everywhere(new_ver: str, note: str = "Release build") -> None:
    # 1. kiddo/__init__.py
    init_path = REPO_ROOT / "kiddo" / "__init__.py"
    init_txt = init_path.read_text(encoding="utf-8")
    init_path.write_text(
        re.sub(r'__version__\s*=\s*"[^"]+"', f'__version__ = "{new_ver}"', init_txt),
        encoding="utf-8",
    )

    # 2. pyproject.toml
    pyproj_path = REPO_ROOT / "pyproject.toml"
    pyproj_txt = pyproj_path.read_text(encoding="utf-8")
    pyproj_path.write_text(
        re.sub(r'^version\s*=\s*"[^"]+"', f'version = "{new_ver}"', pyproj_txt, count=1, flags=re.MULTILINE),
        encoding="utf-8",
    )

    # 3. vscode-kiddo/package.json
    vspkg_path = REPO_ROOT / "vscode-kiddo" / "package.json"
    vspkg = json.loads(vspkg_path.read_text(encoding="utf-8"))
    vspkg["version"] = new_ver
    vspkg_path.write_text(json.dumps(vspkg, indent=2) + "\n", encoding="utf-8")

    # 4. CHANGELOG.md
    cl_path = REPO_ROOT / "CHANGELOG.md"
    today = datetime.date.today().isoformat()
    entry = f"## v{new_ver} ({today})\n- {note}\n\n"
    if cl_path.exists():
        existing = cl_path.read_text(encoding="utf-8")
        if f"## v{new_ver}" not in existing:
            cl_path.write_text(existing.replace("# KIDDO Changelog\n\n", f"# KIDDO Changelog\n\n{entry}", 1), encoding="utf-8")
    else:
        cl_path.write_text(f"# KIDDO Changelog\n\n{entry}", encoding="utf-8")

    print(f"Updated KIDDO version -> v{new_ver} across engine, pyproject.toml, VS Code extension & CHANGELOG.md")


def main() -> int:
    ap = argparse.ArgumentParser(description="Bump version, test, and package a distributable KIDDO release.")
    ap.add_argument("--bump", choices=["patch", "minor", "major"], help="Increment semantic version")
    ap.add_argument("--set", dest="set_ver", help="Explicitly set version (e.g. 1.1.0)")
    ap.add_argument("-m", "--message", default="Language, compiler, and KIDDO Studio update.", help="Changelog summary")
    args = ap.parse_args()

    cur_ver = read_current_version()
    target_ver = cur_ver
    if args.set_ver:
        target_ver = args.set_ver.strip().lstrip("v")
    elif args.bump:
        target_ver = compute_bumped(cur_ver, args.bump)

    if target_ver != cur_ver:
        apply_version_everywhere(target_ver, note=args.message)

    print("\n[1/3] Running full automated test suite before packaging...")
    test_res = subprocess.run([sys.executable, str(REPO_ROOT / "kiddo.py"), "test"], cwd=str(REPO_ROOT))
    if test_res.returncode != 0:
        print("[ABORTED] Tests failed — fix failing tests before releasing.", file=sys.stderr)
        return 1

    print("\n[2/3] Rebuilding local KiddoStudio.exe & icons...")
    subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "build_ide_exe.py")], check=True)

    print("\n[3/3] Packaging Friend Installer (.exe), Portable (.zip), VS Code (.vsix) & version.json...")
    subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "build_friend_installer.py")], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
