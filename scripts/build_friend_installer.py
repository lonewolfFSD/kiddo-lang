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

    [STAThread]
    private static int Main(string[] args)
    {
        // Headless --silent mode for automated testing & `kiddo upgrade`
        if (Array.IndexOf(args, "--silent") >= 0)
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
            string py = InstallerEngine.FindPythonExe();
            if (py == null) { Console.Error.WriteLine("Python 3.10+ required."); return 1; }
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

        try { SetProcessDPIAware(); } catch { }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupWizardForm());
        return 0;
    }
}

internal static class InstallerEngine
{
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

internal sealed class SetupWizardForm : Form
{
    private static readonly Color BgDark = Color.FromArgb(20, 20, 31);
    private static readonly Color BgCard = Color.FromArgb(30, 31, 46);
    private static readonly Color BgInput = Color.FromArgb(38, 40, 58);
    private static readonly Color AccentPurple = Color.FromArgb(124, 58, 237);
    private static readonly Color AccentHover = Color.FromArgb(139, 92, 246);
    private static readonly Color FgTitle = Color.FromArgb(242, 244, 255);
    private static readonly Color FgBody = Color.FromArgb(182, 188, 214);
    private static readonly Color FgMuted = Color.FromArgb(118, 124, 156);

    private int _step = 0;
    private Image _logoImg;

    private readonly Panel _contentHost;
    private readonly Panel _pageWelcome;
    private readonly Panel _pageOptions;
    private readonly Panel _pageProgress;
    private readonly Panel _pageFinish;

    private TextBox _dirBox;
    private CheckBox _chkPath;
    private CheckBox _chkAssoc;
    private CheckBox _chkShortcuts;
    private CheckBox _chkVSCode;

    private ProgressBar _progressBar;
    private TextBox _logBox;
    private Label _progressTitle;

    private CheckBox _chkLaunchIDE;
    private CheckBox _chkOpenExamples;

    private readonly Button _btnBack;
    private readonly Button _btnNext;
    private readonly Button _btnCancel;

    private string _installedDir = "";

    internal SetupWizardForm()
    {
        Text = "KIDDO v" + KiddoSetupProgram.VERSION + " Setup";
        ClientSize = new Size(660, 460);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = BgDark;
        ForeColor = FgTitle;
        Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);

        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        LoadEmbeddedLogo();

        // Top Brand Header
        Panel header = new Panel { Dock = DockStyle.Top, Height = 76, BackColor = Color.FromArgb(16, 16, 25) };
        PictureBox pic = new PictureBox
        {
            Image = _logoImg,
            SizeMode = PictureBoxSizeMode.Zoom,
            Location = new Point(24, 14),
            Size = new Size(48, 48),
            BackColor = Color.Transparent
        };
        Label hTitle = new Label
        {
            Text = "KIDDO Programming Language",
            Font = new Font("Segoe UI Semibold", 14f, FontStyle.Bold),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(84, 14)
        };
        Label hSub = new Label
        {
            Text = "Language Engine  •  Bytecode Compiler  •  KIDDO Studio IDE  •  VS Code Support",
            Font = new Font("Segoe UI", 9f),
            ForeColor = FgMuted,
            AutoSize = true,
            Location = new Point(86, 43)
        };
        header.Controls.AddRange(new Control[] { pic, hTitle, hSub });

        // Bottom Navigation Bar
        Panel footer = new Panel { Dock = DockStyle.Bottom, Height = 58, BackColor = Color.FromArgb(16, 16, 25) };
        _btnCancel = MakeButton("Cancel", false, new Point(342, 13));
        _btnBack = MakeButton("< Back", false, new Point(444, 13));
        _btnNext = MakeButton("Next >", true, new Point(546, 13));

        _btnCancel.Click += (s, e) => Close();
        _btnBack.Click += (s, e) => ShowStep(_step - 1);
        _btnNext.Click += OnNextClicked;
        footer.Controls.AddRange(new Control[] { _btnCancel, _btnBack, _btnNext });

