"""Builds `dist/KiddoStudio.exe` — windowless native desktop launcher for KIDDO Studio IDE."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WIN_IDE_STUB_CS = r'''using System;
using System.Diagnostics;
using System.IO;

internal static class KiddoStudioLauncher
{
    private const string PYTHONW_EXE = @"__PYTHONW_EXE__";
    private const string PYTHON_EXE = @"__PYTHON_EXE__";
    private const string KIDDO_SCRIPT = @"__KIDDO_SCRIPT__";
    private const string DEFAULT_WORKSPACE = @"__DEFAULT_WORKSPACE__";

    [STAThread]
    private static int Main(string[] args)
    {
        string py = File.Exists(PYTHONW_EXE) ? PYTHONW_EXE : PYTHON_EXE;
        string quoted = "\"" + KIDDO_SCRIPT + "\" ide";
        if (args.Length == 0)
        {
            quoted += " \"" + DEFAULT_WORKSPACE + "\"";
        }
        else
        {
            foreach (string a in args)
            {
                quoted += " \"" + a.Replace("\"", "\\\"") + "\"";
            }
        }

        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = py,
            Arguments = quoted,
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = Directory.Exists(DEFAULT_WORKSPACE) ? DEFAULT_WORKSPACE : Environment.CurrentDirectory
        };

        Process.Start(psi);
        return 0;
    }
}
'''


def build_ide_exe() -> Path | None:
    if os.name != "nt":
        print("Skipping Windows .exe launcher on non-Windows OS (use 'kiddo ide').")
        return None

    csc = shutil.which("csc") or r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    if not Path(csc).exists():
        raise RuntimeError("Could not find csc.exe on Windows.")

    repo_root = Path(__file__).resolve().parent.parent
    dist_dir = repo_root / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    out_exe = dist_dir / "KiddoStudio.exe"
    ico_path = repo_root / "assets" / "kiddo.ico"
    icon_arg = [f"/win32icon:{ico_path}"] if ico_path.exists() else []

    py_exe = Path(sys.executable).resolve()
    pyw_exe = py_exe.with_name("pythonw.exe")
    kiddo_script = repo_root / "kiddo.py"

    cs_code = (
        WIN_IDE_STUB_CS.replace("__PYTHONW_EXE__", str(pyw_exe))
        .replace("__PYTHON_EXE__", str(py_exe))
        .replace("__KIDDO_SCRIPT__", str(kiddo_script))
        .replace("__DEFAULT_WORKSPACE__", str(repo_root))
    )

    with tempfile.TemporaryDirectory() as tmp:
        cs_file = Path(tmp) / "KiddoStudioLauncher.cs"
        cs_file.write_text(cs_code, encoding="utf-8")
        cmd = [
            str(csc),
            "/nologo",
            "/optimize+",
            "/target:winexe",
            *icon_arg,
            f"/out:{out_exe}",
            str(cs_file),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_exe.exists():
            raise RuntimeError(f"Failed building KiddoStudio.exe:\n{res.stdout}\n{res.stderr}")

    print(f"Built standalone KIDDO Studio IDE application: {out_exe}")
    return out_exe


if __name__ == "__main__":
    build_ide_exe()
