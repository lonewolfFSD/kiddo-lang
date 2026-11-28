@echo off
echo ========================================================
echo   Installing KIDDO Compiler, VS Code Extension ^& IDE
echo ========================================================

echo [1/4] Installing global 'kiddo.exe' CLI into Python Scripts...
python "%~dp0scripts\install_cli.py"
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Failed to install global kiddo CLI.
    exit /b 1
)

echo [2/4] Building standalone 'KiddoStudio.exe' Desktop IDE...
python "%~dp0scripts\build_ide_exe.py"

echo [3/4] Packaging VS Code .kid extension (.vsix)...
python "%~dp0scripts\build_vsix.py"

echo [4/4] Installing KIDDO Language Support into VS Code...
call code --install-extension "%~dp0dist\kiddo-lang-1.0.0.vsix" --force

echo.
echo ========================================================
echo   DONE! You can now:
echo   1. Launch KIDDO Studio IDE: 'kiddo ide' or dist\KiddoStudio.exe
echo   2. Run 'kiddo myfile.kid' from ANY terminal folder!
echo   3. Open any '.kid' file in VS Code and click Play!
echo ========================================================
