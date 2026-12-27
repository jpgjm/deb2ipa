@echo off
rem Drag and drop .deb files onto this file to make .ipa files.
rem Double-click (no files) to download the latest stable Kodi and convert it.
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if "%~1"=="" (
  %PY% "%~dp0deb2ipa.py" --latest
) else (
  %PY% "%~dp0deb2ipa.py" %*
)
echo.
pause