        _contentHost = new Panel { Dock = DockStyle.Fill, BackColor = BgDark, Padding = new Padding(26, 20, 26, 16) };

        _pageWelcome = BuildWelcomePage();
        _pageOptions = BuildOptionsPage();
        _pageProgress = BuildProgressPage();
        _pageFinish = BuildFinishPage();

        _contentHost.Controls.AddRange(new Control[] { _pageWelcome, _pageOptions, _pageProgress, _pageFinish });
        Controls.Add(_contentHost);
        Controls.Add(footer);
        Controls.Add(header);

        ShowStep(0);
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
            Size = new Size(92, 32),
            FlatStyle = FlatStyle.Flat,
            BackColor = primary ? AccentPurple : BgCard,
            ForeColor = FgTitle,
            Font = new Font("Segoe UI Semibold", 9.5f),
            Cursor = Cursors.Hand
        };
        b.FlatAppearance.BorderSize = primary ? 0 : 1;
        b.FlatAppearance.BorderColor = Color.FromArgb(52, 55, 80);
        b.FlatAppearance.MouseOverBackColor = primary ? AccentHover : Color.FromArgb(44, 46, 68);
        return b;
    }

    private Panel BuildWelcomePage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgDark };
        PictureBox hero = new PictureBox
        {
            Image = _logoImg,
            SizeMode = PictureBoxSizeMode.Zoom,
            Location = new Point(16, 26),
            Size = new Size(124, 124)
        };
        Label title = new Label
        {
            Text = "Welcome to KIDDO v" + KiddoSetupProgram.VERSION + " Setup",
            Font = new Font("Segoe UI Semibold", 16f, FontStyle.Bold),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(166, 18)
        };
        Label desc = new Label
        {
            Text = "Read it like English. Run anything for real.\n\n"
                 + "This wizard will set up everything you need to write, debug,\n"
                 + "compile, and ship KIDDO (.kid) programs on Windows:\n\n"
                 + "  ✓  Global 'kiddo' Compiler, Optimizer & Bytecode VM\n"
                 + "  ✓  KIDDO Studio — Standalone Dark Modern Desktop IDE\n"
                 + "  ✓  VS Code Extension (.kid purple 'K' icons & Run button)\n"
                 + "  ✓  Official Packages & Interactive Step Debugger",
            Font = new Font("Segoe UI", 10f),
            ForeColor = FgBody,
            AutoSize = true,
            Location = new Point(168, 58)
        };
        p.Controls.AddRange(new Control[] { hero, title, desc });
        return p;
    }

    private Panel BuildOptionsPage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgDark };
        Label lblDir = new Label
        {
            Text = "Destination Folder:",
            Font = new Font("Segoe UI Semibold", 10f),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(4, 6)
        };
        string defaultDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Programs", "Kiddo"
        );
        _dirBox = new TextBox
        {
            Text = defaultDir,
            Location = new Point(6, 32),
            Size = new Size(492, 27),
            BackColor = BgInput,
            ForeColor = FgTitle,
            BorderStyle = BorderStyle.FixedSingle,
            Font = new Font("Consolas", 10f)
        };
        Button btnBrowse = MakeButton("Browse...", false, new Point(508, 29));
        btnBrowse.Size = new Size(90, 29);
        btnBrowse.Click += (s, e) =>
        {
            using (FolderBrowserDialog fbd = new FolderBrowserDialog { SelectedPath = _dirBox.Text })
            {
                if (fbd.ShowDialog(this) == DialogResult.OK) _dirBox.Text = fbd.SelectedPath;
            }
        };

        Label lblOpts = new Label
        {
            Text = "Setup Options:",
            Font = new Font("Segoe UI Semibold", 10f),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(4, 78)
        };

        _chkPath = MakeCheck("Add 'kiddo' Compiler & CLI to Windows PATH (recommended)", new Point(10, 108), true);
        _chkAssoc = MakeCheck("Associate '.kid' files with the KIDDO Purple 'K' icon in File Explorer", new Point(10, 142), true);
        _chkShortcuts = MakeCheck("Create Desktop & Start Menu shortcuts for KIDDO Studio IDE", new Point(10, 176), true);
        _chkVSCode = MakeCheck("Install KIDDO Language Support (.kid) into Visual Studio Code", new Point(10, 210), true);

        p.Controls.AddRange(new Control[] { lblDir, _dirBox, btnBrowse, lblOpts, _chkPath, _chkAssoc, _chkShortcuts, _chkVSCode });
        return p;
    }

    private CheckBox MakeCheck(string text, Point loc, bool isChecked)
    {
        return new CheckBox
        {
            Text = "  " + text,
            Checked = isChecked,
            AutoSize = true,
            Location = loc,
            ForeColor = FgBody,
            Font = new Font("Segoe UI", 10f)
        };
    }

    private Panel BuildProgressPage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgDark };
        _progressTitle = new Label
        {
            Text = "Installing KIDDO...",
            Font = new Font("Segoe UI Semibold", 11.5f),
            ForeColor = FgTitle,
            AutoSize = true,
            Location = new Point(4, 6)
        };
        _progressBar = new ProgressBar
        {
            Location = new Point(6, 38),
            Size = new Size(594, 22),
            Minimum = 0,
            Maximum = 100,
            Value = 0
        };
        _logBox = new TextBox
        {
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Vertical,
            BackColor = Color.FromArgb(16, 16, 25),
            ForeColor = FgBody,
            BorderStyle = BorderStyle.FixedSingle,
            Font = new Font("Consolas", 9f),
            Location = new Point(6, 72),
            Size = new Size(594, 206)
        };
        p.Controls.AddRange(new Control[] { _progressTitle, _progressBar, _logBox });
        return p;
    }

    private Panel BuildFinishPage()
    {
        Panel p = new Panel { Dock = DockStyle.Fill, BackColor = BgDark };
        PictureBox hero = new PictureBox
        {
            Image = _logoImg,
            SizeMode = PictureBoxSizeMode.Zoom,
            Location = new Point(16, 26),
            Size = new Size(116, 116)
        };
        Label title = new Label
        {
            Text = "KIDDO is Ready to Go!",
            Font = new Font("Segoe UI Semibold", 16f, FontStyle.Bold),
            ForeColor = Color.FromArgb(158, 206, 106),
            AutoSize = true,
            Location = new Point(160, 20)
        };
        Label sub = new Label
        {
            Text = "KIDDO Language, Bytecode Compiler, KIDDO Studio IDE,\n"
                 + "and VS Code integration have been installed on your PC.\n\n"
                 + "In any terminal, run:   kiddo myfile.kid   or   kiddo ide",
            Font = new Font("Segoe UI", 10f),
            ForeColor = FgBody,
            AutoSize = true,
            Location = new Point(162, 60)
        };
        _chkLaunchIDE = MakeCheck("Launch KIDDO Studio IDE now", new Point(164, 158), true);
        _chkOpenExamples = MakeCheck("Open KIDDO Examples folder", new Point(164, 192), false);

        p.Controls.AddRange(new Control[] { hero, title, sub, _chkLaunchIDE, _chkOpenExamples });
        return p;
    }

    private void ShowStep(int step)
    {
        _step = step;
        _pageWelcome.Visible = (step == 0);
        _pageOptions.Visible = (step == 1);
        _pageProgress.Visible = (step == 2);
        _pageFinish.Visible = (step == 3);

        if (step == 0)
        {
            _btnBack.Enabled = false;
            _btnNext.Text = "Next >";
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
            string py = InstallerEngine.FindPythonExe();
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
        csc = shutil.which("csc") or r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
        cs_code = WIZARD_EXE_CS.replace("__VERSION__", __version__)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            cs_file = t / "SetupWizard.cs"
            res_zip = t / "kiddo_bundle.zip"
            res_logo = t / "logo.png"

            cs_file.write_text(cs_code, encoding="utf-8")
            shutil.copy2(portable_zip, res_zip)
            shutil.copy2(icons["png"], res_logo)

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
