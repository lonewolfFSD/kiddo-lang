"""KIDDO Package & Project Manager (`kiddo pkg ...`)."""

from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from kiddo.devtools.registry_packages import OFFICIAL_PACKAGES, RegistryPackage

MANIFEST_FILE = "kiddo.json"


def user_kiddo_home() -> Path:
    return Path.home() / ".kiddo"


def global_packages_dir() -> Path:
    d = user_kiddo_home() / "packages"
    d.mkdir(parents=True, exist_ok=True)
    return d


def local_registry_dir() -> Path:
    d = user_kiddo_home() / "registry"
    d.mkdir(parents=True, exist_ok=True)
    return d


class PackageManager:
    """Manages `kiddo.json` projects, local `./packages`, global `~/.kiddo/packages`, and registries."""

    def __init__(self, project_dir: Optional[Path] = None, out_fn: Optional[Callable[[str], None]] = None) -> None:
        self.project_dir = (project_dir or Path.cwd()).resolve()
        self.out = out_fn if out_fn is not None else print

    @property
    def manifest_path(self) -> Path:
        return self.project_dir / MANIFEST_FILE

    @property
    def packages_dir(self) -> Path:
        return self.project_dir / "packages"

    def init_project(self, name: Optional[str] = None) -> Path:
        proj_name = name or self.project_dir.name.lower().replace(" ", "-")
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.packages_dir.mkdir(parents=True, exist_ok=True)

        if not self.manifest_path.exists():
            manifest = {
                "name": proj_name,
                "version": "0.1.0",
                "description": f"KIDDO project '{proj_name}'",
                "entry": "main.kid",
                "dependencies": {},
            }
            self._write_json(self.manifest_path, manifest)

        entry_file = self.project_dir / "main.kid"
        if not entry_file.exists():
            entry_file.write_text(
                f'# {proj_name} — Entry point\nshow("Welcome to {proj_name}!")\n',
                encoding="utf-8",
            )

        self.out(f"Initialized KIDDO project '{proj_name}' in {self.project_dir}")
        self.out(f"  Manifest : {self.manifest_path}")
        self.out(f"  Entry    : {entry_file}")
        self.out(f"  Packages : {self.packages_dir}")
        return self.manifest_path

    def search(self, query: str = "") -> list[dict[str, str]]:
        q = query.lower().strip()
        results: list[dict[str, str]] = []

        # 1. Official built-in registry
        for pkg in OFFICIAL_PACKAGES.values():
            if not q or q in pkg.name.lower() or q in pkg.description.lower():
                results.append(
                    {"name": pkg.name, "version": pkg.version, "source": "official", "description": pkg.description}
                )

        # 2. User-published local registry (~/.kiddo/registry)
        for sub in sorted(local_registry_dir().iterdir()):
            mfile = sub / MANIFEST_FILE
            if sub.is_dir() and mfile.exists():
                meta = self._read_json(mfile)
                pname = str(meta.get("name", sub.name))
                pdesc = str(meta.get("description", "Local published package"))
                if not q or q in pname.lower() or q in pdesc.lower():
                    if not any(r["name"] == pname for r in results):
                        results.append(
                            {
                                "name": pname,
                                "version": str(meta.get("version", "0.1.0")),
                                "source": "local-registry",
                                "description": pdesc,
                            }
                        )

        if not results:
            self.out(f"No packages matching '{query}'.")
        else:
            self.out(f"Available KIDDO Packages ({len(results)}):")
            for r in results:
                self.out(f"  {r['name']:<14} v{r['version']:<7} [{r['source']}] — {r['description']}")
        return results

    def install(self, spec: Optional[str] = None, global_install: bool = False) -> list[Path]:
        # If no spec given, install all dependencies from `kiddo.json`
        if not spec:
            if not self.manifest_path.exists():
                raise RuntimeError("No package specified and no 'kiddo.json' found in current directory.")
            manifest = self._read_json(self.manifest_path)
            deps = manifest.get("dependencies", {})
            if not deps:
                self.out("All dependencies up to date (0 dependencies in kiddo.json).")
                return []
            installed: list[Path] = []
            for dep_name in deps:
                installed.extend(self.install(dep_name, global_install=global_install))
            return installed

        dest_root = global_packages_dir() if global_install else self.packages_dir
        dest_root.mkdir(parents=True, exist_ok=True)

        # Case A: Install from HTTPS URL pointing to a `.kid` file
        if spec.startswith(("http://", "https://")):
            pkg_name = Path(spec.split("?")[0]).stem or "remote_pkg"
            pkg_dir = dest_root / pkg_name
            pkg_dir.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(spec, timeout=15) as resp:
                code_text = resp.read().decode("utf-8")
            (pkg_dir / "main.kid").write_text(code_text, encoding="utf-8")
            self._write_json(
                pkg_dir / MANIFEST_FILE,
                {"name": pkg_name, "version": "1.0.0", "entry": "main.kid", "description": f"Installed from {spec}"},
            )
            self._record_dependency(pkg_name, "1.0.0", global_install)
            self.out(f"Installed '{pkg_name}' from URL -> {pkg_dir}")
            return [pkg_dir]

        # Case B: Install from local folder or `.kid` file path
        cand_path = Path(spec)
        if cand_path.exists():
            if cand_path.is_file() and cand_path.suffix == ".kid":
                pkg_name = cand_path.stem
                pkg_dir = dest_root / pkg_name
                pkg_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cand_path, pkg_dir / "main.kid")
                self._write_json(
                    pkg_dir / MANIFEST_FILE,
                    {"name": pkg_name, "version": "0.1.0", "entry": "main.kid", "description": f"Local file {cand_path.name}"},
                )
                self._record_dependency(pkg_name, "0.1.0", global_install)
                self.out(f"Installed '{pkg_name}' -> {pkg_dir}")
                return [pkg_dir]

            if cand_path.is_dir():
                m_path = cand_path / MANIFEST_FILE
                meta = self._read_json(m_path) if m_path.exists() else {}
                pkg_name = str(meta.get("name", cand_path.name))
                version = str(meta.get("version", "0.1.0"))
                pkg_dir = dest_root / pkg_name
                if pkg_dir.exists():
                    shutil.rmtree(pkg_dir)
                shutil.copytree(cand_path, pkg_dir)
                self._record_dependency(pkg_name, version, global_install)
                self.out(f"Installed '{pkg_name}' v{version} -> {pkg_dir}")
                return [pkg_dir]

        # Case C: User's published local registry (`~/.kiddo/registry/<spec>`)
        pub_dir = local_registry_dir() / spec
        if pub_dir.is_dir():
            meta = self._read_json(pub_dir / MANIFEST_FILE) if (pub_dir / MANIFEST_FILE).exists() else {}
            version = str(meta.get("version", "0.1.0"))
            pkg_dir = dest_root / spec
            if pkg_dir.exists():
                shutil.rmtree(pkg_dir)
            shutil.copytree(pub_dir, pkg_dir)
            self._record_dependency(spec, version, global_install)
            self.out(f"Installed '{spec}' v{version} (local registry) -> {pkg_dir}")
            return [pkg_dir]

        # Case D: Official built-in registry
        if spec in OFFICIAL_PACKAGES:
            reg_pkg: RegistryPackage = OFFICIAL_PACKAGES[spec]
            pkg_dir = dest_root / reg_pkg.name
            pkg_dir.mkdir(parents=True, exist_ok=True)
            (pkg_dir / "main.kid").write_text(reg_pkg.source, encoding="utf-8")
            self._write_json(
                pkg_dir / MANIFEST_FILE,
                {
                    "name": reg_pkg.name,
                    "version": reg_pkg.version,
                    "description": reg_pkg.description,
                    "entry": "main.kid",
                },
            )
            self._record_dependency(reg_pkg.name, reg_pkg.version, global_install)
            scope_lbl = "globally" if global_install else "into project"
            self.out(f"Installed '{reg_pkg.name}' v{reg_pkg.version} {scope_lbl} -> {pkg_dir}")
            return [pkg_dir]

        avail = ", ".join(sorted(OFFICIAL_PACKAGES.keys()))
        raise RuntimeError(f"Package '{spec}' not found. Official packages: {avail}")

    def remove(self, name: str, global_install: bool = False) -> bool:
        dest_root = global_packages_dir() if global_install else self.packages_dir
        pkg_dir = dest_root / name
        removed = False
        if pkg_dir.exists():
            shutil.rmtree(pkg_dir)
            removed = True

        if not global_install and self.manifest_path.exists():
            manifest = self._read_json(self.manifest_path)
            deps = manifest.get("dependencies", {})
            if name in deps:
                del deps[name]
                self._write_json(self.manifest_path, manifest)

        if removed:
            self.out(f"Removed package '{name}'.")
        else:
            self.out(f"Package '{name}' is not installed.")
        return removed

    def list_installed(self, global_install: bool = False) -> list[dict[str, str]]:
        root = global_packages_dir() if global_install else self.packages_dir
        items: list[dict[str, str]] = []
        if root.is_dir():
            for sub in sorted(root.iterdir()):
                if sub.is_dir():
                    mfile = sub / MANIFEST_FILE
                    meta = self._read_json(mfile) if mfile.exists() else {}
                    items.append(
                        {
                            "name": str(meta.get("name", sub.name)),
                            "version": str(meta.get("version", "0.1.0")),
                            "description": str(meta.get("description", "")),
                        }
                    )
        scope = "Global (~/.kiddo/packages)" if global_install else f"Project ({root})"
        if not items:
            self.out(f"No packages installed in {scope}.")
        else:
            self.out(f"Installed Packages in {scope}:")
            for it in items:
                self.out(f"  {it['name']:<14} v{it['version']:<7} {it['description']}")
        return items

    def info(self, name: str) -> Optional[dict[str, Any]]:
        for base in (self.packages_dir / name, global_packages_dir() / name, local_registry_dir() / name):
            if base.is_dir() and (base / MANIFEST_FILE).exists():
                meta = self._read_json(base / MANIFEST_FILE)
                self.out(json.dumps(meta, indent=2))
                return meta
        if name in OFFICIAL_PACKAGES:
            p = OFFICIAL_PACKAGES[name]
            meta = {"name": p.name, "version": p.version, "description": p.description, "registry": "official"}
            self.out(json.dumps(meta, indent=2))
            return meta
        self.out(f"No info found for package '{name}'.")
        return None

    def publish(self, source_dir: Optional[Path] = None) -> Path:
        src = (source_dir or self.project_dir).resolve()
        mfile = src / MANIFEST_FILE
        if not mfile.exists():
            raise RuntimeError(f"Cannot publish '{src}': missing '{MANIFEST_FILE}'. Run 'kiddo pkg init' first.")
        meta = self._read_json(mfile)
        name = str(meta.get("name", src.name))
        version = str(meta.get("version", "0.1.0"))
        dest = local_registry_dir() / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("packages", "dist", "__pycache__", ".git"))
        self.out(f"Published '{name}' v{version} to local registry -> {dest}")
        return dest

    def resolve_entry_script(self) -> Path:
        if not self.manifest_path.exists():
            raise RuntimeError(f"No '{MANIFEST_FILE}' found in {self.project_dir}. Run 'kiddo pkg init' first.")
        meta = self._read_json(self.manifest_path)
        entry = str(meta.get("entry", "main.kid"))
        entry_path = (self.project_dir / entry).resolve()
        if not entry_path.exists():
            raise RuntimeError(f"Entry script '{entry}' specified in kiddo.json was not found.")
        return entry_path

    def _record_dependency(self, name: str, version: str, global_install: bool) -> None:
        if global_install or not self.manifest_path.exists():
            return
        manifest = self._read_json(self.manifest_path)
        deps = manifest.setdefault("dependencies", {})
        deps[name] = f"^{version}"
        self._write_json(self.manifest_path, manifest)

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, data: dict[str, Any]) -> None:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def find_installed_package_entry(module_spec: str, search_roots: list[Path]) -> Optional[Path]:
    """Locate `<pkg>/main.kid` or `<pkg>/<pkg>.kid` across project & global `packages/` folders."""
    pkg_Containers: list[Path] = []
    for r in search_roots:
        pkg_Containers.append(r / "packages" / module_spec)
        if r.name == "packages":
            pkg_Containers.append(r / module_spec)
    pkg_Containers.append(global_packages_dir() / module_spec)

    for pkg_dir in pkg_Containers:
        if not pkg_dir.is_dir():
            continue
        mfile = pkg_dir / MANIFEST_FILE
        if mfile.exists():
            try:
                meta = json.loads(mfile.read_text(encoding="utf-8"))
                entry_rel = str(meta.get("entry", "main.kid"))
                cand = pkg_dir / entry_rel
                if cand.is_file():
                    return cand.resolve()
            except Exception:
                pass
        for fallback in (pkg_dir / "main.kid", pkg_dir / f"{module_spec}.kid"):
            if fallback.is_file():
                return fallback.resolve()
    return None
