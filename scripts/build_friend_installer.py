"""
Builds the official Graphical Windows Setup Wizard (`dist/releases/KIDDO-Setup-v<version>.exe`)
and portable `.zip` archive embedding the official KIDDO purple 'K' logo!

Features of `KIDDO-Setup-v<version>.exe`:
- Native DPI-aware dark-violet graphical Setup Wizard (Welcome -> Options & Folder -> Progress -> Finish)
- Displays the custom KIDDO Purple 'K' brand logo
- Auto-detects Python 3.10+ (even if not on PATH) or offers 1-click install via Windows `winget`
- Installs `kiddo.exe`, `KiddoStudio.exe`, and `Uninstall-KIDDO.exe` (with custom `.ico` icon)
- Updates Windows User `PATH` + broadcasts `WM_SETTINGCHANGE` immediately
- Associates `.kid` files with the KIDDO icon + refreshes Explorer icons via `SHChangeNotify`
- Registers in Windows "Installed Apps" (`HKCU\\...\\Uninstall\\KIDDO`)
- Creates Desktop & Start Menu shortcuts + auto-installs the `.vsix` into VS Code
- Supports `--silent [--dir <target>]` for automated CLI upgrades & testing!
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kiddo import __version__

POST_INSTALL_PY = r'''"""Post-extraction installer helper invoked by KIDDO Setup Wizard."""
import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CLI_SHIM_CS = r"""using System;
using System.Diagnostics;
using System.IO;

internal static class KiddoGlobalShim
{
    private const string PYTHON_EXE = @"__PYTHON_EXE__";

    private static int Main(string[] args)
    {
        string installRoot = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, ".."));
        string kiddoPy = Path.Combine(installRoot, "kiddo.py");
        string py = File.Exists(PYTHON_EXE) ? PYTHON_EXE : "python";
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

IDE_SHIM_CS = r"""using System;
using System.Diagnostics;
using System.IO;

internal static class KiddoStudioShim
{
    private const string PYTHONW_EXE = @"__PYTHONW_EXE__";
    private const string PYTHON_EXE = @"__PYTHON_EXE__";

    [STAThread]
    private static int Main(string[] args)
    {
        string installRoot = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, ".."));
        string kiddoPy = Path.Combine(installRoot, "kiddo.py");
        string py = File.Exists(PYTHONW_EXE) ? PYTHONW_EXE : (File.Exists(PYTHON_EXE) ? PYTHON_EXE : "pythonw");
        string quoted = "\"" + kiddoPy + "\" ide";
        if (args.Length == 0) quoted += " \"" + Path.Combine(installRoot, "examples") + "\"";
        else foreach (string a in args) quoted += " \"" + a.Replace("\"", "\\\"") + "\"";

        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = py,
            Arguments = quoted,
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = installRoot
        };
        try { Process.Start(psi); }
        catch { psi.FileName = "python"; Process.Start(psi); }
        return 0;
    }
}
"""

UNINSTALL_CS = r"""using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class KiddoUninstaller
{
    [STAThread]
    private static int Main(string[] args)
    {
        string installRoot = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, ".."));
        bool silent = Array.IndexOf(args, "--silent") >= 0;
        if (!silent)
        {
            DialogResult dr = MessageBox.Show(
                "Uninstall KIDDO Programming Language and KIDDO Studio from:\n" + installRoot + "?",
                "Uninstall KIDDO",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question
            );
            if (dr != DialogResult.Yes) return 0;
        }

        try
        {
            // Remove bin from User PATH
            string binDir = Path.Combine(installRoot, "bin");
            using (RegistryKey envKey = Registry.CurrentUser.OpenSubKey("Environment", true))
            {
                if (envKey != null)
                {
                    string cur = (envKey.GetValue("Path", "", RegistryValueOptions.DoNotExpandEnvironmentNames) as string) ?? "";
                    string[] parts = cur.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
                    var kept = new System.Collections.Generic.List<string>();
                    foreach (string p in parts)
                    {
                        if (!string.Equals(p.TrimEnd('\\'), binDir.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
                            kept.Add(p);
                    }
                    envKey.SetValue("Path", string.Join(";", kept), RegistryValueKind.ExpandString);
                }
            }
            Registry.CurrentUser.DeleteSubKeyTree(@"Software\Classes\.kid", false);
            Registry.CurrentUser.DeleteSubKeyTree(@"Software\Classes\KIDDO.SourceFile", false);
            Registry.CurrentUser.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\KIDDO", false);

            string deskLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "KIDDO Studio.lnk");
            if (File.Exists(deskLnk)) File.Delete(deskLnk);

            string startLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "KIDDO Studio.lnk");
            if (File.Exists(startLnk)) File.Delete(startLnk);

            // Self-cleanup directory via cmd after process exits
            ProcessStartInfo psi = new ProcessStartInfo
            {
                FileName = "cmd.exe",
                Arguments = "/C ping 127.0.0.1 -n 2 > nul & rmdir /s /q \"" + installRoot + "\"",
                CreateNoWindow = true,
                UseShellExecute = false
            };
            Process.Start(psi);
        }
        catch { }

        if (!silent)
            MessageBox.Show("KIDDO has been uninstalled.", "Uninstall KIDDO", MessageBoxButtons.OK, MessageBoxIcon.Information);
        return 0;
    }
}
"""


