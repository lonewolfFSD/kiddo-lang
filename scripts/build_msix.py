"""
Builds a Microsoft Store-ready `.msix` package (`dist/releases/KIDDO-v<version>.msix`)
for **KIDDO Programming Language & Studio**!

Includes:
- `KiddoStudio.exe` (Primary GUI App Entrypoint, Start Menu tile, `.kid` File Association)
- `kiddo.exe` & `kid.exe` (`uap5:AppExecutionAlias` so `kiddo` and `kid` work in any terminal!)
- Self-contained embedded Python runtime (`runtime/`) + `kiddo/` engine + `examples/`
- All required Store PNG assets (`StoreLogo.png`, `Square44x44Logo.png`, `Square150x150Logo.png`, `Wide310x150Logo.png`)
- Spec-compliant `AppxManifest.xml`, `AppxBlockMap.xml` (64KB SHA-256 block hashes), and `[Content_Types].xml`.

Usage (with your Microsoft Partner Center Product Identity values):
  python scripts/build_msix.py --name "YourStoreAppIdentityName" --publisher "CN=YOUR-GUID" --publisher-display "ItzAjx"
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Optional

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from kiddo import __version__
from kiddo.compiler.packager import get_or_build_windows_embed_runtime

MSIX_CLI_CS = r"""using System;
using System.Diagnostics;
using System.IO;

internal static class MsixCliShim
{
    private static int Main(string[] args)
    {
        string binDir = AppDomain.CurrentDomain.BaseDirectory;
        string appRoot = Path.GetFullPath(Path.Combine(binDir, ".."));
        string py = Path.Combine(appRoot, "runtime", "python.exe");
        string kiddoPy = Path.Combine(appRoot, "kiddo.py");
        string quoted = "\"" + kiddoPy + "\"";
        foreach (string a in args) quoted += " \"" + a.Replace("\"", "\\\"") + "\"";

        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = py,
            Arguments = quoted,
            UseShellExecute = false,
            WorkingDirectory = Environment.CurrentDirectory
        };
        using (Process p = Process.Start(psi)) { p.WaitForExit(); return p.ExitCode; }
    }
}
"""

MSIX_STUDIO_CS = r"""using System;
using System.Diagnostics;
using System.IO;

