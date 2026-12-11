@echo off
setlocal
cd /d "%~dp0\..\.."
set UA_FREE_CODEX_BOOTSTRAP=0
_runtime_console.exe -m telegram_autopilot.media_engine_246 --install
if errorlevel 1 (
  echo MediaEngine installation failed. Existing Data and Tools were not changed.
  pause
  exit /b 1
)
echo MediaEngine ready.
pause
