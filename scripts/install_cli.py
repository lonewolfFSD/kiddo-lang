"""
Zero-dependency global installer for the `kiddo` CLI on Windows/macOS/Linux.
1. Registers `E:\\Kiddo` in Python's `site-packages/kiddo_lang.pth` so `python -m kiddo` works anywhere.
2. Compiles a real native `kiddo.exe` into Python's `Scripts/` folder on PATH (or symlink/shim on Unix)
   so `kiddo myfile.kid` works globally in PowerShell, CMD, Git Bash, and VS Code!
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

WIN_CLI_SHIM_CS = r'''using System;
using System.Diagnostics;

internal static class KiddoCliShim
{
    private const string PYTHON_EXE = @"__PYTHON_EXE__";
    private const string KIDDO_SCRIPT = @"__KIDDO_SCRIPT__";

    private static int Main(string[] args)
    {
        string quoted = "\"" + KIDDO_SCRIPT + "\"";
        foreach (string a in args)
        {
            quoted += " \"" + a.Replace("\"", "\\\"") + "\"";
        }

        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = PYTHON_EXE,
            Arguments = quoted,
            UseShellExecute = false,
            WorkingDirectory = Environment.CurrentDirectory
        };

        using (Process proc = Process.Start(psi))
        {
            proc.WaitForExit();
            return proc.ExitCode;
        }
    }
}
'''


def install_global_cli() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    kiddo_entry = repo_root / "kiddo.py"
    py_exe = Path(sys.executable).resolve()

    # 1. Write editable `.pth` file into site-packages
    purelib = Path(sysconfig.get_path("purelib"))
    pth_file = purelib / "kiddo_lang.pth"
    pth_file.write_text(str(repo_root) + "\n", encoding="utf-8")
    print(f"  Registered Python module path: {pth_file}")

    # 2. Install `kiddo.exe` (Windows) or `kiddo` executable script (POSIX) into Scripts/bin
    scripts_dir = Path(sysconfig.get_path("scripts"))
    scripts_dir.mkdir(parents=True, exist_ok=True)

    if os.name == "nt":
        target_exe = scripts_dir / "kiddo.exe"
        csc = _find_csc()
        ico_path = repo_root / "assets" / "kiddo.ico"
        icon_flag = [f"/win32icon:{ico_path}"] if ico_path.exists() else []
        if csc is not None:
            cs_code = (
                WIN_CLI_SHIM_CS.replace("__PYTHON_EXE__", str(py_exe))
                .replace("__KIDDO_SCRIPT__", str(kiddo_entry))
            )
            with tempfile.TemporaryDirectory() as tmp:
                cs_path = Path(tmp) / "KiddoCliShim.cs"
                cs_path.write_text(cs_code, encoding="utf-8")
                cmd = [
                    str(csc),
                    "/nologo",
                    "/optimize+",
                    "/target:exe",
                    *icon_flag,
                    f"/out:{target_exe}",
                    str(cs_path),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0:
                    raise RuntimeError(f"Failed compiling kiddo.exe:\n{res.stdout}\n{res.stderr}")
            kid_exe = scripts_dir / "kid.exe"
            shutil.copy2(target_exe, kid_exe)
            print(f"  Installed global CLI executables: {target_exe} & {kid_exe}")
        else:
            target_cmd = scripts_dir / "kiddo.cmd"
            target_cmd.write_text(f'@echo off\n"{py_exe}" "{kiddo_entry}" %*\n', encoding="utf-8")
            (scripts_dir / "kid.cmd").write_text(f'@echo off\n"{py_exe}" "{kiddo_entry}" %*\n', encoding="utf-8")
            print(f"  Installed global CLI launcher: {target_cmd}")

        # 3. Associate `.kid` files with the KIDDO icon in Windows File Explorer
        if ico_path.exists():
            try:
                import ctypes
                import winreg

                studio_exe = repo_root / "dist" / "KiddoStudio.exe"
                open_target = studio_exe if studio_exe.exists() else target_exe
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.kid") as k_ext:
                    winreg.SetValueEx(k_ext, "", 0, winreg.REG_SZ, "KIDDO.SourceFile")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\KIDDO.SourceFile") as k_prog:
                    winreg.SetValueEx(k_prog, "", 0, winreg.REG_SZ, "KIDDO Source File (.kid)")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\KIDDO.SourceFile\DefaultIcon") as k_ico:
                    winreg.SetValueEx(k_ico, "", 0, winreg.REG_SZ, f"{ico_path},0")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\KIDDO.SourceFile\shell\open\command") as k_cmd:
                    winreg.SetValueEx(k_cmd, "", 0, winreg.REG_SZ, f'"{open_target}" "%1"')
                ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
                print(f"  Registered Windows Explorer '.kid' icon: {ico_path}")
            except OSError:
                pass
    else:
        target_bin = scripts_dir / "kiddo"
        target_bin.write_text(f'#!/usr/bin/env bash\nexec "{py_exe}" "{kiddo_entry}" "$@"\n', encoding="utf-8")
        target_bin.chmod(0o755)
        print(f"  Installed global CLI launcher: {target_bin}")


def _find_csc() -> Path | None:
    found = shutil.which("csc")
    if found:
        return Path(found)
    for cand in (
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ):
        if cand.exists():
            return cand
    return None


if __name__ == "__main__":
    install_global_cli()