internal static class MsixStudioShim
{
    [STAThread]
    private static int Main(string[] args)
    {
        string binDir = AppDomain.CurrentDomain.BaseDirectory;
        string appRoot = Path.GetFullPath(Path.Combine(binDir, ".."));
        string pyw = Path.Combine(appRoot, "runtime", "pythonw.exe");
        string py = Path.Combine(appRoot, "runtime", "python.exe");
        string exe = File.Exists(pyw) ? pyw : py;
        string kiddoPy = Path.Combine(appRoot, "kiddo.py");

        string quoted = "\"" + kiddoPy + "\" ide";
        if (args.Length == 0) quoted += " \"" + Path.Combine(appRoot, "examples") + "\"";
        else foreach (string a in args) quoted += " \"" + a.Replace("\"", "\\\"") + "\"";

        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = exe,
            Arguments = quoted,
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = appRoot
        };
        using (Process p = Process.Start(psi))
        {
            if (p != null) p.WaitForExit();
            return p != null ? p.ExitCode : 0;
        }
    }
}
"""


def _render_logo_tile(src_logo: Path, out_path: Path, width: int, height: int) -> None:
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    icon = Image.open(src_logo).convert("RGBA")
    pad = max(4, int(min(width, height) * 0.14))
    target_sz = min(width, height) - 2 * pad
    resized = icon.resize((target_sz, target_sz), Image.Resampling.LANCZOS)
    x = (width - target_sz) // 2
    y = (height - target_sz) // 2
    canvas.paste(resized, (x, y), resized)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG")


def _build_manifest(
    identity_name: str,
    publisher: str,
    publisher_display: str,
    msix_version: str,
) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:uap5="http://schemas.microsoft.com/appx/manifest/uap/windows10/5"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap uap5 rescap">

  <Identity
    Name="{identity_name}"
    Publisher="{publisher}"
    Version="{msix_version}"
    ProcessorArchitecture="x64" />

  <Properties>
    <DisplayName>KIDDO - Programming Language</DisplayName>
    <PublisherDisplayName>{publisher_display}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>

  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>

  <Resources>
    <Resource Language="en-us" />
  </Resources>

  <Applications>
    <Application Id="KiddoStudio" Executable="bin\\KiddoStudio.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements
        DisplayName="KIDDO Studio"
        Description="KIDDO Programming Language &amp; Studio IDE"
        BackgroundColor="#181818"
        Square150x150Logo="Assets\\Square150x150Logo.png"
        Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" />
      </uap:VisualElements>
      <Extensions>
        <uap5:Extension Category="windows.appExecutionAlias" Executable="bin\\kiddo.exe" EntryPoint="Windows.FullTrustApplication">
          <uap5:AppExecutionAlias>
            <uap5:ExecutionAlias Alias="kiddo.exe" />
          </uap5:AppExecutionAlias>
        </uap5:Extension>
        <uap5:Extension Category="windows.appExecutionAlias" Executable="bin\\kid.exe" EntryPoint="Windows.FullTrustApplication">
          <uap5:AppExecutionAlias>
            <uap5:ExecutionAlias Alias="kid.exe" />
          </uap5:AppExecutionAlias>
        </uap5:Extension>
        <uap:Extension Category="windows.fileTypeAssociation">
          <uap:FileTypeAssociation Name="kiddosource">
            <uap:DisplayName>KIDDO Source File</uap:DisplayName>
            <uap:SupportedFileTypes>
              <uap:FileType>.kid</uap:FileType>
            </uap:SupportedFileTypes>
          </uap:FileTypeAssociation>
        </uap:Extension>
      </Extensions>
    </Application>
  </Applications>

  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def _write_msix_zip(staging_dir: Path, out_msix: Path) -> None:
    """Package `staging_dir` into an OPC `.msix` archive with valid `AppxBlockMap.xml` & `[Content_Types].xml`."""
    CHUNK = 65536
    files = sorted(p for p in staging_dir.rglob("*") if p.is_file())
    exts = {p.suffix.lstrip(".").lower() for p in files if p.suffix}

    blockmap_lines = [
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>',
        '<BlockMap xmlns="http://schemas.microsoft.com/appx/2010/blockmap" HashMethod="http://www.w3.org/2001/04/xmlenc#sha256">',
    ]

    tmp_msix = out_msix.with_suffix(".msix.tmp")
    with zipfile.ZipFile(tmp_msix, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in files:
            rel = fpath.relative_to(staging_dir).as_posix()
            data = fpath.read_bytes()

            if rel == "AppxManifest.xml":
                zf.writestr(rel, data)
            else:
                zf.writestr(rel, data)

            info = zf.getinfo(rel)
            lfh_size = 30 + len(rel.encode("utf-8")) + len(info.extra)

            win_name = rel.replace("/", "\\")
            blockmap_lines.append(f'  <File Name="{win_name}" Size="{len(data)}" LfhSize="{lfh_size}">')
            if len(data) == 0:
                empty_hash = base64.b64encode(hashlib.sha256(b"").digest()).decode("ascii")
                blockmap_lines.append(f'    <Block Hash="{empty_hash}" />')
            else:
                for off in range(0, len(data), CHUNK):
                    chunk = data[off : off + CHUNK]
                    h = base64.b64encode(hashlib.sha256(chunk).digest()).decode("ascii")
                    comp = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
                    c_bytes = comp.compress(chunk) + comp.flush()
                    blockmap_lines.append(f'    <Block Hash="{h}" Size="{len(c_bytes)}" />')
            blockmap_lines.append("  </File>")

        blockmap_lines.append("</BlockMap>")
        blockmap_xml = "\n".join(blockmap_lines).encode("utf-8")
        zf.writestr("AppxBlockMap.xml", blockmap_xml)

        ct_lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        ]
        mime_map = {
            "png": "image/png",
            "ico": "image/x-icon",
            "svg": "image/svg+xml",
            "xml": "application/xml",
            "exe": "application/x-msdownload",
            "dll": "application/x-msdownload",
            "pyd": "application/x-msdownload",
            "py": "text/x-python",
            "kid": "text/plain",
            "md": "text/markdown",
            "html": "text/html",
            "css": "text/css",
            "js": "application/javascript",
            "zip": "application/zip",
        }
        for ext in sorted(exts):
            ct = mime_map.get(ext, "application/octet-stream")
            ct_lines.append(f'  <Default Extension="{ext}" ContentType="{ct}" />')
        ct_lines.extend([
            '  <Override PartName="/AppxManifest.xml" ContentType="application/vnd.ms-appx.manifest+xml" />',
            '  <Override PartName="/AppxBlockMap.xml" ContentType="application/vnd.ms-appx.blockmap+xml" />',
            "</Types>",
        ])
        zf.writestr("[Content_Types].xml", "\n".join(ct_lines).encode("utf-8"))

    if out_msix.exists():
        out_msix.unlink()
    tmp_msix.replace(out_msix)


def build_msix(
    identity_name: str = "ItzAjx.KIDDOProgrammingLanguage",
    publisher: str = "CN=00000000-0000-0000-0000-000000000000",
    publisher_display: str = "ItzAjx",
    out_path: Optional[Path] = None,
) -> Path:
    if os.name != "nt":
        raise RuntimeError("MSIX packaging requires Windows.")

    csc = shutil.which("csc") or r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    if not Path(csc).is_file():
        raise RuntimeError("Could not find csc.exe on Windows.")

    rt_info = get_or_build_windows_embed_runtime(include_gui=True)
    if rt_info is None:
        raise RuntimeError("Could not build embedded Python runtime for MSIX.")

    msix_version = f"{__version__}.0"
    releases_dir = REPO_ROOT / "dist" / "releases"
    releases_dir.mkdir(parents=True, exist_ok=True)
    out_msix = out_path or (releases_dir / f"KIDDO-v{__version__}.msix")

    ico_path = REPO_ROOT / "assets" / "kiddo.ico"
    png_path = REPO_ROOT / "assets" / "kiddo.png"
    icon_flag = [f"/win32icon:{ico_path}"] if ico_path.exists() else []

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "msix_stage"
        stage.mkdir()

        # 1. Manifest
        (stage / "AppxManifest.xml").write_text(
            _build_manifest(identity_name, publisher, publisher_display, msix_version),
            encoding="utf-8",
        )

        # 2. Store Logo Tiles
        assets = stage / "Assets"
        _render_logo_tile(png_path, assets / "StoreLogo.png", 50, 50)
        _render_logo_tile(png_path, assets / "Square44x44Logo.png", 44, 44)
        _render_logo_tile(png_path, assets / "Square150x150Logo.png", 150, 150)
        _render_logo_tile(png_path, assets / "Wide310x150Logo.png", 310, 150)

        # 3. Embedded Self-Contained Python Runtime
        with zipfile.ZipFile(rt_info[0], "r") as rzf:
            rzf.extractall(stage / "runtime")

        # 4. KIDDO Source, Engine & Examples
        shutil.copy2(REPO_ROOT / "kiddo.py", stage / "kiddo.py")
        shutil.copy2(REPO_ROOT / "SPEC.md", stage / "SPEC.md")
        shutil.copytree(
            REPO_ROOT / "kiddo",
            stage / "kiddo",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copytree(REPO_ROOT / "examples", stage / "examples")

        # 5. Native MSIX Entrypoint Shims (`KiddoStudio.exe`, `kiddo.exe`, `kid.exe`)
        bin_dir = stage / "bin"
        bin_dir.mkdir()
        cs_cli = Path(tmp) / "MsixCli.cs"
        cs_studio = Path(tmp) / "MsixStudio.cs"
        cs_cli.write_text(MSIX_CLI_CS, encoding="utf-8")
        cs_studio.write_text(MSIX_STUDIO_CS, encoding="utf-8")

        subprocess.run(
            [csc, "/nologo", "/optimize+", "/target:exe", *icon_flag, f"/out:{bin_dir / 'kiddo.exe'}", str(cs_cli)],
            check=True, capture_output=True,
        )
        shutil.copy2(bin_dir / "kiddo.exe", bin_dir / "kid.exe")
        subprocess.run(
            [csc, "/nologo", "/optimize+", "/target:winexe", *icon_flag, f"/out:{bin_dir / 'KiddoStudio.exe'}", str(cs_studio)],
            check=True, capture_output=True,
        )

        # 6. Build `.msix` OPC package
        _write_msix_zip(stage, out_msix)

    # Validate generated XML manifests
    with zipfile.ZipFile(out_msix, "r") as zf:
        ET.fromstring(zf.read("AppxManifest.xml"))
        ET.fromstring(zf.read("AppxBlockMap.xml"))
        ET.fromstring(zf.read("[Content_Types].xml"))

    size_mb = out_msix.stat().st_size / (1024 * 1024)
    print(f"Built Microsoft Store MSIX package: {out_msix} ({size_mb:.2f} MB)")
    return out_msix


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build Microsoft Store .msix package for KIDDO.")
    ap.add_argument("--name", default="ItzAjx.KIDDOProgrammingLanguage", help="Partner Center Package/Identity/Name")
    ap.add_argument("--publisher", default="CN=00000000-0000-0000-0000-000000000000", help="Partner Center Package/Identity/Publisher (CN=...)")
    ap.add_argument("--publisher-display", default="ItzAjx", help="Partner Center PublisherDisplayName")
    args = ap.parse_args()
    build_msix(identity_name=args.name, publisher=args.publisher, publisher_display=args.publisher_display)