def _broadcast_windows_refresh() -> None:
    if os.name != "nt":
        return
    try:
        HWND_BROADCAST = 0xFFFF
        WM_SETTINGCHANGE = 0x001A
        SMTO_ABORTIFHUNG = 0x0002
        res = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 2000, ctypes.byref(res)
        )
        # SHCNE_ASSOCCHANGED = 0x08000000 -> refreshes `.kid` file icons in Windows Explorer immediately!
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def _create_shortcut(lnk_path: Path, target: Path, work_dir: Path, icon: Path) -> None:
    ps = (
        f'$s=(New-Object -COM WScript.Shell).CreateShortcut("{lnk_path}");'
        f'$s.TargetPath="{target}";'
        f'$s.WorkingDirectory="{work_dir}";'
        f'$s.IconLocation="{icon},0";'
        f'$s.Description="KIDDO Studio IDE";'
        f'$s.Save()'
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add-path", action="store_true")
    ap.add_argument("--assoc-kid", action="store_true")
    ap.add_argument("--shortcuts", action="store_true")
    ap.add_argument("--vscode", action="store_true")
    ap.add_argument("--register-uninstall", action="store_true")
    ap.add_argument("--version", default="1.0.0")
    args = ap.parse_args()

    install_dir = Path(__file__).resolve().parent
    bin_dir = install_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    ico_path = install_dir / "assets" / "kiddo.ico"

    py_exe = Path(sys.executable).resolve()
    pyw_exe = py_exe.with_name("pythonw.exe")

    print("[Step 1/5] Compiling native KIDDO launchers (kiddo.exe, KiddoStudio.exe, Uninstall-KIDDO.exe)...", flush=True)
    csc = shutil.which("csc") or r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    icon_flag = [f"/win32icon:{ico_path}"] if ico_path.exists() else []

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        cli_cs = t / "cli.cs"
        ide_cs = t / "ide.cs"
        un_cs = t / "uninstall.cs"

        cli_cs.write_text(CLI_SHIM_CS.replace("__PYTHON_EXE__", str(py_exe)), encoding="utf-8")
        ide_cs.write_text(
            IDE_SHIM_CS.replace("__PYTHONW_EXE__", str(pyw_exe)).replace("__PYTHON_EXE__", str(py_exe)),
            encoding="utf-8",
        )
        un_cs.write_text(UNINSTALL_CS, encoding="utf-8")

        subprocess.run(
            [csc, "/nologo", "/optimize+", "/target:exe", *icon_flag, f"/out:{bin_dir / 'kiddo.exe'}", str(cli_cs)],
            check=True, capture_output=True,
        )
        shutil.copy2(bin_dir / "kiddo.exe", bin_dir / "kid.exe")
        subprocess.run(
            [csc, "/nologo", "/optimize+", "/target:winexe", *icon_flag, f"/out:{bin_dir / 'KiddoStudio.exe'}", str(ide_cs)],
            check=True, capture_output=True,
        )
        subprocess.run(
            [csc, "/nologo", "/optimize+", "/target:winexe", "/r:System.Windows.Forms.dll", *icon_flag, f"/out:{bin_dir / 'Uninstall-KIDDO.exe'}", str(un_cs)],
            check=True, capture_output=True,
        )

    if os.name == "nt":
        import winreg

        if args.add_path:
            print("[Step 2/5] Adding KIDDO bin folder to Windows User PATH...", flush=True)
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
                try:
                    cur_path, reg_type = winreg.QueryValueEx(key, "Path")
                except FileNotFoundError:
                    cur_path, reg_type = "", winreg.REG_EXPAND_SZ
                parts = [p for p in cur_path.split(";") if p.strip()]
                if str(bin_dir).lower().rstrip("\\") not in [p.lower().rstrip("\\") for p in parts]:
                    parts.append(str(bin_dir))
                    winreg.SetValueEx(key, "Path", 0, reg_type, ";".join(parts))

        if args.assoc_kid:
            print("[Step 3/5] Associating '.kid' files with KIDDO icon & KIDDO Studio...", flush=True)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.kid") as k_ext:
                winreg.SetValueEx(k_ext, "", 0, winreg.REG_SZ, "KIDDO.SourceFile")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\KIDDO.SourceFile") as k_prog:
                winreg.SetValueEx(k_prog, "", 0, winreg.REG_SZ, "KIDDO Source File (.kid)")
            if ico_path.exists():
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\KIDDO.SourceFile\DefaultIcon") as k_ico:
                    winreg.SetValueEx(k_ico, "", 0, winreg.REG_SZ, f"{ico_path},0")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\KIDDO.SourceFile\shell\open\command") as k_cmd:
                winreg.SetValueEx(k_cmd, "", 0, winreg.REG_SZ, f'"{bin_dir / "KiddoStudio.exe"}" "%1"')

        if args.register_uninstall:
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall\KIDDO",
            ) as uk:
                winreg.SetValueEx(uk, "DisplayName", 0, winreg.REG_SZ, "KIDDO Programming Language & Studio")
                winreg.SetValueEx(uk, "DisplayVersion", 0, winreg.REG_SZ, args.version)
                winreg.SetValueEx(uk, "Publisher", 0, winreg.REG_SZ, "KIDDO Language")
                winreg.SetValueEx(uk, "DisplayIcon", 0, winreg.REG_SZ, f"{ico_path},0")
                winreg.SetValueEx(uk, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
                winreg.SetValueEx(uk, "UninstallString", 0, winreg.REG_SZ, f'"{bin_dir / "Uninstall-KIDDO.exe"}"')
                winreg.SetValueEx(uk, "NoModify", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(uk, "NoRepair", 0, winreg.REG_DWORD, 1)

        if args.shortcuts:
            print("[Step 4/5] Creating Desktop & Start Menu shortcuts...", flush=True)
            desktop = Path.home() / "Desktop"
            if desktop.is_dir():
                _create_shortcut(desktop / "KIDDO Studio.lnk", bin_dir / "KiddoStudio.exe", install_dir, ico_path)
            start_programs = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"
            if start_programs.is_dir():
                _create_shortcut(start_programs / "KIDDO Studio.lnk", bin_dir / "KiddoStudio.exe", install_dir, ico_path)

        _broadcast_windows_refresh()

    if args.vscode:
        print("[Step 5/5] Installing KIDDO Language Support (.kid) into VS Code...", flush=True)
        vsix_files = list((install_dir / "vsix").glob("*.vsix"))
        candidates = [
            shutil.which("code"),
            str(Path(os.environ.get("LOCALAPPDATA", "")) / r"Programs\Microsoft VS Code\bin\code.cmd"),
            r"C:\Program Files\Microsoft VS Code\bin\code.cmd",
        ]
        code_bin = next((c for c in candidates if c and Path(c).exists()), None)
        if vsix_files and code_bin:
            subprocess.run([code_bin, "--install-extension", str(vsix_files[0]), "--force"], capture_output=True)
            print("  -> Installed KIDDO extension into VS Code!", flush=True)
        else:
            print("  -> VS Code CLI not detected (skipped; .vsix saved in vsix/ folder).", flush=True)

    print("Installation complete!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

WIZARD_EXE_CS = r'''using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

internal static class KiddoSetupProgram
{
    internal const string VERSION = "__VERSION__";

    [DllImport("user32.dll")]
    private static extern bool SetProcessDPIAware();

    [DllImport("user32.dll")]
    private static extern bool SetProcessDpiAwarenessContext(IntPtr dpiContext);

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            if (!SetProcessDpiAwarenessContext(new IntPtr(-4))) SetProcessDPIAware();
        }
        catch
        {
            try { SetProcessDPIAware(); } catch { }
        }

        // Headless --silent mode for automated testing, Microsoft Store, & `kiddo upgrade`
        if (Array.IndexOf(args, "--silent") >= 0 || Array.IndexOf(args, "/silent") >= 0 || Array.IndexOf(args, "/S") >= 0)
        {
            string customDir = null;
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (args[i] == "--dir") customDir = args[i + 1];
            }
            bool isolatedTest = customDir != null;
            string dest = customDir ?? Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs", "Kiddo"
            );
            string py = InstallerEngine.FindOrExtractPythonExe(dest, Console.WriteLine);
            if (py == null) { Console.Error.WriteLine("Python 3.10+ runtime unavailable."); return 1; }
            return InstallerEngine.RunInstall(
                py,
                dest,
                addPath: !isolatedTest,
                assocKid: !isolatedTest,
                shortcuts: !isolatedTest,
                vscode: !isolatedTest,
                regUninstall: !isolatedTest,
                onLog: Console.WriteLine,
                onProgress: _ => { }
            );
        }

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupWizardForm());
        return 0;
    }
}

internal static class InstallerEngine
{
    internal static string FindOrExtractPythonExe(string destDir, Action<string> onLog)
    {
        string existing = FindPythonExe();
        if (existing != null) return existing;

        try
        {
            string rtDir = Path.Combine(destDir, "runtime");
            string rtPy = Path.Combine(rtDir, "python.exe");
            if (!File.Exists(rtPy))
            {
                using (Stream res = Assembly.GetExecutingAssembly().GetManifestResourceStream("runtime.zip"))
                {
                    if (res == null) return null;
                    if (onLog != null) onLog("Extracting bundled self-contained Python runtime...");
                    Directory.CreateDirectory(rtDir);
                    string tmpZip = Path.Combine(Path.GetTempPath(), "kiddo_rt_" + Guid.NewGuid().ToString("N") + ".zip");
                    using (FileStream fs = File.Create(tmpZip)) res.CopyTo(fs);
                    ZipFile.ExtractToDirectory(tmpZip, rtDir);
                    File.Delete(tmpZip);
                }
            }
            if (File.Exists(rtPy)) return rtPy;
        }
        catch { }
        return null;
    }

    internal static string FindPythonExe()
    {
        string[] cmds = new[] { "python", "python3" };
        foreach (string c in cmds)
        {
            if (ProbePython(c)) return c;
        }
        // Check standard Windows per-user Python install paths even if user forgot PATH!
        string localPrograms = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Programs", "Python"
        );
        if (Directory.Exists(localPrograms))
        {
            string[] dirs = Directory.GetDirectories(localPrograms, "Python3*");
            Array.Sort(dirs);
            for (int i = dirs.Length - 1; i >= 0; i--)
            {
                string cand = Path.Combine(dirs[i], "python.exe");
                if (File.Exists(cand) && ProbePython(cand)) return cand;
            }
        }
        return null;
    }

    private static bool ProbePython(string exe)
    {
        try
        {
            ProcessStartInfo psi = new ProcessStartInfo
            {
                FileName = exe,
                Arguments = "-c \"import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)\"",
                UseShellExecute = false,
                CreateNoWindow = true
            };
            using (Process p = Process.Start(psi))
            {
                p.WaitForExit(5000);
                return p.HasExited && p.ExitCode == 0;
            }
        }
        catch { return false; }
    }

    internal static int RunInstall(
        string pythonExe,
        string targetDir,
        bool addPath,
        bool assocKid,
        bool shortcuts,
        bool vscode,
        bool regUninstall,
        Action<string> onLog,
        Action<int> onProgress
    )
    {
        onProgress(10);
        onLog("Preparing destination folder: " + targetDir);
        Directory.CreateDirectory(targetDir);

        string tempZip = Path.Combine(Path.GetTempPath(), "kiddo_wiz_" + Guid.NewGuid().ToString("N") + ".zip");
        try
        {
            onProgress(25);
            onLog("Extracting KIDDO Language, Compiler, Bytecode VM & Studio IDE...");
            using (Stream res = Assembly.GetExecutingAssembly().GetManifestResourceStream("kiddo_bundle.zip"))
            {
                using (FileStream fs = File.Create(tempZip))
                {
                    res.CopyTo(fs);
                }
            }

            using (ZipArchive archive = ZipFile.OpenRead(tempZip))
            {
                int total = Math.Max(1, archive.Entries.Count);
                int idx = 0;
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    idx++;
                    string fullDest = Path.GetFullPath(Path.Combine(targetDir, entry.FullName));
                    if (!fullDest.StartsWith(Path.GetFullPath(targetDir), StringComparison.OrdinalIgnoreCase))
                        continue;
                    if (string.IsNullOrEmpty(entry.Name))
                    {
                        Directory.CreateDirectory(fullDest);
                        continue;
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(fullDest));
                    entry.ExtractToFile(fullDest, true);
                    if (idx % 8 == 0)
                        onProgress(25 + (int)(35.0 * idx / total));
                }
            }
        }
        finally
        {
            if (File.Exists(tempZip)) File.Delete(tempZip);
        }

        onProgress(65);
        string setupPy = Path.Combine(targetDir, "_setup_install.py");
        string flags = " --version " + KiddoSetupProgram.VERSION;
        if (addPath) flags += " --add-path";
        if (assocKid) flags += " --assoc-kid";
        if (shortcuts) flags += " --shortcuts";
        if (vscode) flags += " --vscode";
        if (regUninstall) flags += " --register-uninstall";

        ProcessStartInfo psi = new ProcessStartInfo
        {
            FileName = pythonExe,
            Arguments = "\"" + setupPy + "\"" + flags,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            WorkingDirectory = targetDir
        };

        using (Process proc = Process.Start(psi))
        {
            string line;
            int prog = 68;
            while ((line = proc.StandardOutput.ReadLine()) != null)
            {
                onLog(line);
                prog = Math.Min(96, prog + 6);
                onProgress(prog);
            }
            string errTxt = proc.StandardError.ReadToEnd();
            if (!string.IsNullOrWhiteSpace(errTxt)) onLog(errTxt.Trim());
            proc.WaitForExit();
            onProgress(100);
            return proc.ExitCode;
        }
    }
}

internal sealed class ModernCheckRow : Control
{
    public bool Checked { get; set; }
    private bool _hover;

    public ModernCheckRow(string text, bool isChecked, Point loc, int width)
    {
        Text = text;
        Checked = isChecked;
        Location = loc;
        Size = new Size(width, 28);
        Cursor = Cursors.Hand;
        DoubleBuffered = true;
        Font = new Font("Segoe UI", 9.5f);
        ForeColor = Color.FromArgb(204, 204, 204);
        BackColor = Color.FromArgb(31, 31, 31);
    }

    protected override void OnMouseEnter(EventArgs e) { _hover = true; Invalidate(); base.OnMouseEnter(e); }
    protected override void OnMouseLeave(EventArgs e) { _hover = false; Invalidate(); base.OnMouseLeave(e); }
    protected override void OnClick(EventArgs e) { Checked = !Checked; Invalidate(); base.OnClick(e); }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;

        Rectangle box = new Rectangle(2, 5, 17, 17);
        using (GraphicsPath gp = RoundedRect(box, 4))
        {
            if (Checked)
            {
                using (SolidBrush br = new SolidBrush(Color.FromArgb(124, 58, 237))) g.FillPath(br, gp);
                using (Pen p = new Pen(Color.White, 1.8f))
                {
                    p.StartCap = LineCap.Round; p.EndCap = LineCap.Round; p.LineJoin = LineJoin.Round;
                    g.DrawLines(p, new[] { new PointF(5.5f, 13.5f), new PointF(9.0f, 17.0f), new PointF(15.0f, 9.5f) });
                }
            }
            else
            {
                using (SolidBrush br = new SolidBrush(Color.FromArgb(38, 38, 38))) g.FillPath(br, gp);
                using (Pen p = new Pen(_hover ? Color.FromArgb(124, 58, 237) : Color.FromArgb(72, 72, 72), 1.2f)) g.DrawPath(p, gp);
            }
        }

        Color fg = _hover ? Color.White : ForeColor;
        TextRenderer.DrawText(g, Text, Font, new Rectangle(28, 3, Width - 30, 22), fg,
            TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
    }

    internal static GraphicsPath RoundedRect(Rectangle r, int radius)
    {
        int d = radius * 2;
        GraphicsPath gp = new GraphicsPath();
        gp.AddArc(r.X, r.Y, d, d, 180, 90);
        gp.AddArc(r.Right - d, r.Y, d, d, 270, 90);
        gp.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
        gp.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        gp.CloseFigure();
        return gp;
    }
}

internal sealed class ModernProgressBar : Control
{
    private int _value;
    public int Value
    {
        get { return _value; }
        set { _value = Math.Max(0, Math.Min(100, value)); Invalidate(); }
    }

    public ModernProgressBar(Point loc, Size size)
    {
        Location = loc;
        Size = size;
        DoubleBuffered = true;
        BackColor = Color.FromArgb(31, 31, 31);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        Rectangle track = new Rectangle(0, 0, Width - 1, Height - 1);
        using (GraphicsPath gp = ModernCheckRow.RoundedRect(track, Height / 2))
        using (SolidBrush bg = new SolidBrush(Color.FromArgb(46, 46, 46)))
            g.FillPath(bg, gp);

        if (_value > 0)
        {
            int w = Math.Max(Height, (int)((Width - 1) * (_value / 100.0)));
            Rectangle fill = new Rectangle(0, 0, w, Height - 1);
            using (GraphicsPath gp = ModernCheckRow.RoundedRect(fill, Height / 2))
            using (SolidBrush br = new SolidBrush(Color.FromArgb(124, 58, 237)))
                g.FillPath(br, gp);
        }
    }
}

internal sealed class SetupWizardForm : Form
{
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    private static readonly Color BgSidebar = Color.FromArgb(24, 24, 24);
    private static readonly Color BgCanvas = Color.FromArgb(31, 31, 31);
    private static readonly Color BgSurface = Color.FromArgb(37, 37, 38);
    private static readonly Color BorderLine = Color.FromArgb(46, 46, 46);
    private static readonly Color AccentPurple = Color.FromArgb(124, 58, 237);
    private static readonly Color AccentHover = Color.FromArgb(139, 92, 246);
    private static readonly Color FgTitle = Color.FromArgb(243, 243, 243);
    private static readonly Color FgBody = Color.FromArgb(204, 204, 204);
    private static readonly Color FgMuted = Color.FromArgb(133, 133, 133);

    private int _step = 0;
    private Image _logoImg;

    private readonly Panel _sidebar;
    private readonly Panel _contentHost;
    private readonly Panel _pageWelcome;
    private readonly Panel _pageOptions;
    private readonly Panel _pageProgress;
    private readonly Panel _pageFinish;

    private TextBox _dirBox;
    private ModernCheckRow _chkPath;
    private ModernCheckRow _chkAssoc;
    private ModernCheckRow _chkShortcuts;
    private ModernCheckRow _chkVSCode;

    private ModernProgressBar _progressBar;
    private TextBox _logBox;
    private Label _progressTitle;

    private ModernCheckRow _chkLaunchIDE;
    private ModernCheckRow _chkOpenExamples;

    private readonly Button _btnBack;
    private readonly Button _btnNext;
    private readonly Button _btnCancel;

    private string _installedDir = "";

    internal SetupWizardForm()
    {
        Text = "KIDDO Setup";
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(700, 460);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = BgCanvas;
        ForeColor = FgTitle;
        Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
        DoubleBuffered = true;

        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        LoadEmbeddedLogo();

        // Left Stepper Sidebar (VS Code Dark Modern #181818)
        _sidebar = new Panel { Dock = DockStyle.Left, Width = 196, BackColor = BgSidebar };
        _sidebar.Paint += PaintSidebar;

        // Bottom Action Footer (spans full width below sidebar & content, right-anchored buttons!)
        Panel footer = new Panel { Dock = DockStyle.Bottom, Height = 58, BackColor = BgSidebar, Padding = new Padding(20, 13, 20, 13) };
        footer.Paint += (s, e) =>
        {
            using (Pen p = new Pen(BorderLine)) e.Graphics.DrawLine(p, 0, 0, footer.Width, 0);
        };

        _btnNext = MakeButton("Next", true, Point.Empty);
        _btnBack = MakeButton("Back", false, Point.Empty);
        _btnCancel = MakeButton("Cancel", false, Point.Empty);

        _btnCancel.Click += (s, e) => Close();
        _btnBack.Click += (s, e) => ShowStep(_step - 1);
        _btnNext.Click += OnNextClicked;

        FlowLayoutPanel btnFlow = new FlowLayoutPanel
        {
            Dock = DockStyle.Right,
            FlowDirection = FlowDirection.RightToLeft,
            WrapContents = false,
            AutoSize = true,
            BackColor = BgSidebar
        };
        _btnNext.Margin = new Padding(8, 0, 0, 0);
        _btnBack.Margin = new Padding(8, 0, 0, 0);
        _btnCancel.Margin = new Padding(0);
        btnFlow.Controls.AddRange(new Control[] { _btnNext, _btnBack, _btnCancel });
        footer.Controls.Add(btnFlow);

        _contentHost = new Panel { Dock = DockStyle.Fill, BackColor = BgCanvas, Padding = new Padding(32, 28, 32, 18) };

        _pageWelcome = BuildWelcomePage();
        _pageOptions = BuildOptionsPage();
        _pageProgress = BuildProgressPage();
        _pageFinish = BuildFinishPage();

        _contentHost.Controls.AddRange(new Control[] { _pageWelcome, _pageOptions, _pageProgress, _pageFinish });
        // WinForms Dock order: Fill first, then Left, then Bottom so Footer spans full 700px bottom!
        Controls.Add(_contentHost);
        Controls.Add(_sidebar);
        Controls.Add(footer);

        ShowStep(0);
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        try
        {
            int dark = 1;
            DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int));
        }
        catch { }
    }

    private void PaintSidebar(object sender, PaintEventArgs e)
    {
        Graphics g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.ClearTypeGridFit;

        using (Pen p = new Pen(BorderLine)) g.DrawLine(p, _sidebar.Width - 1, 0, _sidebar.Width - 1, _sidebar.Height);

        if (_logoImg != null)
            g.DrawImage(_logoImg, new Rectangle(24, 28, 38, 38));

        TextRenderer.DrawText(g, "KIDDO", new Font("Segoe UI Semibold", 13f, FontStyle.Bold),
            new Point(72, 26), FgTitle);
        TextRenderer.DrawText(g, "v" + KiddoSetupProgram.VERSION, new Font("Segoe UI", 8.5f),
            new Point(73, 49), FgMuted);

        string[] steps = { "Welcome", "Options", "Installing", "Complete" };
        int y = 108;
        for (int i = 0; i < steps.Length; i++)
        {
            bool active = (i == _step);
            bool done = (i < _step);
            if (active)
            {
                using (SolidBrush br = new SolidBrush(Color.FromArgb(36, 36, 40)))
                    g.FillRectangle(br, 12, y - 5, _sidebar.Width - 25, 30);
                using (SolidBrush bar = new SolidBrush(AccentPurple))
                    g.FillRectangle(bar, 12, y - 5, 3, 30);
            }

            Color dotCol = active ? AccentPurple : (done ? Color.FromArgb(115, 201, 145) : Color.FromArgb(72, 72, 72));
            using (SolidBrush db = new SolidBrush(dotCol))
                g.FillEllipse(db, 26, y + 5, 8, 8);

            Color txtCol = active ? FgTitle : (done ? FgBody : FgMuted);
            TextRenderer.DrawText(g, steps[i], new Font("Segoe UI", 9.5f, active ? FontStyle.Bold : FontStyle.Regular),
                new Point(44, y), txtCol);
            y += 38;
        }
    }

    private void LoadEmbeddedLogo()
    {
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("logo.png"))
            {
                if (s != null) _logoImg = Image.FromStream(s);
            }
        }
        catch { }
    }

    private Button MakeButton(string text, bool primary, Point loc)
    {
        Button b = new Button
        {
            Text = text,
            Location = loc,
            Size = new Size(92, 31),
            FlatStyle = FlatStyle.Flat,
            BackColor = primary ? AccentPurple : BgSurface,
            ForeColor = FgTitle,
            Font = new Font("Segoe UI Semibold", 9.5f),
            Cursor = Cursors.Hand,
            UseVisualStyleBackColor = false
        };
        b.FlatAppearance.BorderSize = primary ? 0 : 1;
        b.FlatAppearance.BorderColor = BorderLine;
        b.FlatAppearance.MouseOverBackColor = primary ? AccentHover : Color.FromArgb(52, 52, 56);
        b.EnabledChanged += (s, e) =>
        {
            if (b.Enabled)
            {
                b.BackColor = primary ? AccentPurple : BgSurface;
                b.ForeColor = FgTitle;
            }
            else
            {
                b.BackColor = Color.FromArgb(30, 30, 30);
                b.ForeColor = Color.FromArgb(88, 88, 88);
            }
        };
        return b;
    }

    private Panel BuildWelcomePage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgCanvas };
        Label title = new Label
        {
            Text = "Install KIDDO",
            Font = new Font("Segoe UI Semibold", 17f, FontStyle.Bold),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(0, 0)
        };
        Label sub = new Label
        {
            Text = "Read it like English. Run anything for real.",
            Font = new Font("Segoe UI", 10f),
            ForeColor = FgMuted,
            AutoSize = true,
            Location = new Point(2, 36)
        };
        Label desc = new Label
        {
            Text = "Setup will install the KIDDO language compiler, bytecode VM,\n"
                 + "Kiddo Studio IDE, and Visual Studio Code extension.",
            Font = new Font("Segoe UI", 9.5f),
            ForeColor = FgBody,
            AutoSize = true,
            Location = new Point(2, 78)
        };

        Panel card = new Panel
        {
            Location = new Point(2, 146),
            Size = new Size(436, 108),
            Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right,
            BackColor = BgSidebar
        };
        card.Paint += (s, e) =>
        {
            using (Pen pen = new Pen(BorderLine)) e.Graphics.DrawRectangle(pen, 0, 0, card.Width - 1, card.Height - 1);
        };
        Label info = new Label
        {
            Text = "CLI Commands     kiddo, kid\n"
                 + "Desktop IDE      KiddoStudio.exe\n"
                 + "License          MIT Open Source",
            Font = new Font("Consolas", 9.5f),
            ForeColor = FgBody,
            AutoSize = true,
            Location = new Point(18, 20)
        };
        card.Controls.Add(info);

        p.Controls.AddRange(new Control[] { title, sub, desc, card });
        return p;
    }

    private Panel BuildOptionsPage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgCanvas };
        Label title = new Label
        {
            Text = "Location & Options",
            Font = new Font("Segoe UI Semibold", 15f, FontStyle.Bold),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(0, 0)
        };
        Label lblDir = new Label
        {
            Text = "Install folder",
            Font = new Font("Segoe UI", 9f),
            ForeColor = FgMuted,
            AutoSize = true,
            Location = new Point(2, 42)
        };
        string defaultDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Programs", "Kiddo"
        );
        _dirBox = new TextBox
        {
            Text = defaultDir,
            Location = new Point(2, 64),
            Size = new Size(342, 27),
            Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right,
            BackColor = BgSidebar,
            ForeColor = FgTitle,
            BorderStyle = BorderStyle.FixedSingle,
            Font = new Font("Consolas", 9.5f)
        };
        Button btnBrowse = MakeButton("Browse...", false, new Point(352, 62));
        btnBrowse.Size = new Size(86, 27);
        btnBrowse.Anchor = AnchorStyles.Top | AnchorStyles.Right;
        btnBrowse.Click += (s, e) =>
        {
            using (FolderBrowserDialog fbd = new FolderBrowserDialog { SelectedPath = _dirBox.Text })
            {
                if (fbd.ShowDialog(this) == DialogResult.OK) _dirBox.Text = fbd.SelectedPath;
            }
        };

        _chkPath = new ModernCheckRow("Add 'kiddo' and 'kid' to Windows PATH", true, new Point(2, 118), 410);
        _chkAssoc = new ModernCheckRow("Associate .kid files with KIDDO Studio", true, new Point(2, 152), 410);
        _chkShortcuts = new ModernCheckRow("Create Desktop and Start Menu shortcuts", true, new Point(2, 186), 410);
        _chkVSCode = new ModernCheckRow("Install VS Code extension (ItzAjx.kiddo-lang)", true, new Point(2, 220), 410);

        p.Controls.AddRange(new Control[] { title, lblDir, _dirBox, btnBrowse, _chkPath, _chkAssoc, _chkShortcuts, _chkVSCode });
        return p;
    }

    private Panel BuildProgressPage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgCanvas };
        _progressTitle = new Label
        {
            Text = "Installing KIDDO...",
            Font = new Font("Segoe UI Semibold", 15f, FontStyle.Bold),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(0, 0)
        };
        _progressBar = new ModernProgressBar(new Point(2, 46), new Size(436, 8));
        _progressBar.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
        _logBox = new TextBox
        {
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Vertical,
            BackColor = BgSidebar,
            ForeColor = FgMuted,
            BorderStyle = BorderStyle.FixedSingle,
            Font = new Font("Consolas", 8.5f),
            Location = new Point(2, 72),
            Size = new Size(436, 224),
            Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right
        };
        p.Controls.AddRange(new Control[] { _progressTitle, _progressBar, _logBox });
        return p;
    }

    private Panel BuildFinishPage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgCanvas };
        Label title = new Label
        {
            Text = "KIDDO is installed",
            Font = new Font("Segoe UI Semibold", 17f, FontStyle.Bold),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(0, 0)
        };
        Label sub = new Label
        {
            Text = "Run 'kiddo myfile.kid' or 'kid studio' from any terminal.",
            Font = new Font("Segoe UI", 9.5f),
            ForeColor = FgMuted,
            AutoSize = true,
            Location = new Point(2, 38)
        };
        _chkLaunchIDE = new ModernCheckRow("Launch KIDDO Studio", true, new Point(2, 92), 400);
        _chkOpenExamples = new ModernCheckRow("Open Examples folder", false, new Point(2, 128), 400);

        p.Controls.AddRange(new Control[] { title, sub, _chkLaunchIDE, _chkOpenExamples });
        return p;
    }

    private void ShowStep(int step)
    {
        _step = step;
        _pageWelcome.Visible = (step == 0);
        _pageOptions.Visible = (step == 1);
        _pageProgress.Visible = (step == 2);
        _pageFinish.Visible = (step == 3);
        _sidebar.Invalidate();

        if (step == 0)
        {
            _btnBack.Enabled = false;
            _btnNext.Text = "Next";
            _btnNext.Enabled = true;
        }
        else if (step == 1)
        {
            _btnBack.Enabled = true;
            _btnNext.Text = "Install";
            _btnNext.Enabled = true;
        }
        else if (step == 2)
        {
            _btnBack.Enabled = false;
            _btnNext.Enabled = false;
            _btnCancel.Enabled = false;
            BeginInstallAsync();
        }
        else if (step == 3)
        {
            _btnBack.Visible = false;
            _btnCancel.Visible = false;
            _btnNext.Text = "Finish";
            _btnNext.Enabled = true;
        }
    }

    private void OnNextClicked(object sender, EventArgs e)
    {
        if (_step == 0) ShowStep(1);
        else if (_step == 1) ShowStep(2);
        else if (_step == 3)
        {
            try
            {
                if (_chkLaunchIDE.Checked)
                {
                    string studioExe = Path.Combine(_installedDir, "bin", "KiddoStudio.exe");
                    if (File.Exists(studioExe)) Process.Start(studioExe);
                }
                if (_chkOpenExamples.Checked)
                {
                    string exDir = Path.Combine(_installedDir, "examples");
                    if (Directory.Exists(exDir)) Process.Start("explorer.exe", exDir);
                }
            }
            catch { }
            Close();
        }
    }

    private void AppendLog(string msg)
    {
        if (InvokeRequired) { BeginInvoke(new Action<string>(AppendLog), msg); return; }
        _logBox.AppendText(msg + Environment.NewLine);
    }

    private void UpdateProgress(int val)
    {
        if (InvokeRequired) { BeginInvoke(new Action<int>(UpdateProgress), val); return; }
        _progressBar.Value = Math.Max(0, Math.Min(100, val));
    }

    private void BeginInstallAsync()
    {
        string destDir = _dirBox.Text.Trim();
        _installedDir = destDir;
        bool addPath = _chkPath.Checked;
        bool assocKid = _chkAssoc.Checked;
        bool shortcuts = _chkShortcuts.Checked;
        bool vscode = _chkVSCode.Checked;

        Thread worker = new Thread(() =>
        {
            string py = InstallerEngine.FindOrExtractPythonExe(destDir, AppendLog);
            if (py == null)
            {
                DialogResult dr = DialogResult.No;
                Invoke(new Action(() =>
                {
                    dr = MessageBox.Show(
                        this,
                        "KIDDO requires Python 3.10+ runtime on Windows.\n\nWould you like the Setup Wizard to install Python 3.11 automatically via Windows Winget now?",
                        "Install Python Runtime?",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Question
                    );
                }));

                if (dr == DialogResult.Yes)
                {
                    AppendLog("Installing Python 3.11 via Windows Winget (please wait)...");
                    try
                    {
                        ProcessStartInfo wpsi = new ProcessStartInfo
                        {
                            FileName = "winget",
                            Arguments = "install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements",
                            UseShellExecute = false,
                            CreateNoWindow = false
                        };
                        using (Process wp = Process.Start(wpsi)) { wp.WaitForExit(); }
                    }
                    catch { }
                    py = InstallerEngine.FindPythonExe();
                }

                if (py == null)
                {
                    Invoke(new Action(() =>
                    {
                        MessageBox.Show(
                            this,
                            "Please install Python 3.11+ from https://www.python.org/downloads/ (check 'Add python.exe to PATH'), then re-run KIDDO Setup.",
                            "Python Required",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Warning
                        );
                        Process.Start("https://www.python.org/downloads/");
                        Close();
                    }));
                    return;
                }
            }

            AppendLog("Found Python runtime: " + py);
            int code = InstallerEngine.RunInstall(
                py,
                destDir,
                addPath,
                assocKid,
                shortcuts,
                vscode,
                regUninstall: true,
                onLog: AppendLog,
                onProgress: UpdateProgress
            );

            Invoke(new Action(() =>
            {
                if (code == 0)
                {
                    ShowStep(3);
                }
                else
                {
                    _progressTitle.Text = "Installation encountered an error.";
                    _btnCancel.Enabled = true;
                    _btnCancel.Text = "Close";
                }
            }));
        });
        worker.IsBackground = true;
        worker.Start();
    }
}
'''


def build_friend_installer() -> dict[str, Path]:
    repo_root = Path(__file__).resolve().parent.parent
    from scripts.build_vsix import build_vsix
    from scripts.generate_icons import generate_all_icons

    icons = generate_all_icons()
    vsix_path = build_vsix()

    releases_dir = repo_root / "dist" / "releases"
    releases_dir.mkdir(parents=True, exist_ok=True)

    portable_zip = releases_dir / f"KIDDO-Portable-v{__version__}.zip"
    setup_exe = releases_dir / f"KIDDO-Setup-v{__version__}.exe"

    # 1. Create portable bundle `.zip`
    with zipfile.ZipFile(portable_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(repo_root / "kiddo.py", arcname="kiddo.py")
        zf.write(repo_root / "kiddo.bat", arcname="kiddo.bat")
        zf.write(repo_root / "SPEC.md", arcname="SPEC.md")
        zf.write(icons["ico"], arcname="assets/kiddo.ico")
        zf.write(icons["png"], arcname="assets/kiddo.png")
        zf.write(icons["svg"], arcname="assets/kiddo.svg")
        zf.write(vsix_path, arcname=f"vsix/{vsix_path.name}")
        zf.writestr("_setup_install.py", POST_INSTALL_PY)

        for folder_name in ("kiddo", "examples"):
            src_folder = repo_root / folder_name
            for fpath in sorted(src_folder.rglob("*")):
                if fpath.is_file() and "__pycache__" not in fpath.parts:
                    rel = fpath.relative_to(repo_root).as_posix()
                    zf.write(fpath, arcname=rel)

    # 2. Compile Graphical Windows Setup Wizard `KIDDO-Setup-v<version>.exe`
    if os.name == "nt":
        from kiddo.compiler.packager import get_or_build_windows_embed_runtime

        csc = shutil.which("csc") or r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
        cs_code = WIZARD_EXE_CS.replace("__VERSION__", __version__)
        rt_info = get_or_build_windows_embed_runtime(include_gui=True)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            cs_file = t / "SetupWizard.cs"
            res_zip = t / "kiddo_bundle.zip"
            res_logo = t / "logo.png"

            cs_file.write_text(cs_code, encoding="utf-8")
            shutil.copy2(portable_zip, res_zip)
            shutil.copy2(icons["png"], res_logo)

            extra_resources = []
            if rt_info is not None:
                res_rt = t / "runtime.zip"
                shutil.copy2(rt_info[0], res_rt)
                extra_resources.append(f"/resource:{res_rt},runtime.zip")

            cmd = [
                str(csc),
                "/nologo",
                "/optimize+",
                "/target:winexe",
                "/r:System.Windows.Forms.dll",
                "/r:System.Drawing.dll",
                "/r:System.IO.Compression.dll",
                "/r:System.IO.Compression.FileSystem.dll",
                f"/win32icon:{icons['ico']}",
                f"/out:{setup_exe}",
                f"/resource:{res_zip},kiddo_bundle.zip",
                f"/resource:{res_logo},logo.png",
                *extra_resources,
                str(cs_file),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not setup_exe.exists():
                raise RuntimeError(f"Failed compiling KIDDO Setup Wizard .exe:\n{res.stdout}\n{res.stderr}")

        # Clean up legacy console-only installer name if present
        old_cli_inst = releases_dir / f"KIDDO-Installer-v{__version__}.exe"
        if old_cli_inst.exists():
            old_cli_inst.unlink()

    # 3. Write `version.json` release manifest for `kiddo upgrade`
    manifest = {
        "version": __version__,
        "installer_exe": setup_exe.name,
        "portable_zip": portable_zip.name,
        "vsix": vsix_path.name,
    }
    (releases_dir / "version.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"Built Graphical Setup Wizard : {setup_exe}")
    print(f"Built Portable Archive       : {portable_zip}")
    return {"exe": setup_exe, "zip": portable_zip, "manifest": releases_dir / "version.json"}


if __name__ == "__main__":
    build_friend_installer()
