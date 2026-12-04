@echo off
setlocal

set "REPO_ROOT=%~dp0"
set "SA3_REPO=%USERPROFILE%\stable-audio-3\optimized\tflite"
set "SA3_PYTHON=%SA3_REPO%\.venv\Scripts\python.exe"

if not exist "%REPO_ROOT%.sa3-ui.env" goto :skipenv
rem Strip CR: FOR /F keeps a trailing CR from CRLF files inside %%B,
rem which breaks the python path. install.ps1 writes LF, but the file
rem may be re-saved as CRLF by hand editing (e.g. Notepad).
rem NOTE: kept out of an IF (...) block on purpose: the ) inside the
rem powershell -Command "..." would otherwise close the block early.
powershell -NoProfile -Command "$p='%REPO_ROOT%.sa3-ui.env'; [IO.File]::WriteAllText($p, ([IO.File]::ReadAllText($p) -replace [char]13,''))" >nul 2>&1
for /f "usebackq tokens=1,* delims==" %%A in ("%REPO_ROOT%.sa3-ui.env") do set "%%A=%%B"
:skipenv

"%SA3_PYTHON%" "%REPO_ROOT%ui\sa3_template_ui.py"
endlocal