"""
Packages `vscode-kiddo/` into a Visual Studio Marketplace-compliant `.vsix` archive.

Usage:
  python scripts/build_vsix.py                        # Uses publisher in package.json ('kiddo')
  python scripts/build_vsix.py --publisher kiddo-lang # Updates publisher ID & rebuilds .vsix
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CONTENT_TYPES_XML = '''<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json"/>
  <Default Extension=".js" ContentType="application/javascript"/>
  <Default Extension=".code-snippets" ContentType="application/json"/>
  <Default Extension=".svg" ContentType="image/svg+xml"/>
  <Default Extension=".png" ContentType="image/png"/>
  <Default Extension=".md" ContentType="text/markdown"/>
  <Default Extension=".txt" ContentType="text/plain"/>
  <Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
'''

VSIX_MANIFEST_TEMPLATE = '''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{ext_name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags>kiddo,kid,programming-language,compiler,bytecode</Tags>
    <Categories>Programming Languages,Snippets</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{vscode_engine}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
      <Property Id="Microsoft.VisualStudio.Services.Branding.Color" Value="#16161e"/>
      <Property Id="Microsoft.VisualStudio.Services.Branding.Theme" Value="dark"/>
    </Properties>
    <License>extension/LICENSE.txt</License>
    <Icon>extension/icons/kiddo-logo.png</Icon>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Changelog" Path="extension/CHANGELOG.md" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/icons/kiddo-logo.png" Addressable="true"/>
  </Assets>
</PackageManifest>
'''


def build_vsix(publisher_override: str | None = None) -> Path:
    repo_root = Path(__file__).resolve().parent.parent
    ext_dir = repo_root / "vscode-kiddo"
    pkg_json_path = ext_dir / "package.json"
    pkg_json = json.loads(pkg_json_path.read_text(encoding="utf-8"))

    if publisher_override:
        pkg_json["publisher"] = publisher_override.strip()
        pkg_json_path.write_text(json.dumps(pkg_json, indent=2) + "\n", encoding="utf-8")

    version = pkg_json.get("version", "1.0.0")
    publisher = pkg_json.get("publisher", "kiddo")
    ext_name = pkg_json.get("name", "kiddo-lang")
    display_name = pkg_json.get("displayName", "KIDDO Language Support (.kid)")
    description = pkg_json.get("description", "Official KIDDO (.kid) language extension.")
    vscode_engine = pkg_json.get("engines", {}).get("vscode", "^1.75.0")

    if not (ext_dir / "icons" / "kiddo-logo.png").exists():
        from scripts.generate_icons import generate_all_icons
        generate_all_icons()

    dist_dir = repo_root / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    vsix_path = dist_dir / f"{ext_name}-{version}.vsix"

    manifest_xml = VSIX_MANIFEST_TEMPLATE.format(
        ext_name=ext_name,
        version=version,
        publisher=publisher,
        display_name=display_name,
        description=description,
        vscode_engine=vscode_engine,
    )

    with zipfile.ZipFile(vsix_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("extension.vsixmanifest", manifest_xml)
        for file_path in sorted(ext_dir.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(ext_dir).as_posix()
                zf.write(file_path, arcname=f"extension/{rel}")

    latest = dist_dir / f"{ext_name}-latest.vsix"
    latest.write_bytes(vsix_path.read_bytes())

    print(f"Created Marketplace-ready VSIX (publisher='{publisher}'): {vsix_path}")
    return vsix_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build Marketplace-ready KIDDO .vsix extension")
    ap.add_argument("--publisher", help="Set/override VS Code Marketplace Publisher ID")
    parsed = ap.parse_args()
    build_vsix(publisher_override=parsed.publisher)
