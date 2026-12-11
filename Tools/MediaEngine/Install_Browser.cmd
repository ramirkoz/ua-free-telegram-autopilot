@echo off
setlocal
cd /d "%~dp0\..\.."
set UA_FREE_CODEX_BOOTSTRAP=0
_runtime_console.exe -m telegram_autopilot.browser_media_249 --install
if errorlevel 1 (
  echo BrowserEngine installation failed.
  pause
  exit /b 1
)
echo BrowserEngine ready.
pause
