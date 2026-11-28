"""
Standalone Executable Packager for KIDDO (`kiddo build`).

Compiles a `.kid` program into optimized `.kidc` bytecode, packages the KIDDO VM +
`.kidc` payload into a self-contained `.pyz` archive, and on Windows emits a native
standalone `.exe` launcher binary (using the built-in .NET `csc.exe` compiler).
"""

from __future__ import annotations

import hashlib
import os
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
using System.Reflection;

internal static class KiddoStandaloneLauncher
{
    private const string BUNDLE_HASH = "__BUNDLE_HASH__";
    private const string FALLBACK_PYTHON = @"__FALLBACK_PYTHON__";

    private static int Main(string[] args)
    {
        try
        {
            string cacheRoot = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "KiddoRuntime",
                BUNDLE_HASH
            );
            Directory.CreateDirectory(cacheRoot);
            string pyzPath = Path.Combine(cacheRoot, "app.pyz");

            if (!File.Exists(pyzPath))
            {
                using (Stream res = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.pyz"))
                {
                    if (res == null)
                    {
                        Console.Error.WriteLine("[KIDDO Launcher Error] Embedded bytecode payload missing.");
                        return 1;
                    }
                    string tmpPath = pyzPath + "." + Process.GetCurrentProcess().Id + ".tmp";
                    using (FileStream fs = File.Create(tmpPath))
                    {
                        res.CopyTo(fs);
                    }
                    if (!File.Exists(pyzPath))
                    {
                        File.Move(tmpPath, pyzPath);
                    }
                    else
                    {
                        File.Delete(tmpPath);
                    }
                }
            }

            string pythonExe = ResolvePython();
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

    private static string ResolvePython()
    {
        if (!string.IsNullOrEmpty(FALLBACK_PYTHON) && File.Exists(FALLBACK_PYTHON))
        {
            return FALLBACK_PYTHON;
        }
        return "python";
    }
}
'''


@dataclass
class BuildArtifacts:
    kidc_path: Path
    pyz_path: Path
    exe_path: Optional[Path]


def build_standalone(
    source_file: str | Path,
    output_path: Optional[str | Path] = None,
    optimize: bool = True,
) -> BuildArtifacts:
    """Compile `source_file` into `.kidc`, `.pyz`, and (on Windows) standalone `.exe`."""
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
    if os.name == "nt":
        csc = _find_windows_csc()
        if csc is not None:
            target_exe = (
                Path(output_path).resolve()
                if (output_path is not None and str(output_path).lower().endswith(".exe"))
                else (out_dir / f"{stem}.exe")
            )
            _compile_windows_exe(csc, pyz_path, target_exe)
            exe_path = target_exe

    return BuildArtifacts(kidc_path=kidc_path, pyz_path=pyz_path, exe_path=exe_path)


def _create_pyz_bundle(pyz_path: Path, kidc_bytes: bytes) -> None:
    kiddo_pkg_dir = Path(__file__).resolve().parent.parent  # .../kiddo
    buf_path = pyz_path.with_suffix(".pyz.tmp")

    with buf_path.open("wb") as raw_fh:
        raw_fh.write(b"#!/usr/bin/env python3\n")
        with zipfile.ZipFile(raw_fh, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for py_file in sorted(kiddo_pkg_dir.rglob("*.py")):
                if "__pycache__" in py_file.parts:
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


def _compile_windows_exe(csc_path: Path, pyz_path: Path, exe_path: Path) -> None:
    digest = hashlib.sha256(pyz_path.read_bytes()).hexdigest()[:16]
    py_exe = str(Path(sys.executable).resolve()).replace('"', "")
    cs_source = WIN_CSHARP_STUB.replace("__BUNDLE_HASH__", digest).replace("__FALLBACK_PYTHON__", py_exe)
    ico_cand = Path(__file__).resolve().parent.parent.parent / "assets" / "kiddo.ico"
    icon_arg = [f"/win32icon:{ico_cand}"] if ico_cand.exists() else []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        cs_file = tmp_dir / "Launcher.cs"
        res_pyz = tmp_dir / "payload.pyz"
        cs_file.write_text(cs_source, encoding="utf-8")
        shutil.copy2(pyz_path, res_pyz)

        cmd = [
            str(csc_path),
            "/nologo",
            "/optimize+",
            "/target:exe",
            *icon_arg,
            f"/out:{exe_path}",
            f"/resource:{res_pyz},payload.pyz",
            str(cs_file),
        ]
        completed = subprocess.run(cmd, capture_output=True, text=True)
        if completed.returncode != 0 or not exe_path.exists():
            raise RuntimeError(f"Failed to compile Windows .exe stub:\n{completed.stdout}\n{completed.stderr}")
