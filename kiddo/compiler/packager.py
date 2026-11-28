"""
Standalone Executable Packager for KIDDO (`kiddo build`).

Compiles a `.kid` program into optimized `.kidc` bytecode, packages the KIDDO VM +
`.kidc` payload into a self-contained `.pyz` archive, and on Windows emits a **true
Zero-Python Standalone `.exe`** by embedding a compact, isolated CPython runtime
bundle (`python.exe` + `pythonXY.dll` + zipped stdlib + essential `.pyd`/`.dll`s)
directly inside the `.exe` resource table so the resulting `.exe` runs on any clean
Windows 10/11 PC **without Python installed**.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from kiddo.compiler.bytecode import encode_kidc_bytes, save_kidc
from kiddo.compiler.codegen import compile_source

PYZ_MAIN_ENTRY = '''# Auto-generated KIDDO Standalone Bytecode Runner
import sys
import zipfile
from pathlib import Path

_archive_root = str(Path(__file__).resolve().parent)
if _archive_root not in sys.path:
    sys.path.insert(0, _archive_root)

from kiddo.compiler.bytecode import decode_kidc_bytes
from kiddo.compiler.vm import VirtualMachine
from kiddo.errors import KiddoError


def _run() -> int:
    archive_path = Path(__file__).resolve().parent
    with zipfile.ZipFile(archive_path, "r") as zf:
        kidc_bytes = zf.read("__kiddo_payload__.kidc")

    chunk = decode_kidc_bytes(kidc_bytes)
    vm = VirtualMachine(base_dir=Path.cwd())
    try:
        vm.execute_chunk(chunk)
        return 0
    except KiddoError as err:
        print(err.format_report(vm.sources), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(_run())
'''

WIN_CSHARP_STUB = r'''using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;

internal static class KiddoStandaloneLauncher
{
    private const string BUNDLE_HASH = "__BUNDLE_HASH__";
    private const string RUNTIME_HASH = "__RUNTIME_HASH__";
    private const bool HAS_EMBEDDED_RUNTIME = __HAS_EMBEDDED_RUNTIME__;
    private const string FALLBACK_PYTHON = @"__FALLBACK_PYTHON__";

    private static int Main(string[] args)
    {
        try
        {
            string baseCache = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "KiddoStandaloneRuntime"
            );
            string appDir = Path.Combine(baseCache, "apps", BUNDLE_HASH);
            Directory.CreateDirectory(appDir);
            string pyzPath = Path.Combine(appDir, "app.pyz");

            if (!File.Exists(pyzPath))
            {
                ExtractResourceToFile("payload.pyz", pyzPath);
            }

            string pythonExe = ResolvePython(baseCache);
            string quotedArgs = "\"" + pyzPath + "\"";
            foreach (string a in args)
            {
                quotedArgs += " \"" + a.Replace("\"", "\\\"") + "\"";
            }

            ProcessStartInfo psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = quotedArgs,
                UseShellExecute = false,
                WorkingDirectory = Environment.CurrentDirectory
            };

            using (Process proc = Process.Start(psi))
            {
                proc.WaitForExit();
                return proc.ExitCode;
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("[KIDDO Launcher Error] " + ex.Message);
            return 1;
        }
    }

    private static void ExtractResourceToFile(string resourceName, string destPath)
    {
        using (Stream res = Assembly.GetExecutingAssembly().GetManifestResourceStream(resourceName))
        {
            if (res == null)
            {
                throw new InvalidOperationException("Missing embedded resource: " + resourceName);
            }
            string tmpPath = destPath + "." + Process.GetCurrentProcess().Id + ".tmp";
            using (FileStream fs = File.Create(tmpPath))
            {
                res.CopyTo(fs);
            }
            if (!File.Exists(destPath))
            {
                try { File.Move(tmpPath, destPath); }
                catch { if (File.Exists(tmpPath)) File.Delete(tmpPath); }
            }
            else
            {
                File.Delete(tmpPath);
            }
        }
    }

    private static string ResolvePython(string baseCache)
    {
        if (HAS_EMBEDDED_RUNTIME)
        {
            string rtDir = Path.Combine(baseCache, "rt_" + RUNTIME_HASH);
            string embeddedPy = Path.Combine(rtDir, "python.exe");
            if (!File.Exists(embeddedPy))
            {
                string parentDir = Path.GetDirectoryName(rtDir);
                Directory.CreateDirectory(parentDir);
                string tmpDir = rtDir + "_tmp_" + Process.GetCurrentProcess().Id;
                if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
                Directory.CreateDirectory(tmpDir);

                string tmpZip = tmpDir + ".zip";
                ExtractResourceToFile("runtime.zip", tmpZip);
                ZipFile.ExtractToDirectory(tmpZip, tmpDir);
                File.Delete(tmpZip);

                if (!Directory.Exists(rtDir))
                {
                    try { Directory.Move(tmpDir, rtDir); }
                    catch
                    {
                        if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
                    }
                }
                else
                {
                    Directory.Delete(tmpDir, true);
                }
            }
            if (File.Exists(embeddedPy))
            {
                return embeddedPy;
            }
        }

        if (!string.IsNullOrEmpty(FALLBACK_PYTHON) && File.Exists(FALLBACK_PYTHON))
        {
            return FALLBACK_PYTHON;
        }
        return "python";
    }
}
'''

STDLIB_EXCLUDE_DIRS = {
    "site-packages",
    "test",
    "tests",
    "idlelib",
    "turtledemo",
    "ensurepip",
    "venv",
    "lib2to3",
    "distutils",
    "pydoc_data",
    "__pycache__",
    "config",
}

ESSENTIAL_DLL_PATTERNS = (
    "_socket.pyd",
    "select.pyd",
    "_overlapped.pyd",
    "_asyncio.pyd",
    "_queue.pyd",
    "_ctypes.pyd",
    "libffi*.dll",
    "pyexpat.pyd",
    "_elementtree.pyd",
    "_ssl.pyd",
    "_hashlib.pyd",
    "libssl*.dll",
    "libcrypto*.dll",
    "_bz2.pyd",
    "_lzma.pyd",
    "_decimal.pyd",
    "_uuid.pyd",
    "_zoneinfo.pyd",
    "unicodedata.pyd",
    "winsound.pyd",
)

GUI_DLL_PATTERNS = (
    "_tkinter.pyd",
    "tcl86t.dll",
    "tk86t.dll",
)


@dataclass
class BuildArtifacts:
    kidc_path: Path
    pyz_path: Path
    exe_path: Optional[Path]
    bundled_runtime: bool = False


def _source_needs_gui(source_text: str) -> bool:
    return bool(re.search(r"\b(?:turtle|game)\b", source_text))


def get_or_build_windows_embed_runtime(include_gui: bool = False) -> Optional[tuple[Path, str]]:
    """
    Build (and cache in `~/.kiddo/runtime-cache/`) a compact, self-contained Windows
    CPython embeddable runtime archive from `sys.base_prefix` so `kiddo build` produces
    zero-Python standalone `.exe` files offline in <1s!
    """
    if os.name != "nt":
        return None

    base = Path(sys.base_prefix).resolve()
    ver_tag = f"{sys.version_info.major}{sys.version_info.minor}"
    py_exe = base / "python.exe"
    py_dll = base / f"python{ver_tag}.dll"
    lib_dir = base / "Lib"
    dlls_dir = base / "DLLs"

    if not (py_exe.is_file() and py_dll.is_file() and lib_dir.is_dir()):
        return None

    variant = "gui" if include_gui else "console"
    cache_dir = Path.home() / ".kiddo" / "runtime-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = f"py{ver_tag}-{sys.version_info.micro}-{variant}-v1"
    runtime_zip = cache_dir / f"{cache_key}.zip"

    if not runtime_zip.is_file():
        # 1. Build compressed inner `pythonXY.zip` stdlib archive in memory
        stdlib_buf = io.BytesIO()
        skip_dirs = set(STDLIB_EXCLUDE_DIRS)
        if not include_gui:
            skip_dirs.add("tkinter")

        with zipfile.ZipFile(stdlib_buf, "w", compression=zipfile.ZIP_DEFLATED) as szf:
            for fpath in sorted(lib_dir.rglob("*.py")):
                rel_parts = fpath.relative_to(lib_dir).parts
                if any(part in skip_dirs or part.startswith("__pycache__") for part in rel_parts):
                    continue
                szf.write(fpath, arcname=fpath.relative_to(lib_dir).as_posix())

        stdlib_bytes = stdlib_buf.getvalue()
        pth_content = f"python{ver_tag}.zip\n.\n"

        # 2. Assemble outer `runtime.zip` matching Windows Embeddable Package layout
        tmp_zip = runtime_zip.with_suffix(f".{os.getpid()}.tmp")
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as rzf:
            rzf.write(py_exe, arcname="python.exe")
            pyw = base / "pythonw.exe"
            if pyw.is_file():
                rzf.write(pyw, arcname="pythonw.exe")
            rzf.write(py_dll, arcname=py_dll.name)
            py3_dll = base / "python3.dll"
            if py3_dll.is_file():
                rzf.write(py3_dll, arcname="python3.dll")
            for vc_dll in sorted(base.glob("vcruntime*.dll")):
                rzf.write(vc_dll, arcname=vc_dll.name)

            # Store pre-compressed `pythonXY.zip` with ZIP_STORED so we don't double-compress
            zi = zipfile.ZipInfo(f"python{ver_tag}.zip")
            zi.compress_type = zipfile.ZIP_STORED
            rzf.writestr(zi, stdlib_bytes)
            rzf.writestr(f"python{ver_tag}._pth", pth_content)

            if dlls_dir.is_dir():
                patterns = list(ESSENTIAL_DLL_PATTERNS) + (list(GUI_DLL_PATTERNS) if include_gui else [])
                added: set[str] = set()
                for pat in patterns:
                    for item in sorted(dlls_dir.glob(pat)):
                        if item.is_file() and item.name not in added:
                            added.add(item.name)
                            rzf.write(item, arcname=item.name)

            if include_gui:
                tcl_dir = base / "tcl"
                if tcl_dir.is_dir():
                    for sub in ("tcl8.6", "tk8.6"):
                        src_sub = tcl_dir / sub
                        if src_sub.is_dir():
                            for tf in sorted(src_sub.rglob("*")):
                                if tf.is_file():
                                    rzf.write(tf, arcname="lib/" + tf.relative_to(tcl_dir).as_posix())

        if runtime_zip.exists():
            tmp_zip.unlink(missing_ok=True)
        else:
            tmp_zip.replace(runtime_zip)

    rt_hash = hashlib.sha256(runtime_zip.read_bytes()).hexdigest()[:12]
    return runtime_zip, rt_hash


def build_standalone(
    source_file: str | Path,
    output_path: Optional[str | Path] = None,
    optimize: bool = True,
    standalone: bool = True,
) -> BuildArtifacts:
    """
    Compile `source_file` into `.kidc`, `.pyz`, and (on Windows) a standalone `.exe`.
    When `standalone=True` (default), embeds a self-contained CPython runtime inside
    the `.exe` so it runs on any Windows PC without Python installed!
    """
    src_path = Path(source_file).resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Source file not found: '{source_file}'")

    source_text = src_path.read_text(encoding="utf-8")
    chunk, _, _ = compile_source(source_text, filename=src_path.name, optimize=optimize)
    kidc_bytes = encode_kidc_bytes(chunk)

    if output_path is not None:
        out_target = Path(output_path).resolve()
        out_dir = out_target.parent
        stem = out_target.stem
    else:
        out_dir = src_path.parent.parent / "dist" if src_path.parent.name == "examples" else (src_path.parent / "dist")
        stem = src_path.stem

    out_dir.mkdir(parents=True, exist_ok=True)

    kidc_path = out_dir / f"{stem}.kidc"
    save_kidc(chunk, kidc_path)

    pyz_path = out_dir / f"{stem}.pyz"
    _create_pyz_bundle(pyz_path, kidc_bytes)

    exe_path: Optional[Path] = None
    bundled_rt = False
    if os.name == "nt":
        csc = _find_windows_csc()
        if csc is not None:
            target_exe = (
                Path(output_path).resolve()
                if (output_path is not None and str(output_path).lower().endswith(".exe"))
                else (out_dir / f"{stem}.exe")
            )
            rt_info = (
                get_or_build_windows_embed_runtime(include_gui=_source_needs_gui(source_text))
                if standalone
                else None
            )
            _compile_windows_exe(csc, pyz_path, target_exe, runtime_info=rt_info)
            exe_path = target_exe
            bundled_rt = rt_info is not None

    return BuildArtifacts(
        kidc_path=kidc_path,
        pyz_path=pyz_path,
        exe_path=exe_path,
        bundled_runtime=bundled_rt,
    )


def _create_pyz_bundle(pyz_path: Path, kidc_bytes: bytes) -> None:
    kiddo_pkg_dir = Path(__file__).resolve().parent.parent  # .../kiddo
    buf_path = pyz_path.with_suffix(".pyz.tmp")

    with buf_path.open("wb") as raw_fh:
        raw_fh.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(raw_fh, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for py_file in sorted(kiddo_pkg_dir.rglob("*.py")):
                if "__pycache__" in py_file.parts or "ide" in py_file.parts:
                    continue
                arcname = "kiddo/" + py_file.relative_to(kiddo_pkg_dir).as_posix()
                zf.write(py_file, arcname=arcname)
            zf.writestr("__kiddo_payload__.kidc", kidc_bytes)
            zf.writestr("__main__.py", PYZ_MAIN_ENTRY)

    if pyz_path.exists():
        pyz_path.unlink()
    buf_path.rename(pyz_path)
    try:
        pyz_path.chmod(0o755)
    except OSError:
        pass


def _find_windows_csc() -> Optional[Path]:
    which_csc = shutil.which("csc")
    if which_csc:
        return Path(which_csc)
    candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def _compile_windows_exe(
    csc_path: Path,
    pyz_path: Path,
    exe_path: Path,
    runtime_info: Optional[tuple[Path, str]] = None,
) -> None:
    digest = hashlib.sha256(pyz_path.read_bytes()).hexdigest()[:16]
    has_rt = runtime_info is not None
    rt_hash = runtime_info[1] if runtime_info is not None else "none"
    py_exe = "" if has_rt else str(Path(sys.executable).resolve()).replace('"', "")

    cs_source = (
        WIN_CSHARP_STUB.replace("__BUNDLE_HASH__", digest)
        .replace("__RUNTIME_HASH__", rt_hash)
        .replace("__HAS_EMBEDDED_RUNTIME__", "true" if has_rt else "false")
        .replace("__FALLBACK_PYTHON__", py_exe)
    )
    ico_cand = Path(__file__).resolve().parent.parent.parent / "assets" / "kiddo.ico"
    icon_arg = [f"/win32icon:{ico_cand}"] if ico_cand.exists() else []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        cs_file = tmp_dir / "Launcher.cs"
        res_pyz = tmp_dir / "payload.pyz"
        cs_file.write_text(cs_source, encoding="utf-8")
        shutil.copy2(pyz_path, res_pyz)

        resource_args = [f"/resource:{res_pyz},payload.pyz"]
        if runtime_info is not None:
            res_rt = tmp_dir / "runtime.zip"
            shutil.copy2(runtime_info[0], res_rt)
            resource_args.append(f"/resource:{res_rt},runtime.zip")

        cmd = [
            str(csc_path),
            "/nologo",
            "/optimize+",
            "/target:exe",
            "/r:System.IO.Compression.dll",
            "/r:System.IO.Compression.FileSystem.dll",
            *icon_arg,
            f"/out:{exe_path}",
            *resource_args,
            str(cs_file),
        ]
        completed = subprocess.run(cmd, capture_output=True, text=True)
        if completed.returncode != 0 or not exe_path.exists():
            raise RuntimeError(f"Failed to compile Windows .exe stub:\n{completed.stdout}\n{completed.stderr}")
