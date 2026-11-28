"""
Creates (or updates) an official GitHub Release on `lonewolfFSD/kiddo-lang` and uploads
`KIDDO-Setup-v<ver>.exe`, `KIDDO-Portable-v<ver>.zip`, and `kiddo-lang-<ver>.vsix`
using credentials from Git Credential Manager.
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from kiddo import __version__

OWNER = "lonewolfFSD"
REPO = "kiddo-lang"


def _get_github_token() -> str:
    proc = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        text=True,
        capture_output=True,
        check=True,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("Could not obtain GitHub token from git credential manager.")


def _gh_request(method: str, url: str, token: str, data: bytes | None = None, content_type: str = "application/json") -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "KIDDO-Release-Publisher",
    }
    if data is not None:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def publish_release() -> str:
    token = _get_github_token()
    tag = f"v{__version__}"
    title = f"KIDDO v{__version__} — Language, Optimizing Bytecode VM & KIDDO Studio IDE"
    notes = f"""## KIDDO Programming Language `{tag}`

**Read it like English. Run anything for real.**

### Highlights
- **Graphical Windows Setup Wizard (`KIDDO-Setup-{tag}.exe`):** Installs the `kiddo` compiler & CLI on `PATH`, associates `.kid` files with the purple **`K`** icon, creates **KIDDO Studio** Desktop & Start Menu shortcuts, and sets up VS Code automatically.
- **KIDDO Studio Desktop IDE:** Authentic VS Code Dark Modern workbench with live syntax highlighting, autocomplete, interactive `ask()` prompts, visual step debugger, Bytecode/IR/ASM inspector, and 1-click `.exe` builder.
- **Optimizing Compiler & Stack Bytecode VM:** Multi-pass Linear IR optimizer (`-O1`), `.kidc` binary format, and standalone Windows `.exe` packager (`kiddo build`).
- **VS Code Extension (`kiddo-lang-{__version__}.vsix`):** Published under **`ItzAjx.kiddo-lang`** with native `F5` Run & Debug support and `"Debuggers"` Marketplace category.

### Quick Install
- **Windows Installer:** Download **`KIDDO-Setup-{tag}.exe`** below and run the wizard.
- **PyPI (Cross-Platform):** `pip install kiddo-lang`
- **VS Code Marketplace:** Search `KIDDO` (`ItzAjx.kiddo-lang`)
"""

    api_base = f"https://api.github.com/repos/{OWNER}/{REPO}"
    payload = json.dumps(
        {
            "tag_name": tag,
            "target_commitish": "main",
            "name": title,
            "body": notes,
            "draft": False,
            "prerelease": False,
        }
    ).encode("utf-8")

    try:
        rel = _gh_request("GET", f"{api_base}/releases/tags/{tag}", token)
        rel = _gh_request("PATCH", f"{api_base}/releases/{rel['id']}", token, data=payload)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        rel = _gh_request("POST", f"{api_base}/releases", token, data=payload)

    upload_base = rel["upload_url"].split("{", 1)[0]
    existing_assets = {a["name"]: a["id"] for a in rel.get("assets", [])}

    assets = [
        (REPO_ROOT / "dist" / "releases" / f"KIDDO-Setup-{tag}.exe", "application/vnd.microsoft.portable-executable"),
        (REPO_ROOT / "dist" / "releases" / f"KIDDO-Portable-{tag}.zip", "application/zip"),
        (REPO_ROOT / "dist" / f"kiddo-lang-{__version__}.vsix", "application/octet-stream"),
    ]

    for fpath, ctype in assets:
        if not fpath.exists():
            raise FileNotFoundError(f"Missing release asset: {fpath}")
        if fpath.name in existing_assets:
            _gh_request("DELETE", f"{api_base}/releases/assets/{existing_assets[fpath.name]}", token)
        up_url = f"{upload_base}?name={urllib.parse.quote(fpath.name)}"
        res_asset = _gh_request("POST", up_url, token, data=fpath.read_bytes(), content_type=ctype)
        print(f"Uploaded asset: {res_asset['name']} -> {res_asset['browser_download_url']}")

    print(f"Published GitHub Release: {rel['html_url']}")
    return rel["html_url"]


if __name__ == "__main__":
    publish_release()
