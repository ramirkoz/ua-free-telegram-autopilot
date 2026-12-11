@echo off
setlocal
cd /d "%~dp0\..\.."
set UA_FREE_CODEX_BOOTSTRAP=0
_runtime_console.exe -m telegram_autopilot.v2.editorial_engine_248 --install-languagetool
if errorlevel 1 (
  echo LanguageTool is not ready. Review the output above.
  pause
  exit /b 1
)
echo LanguageTool checked. The application will start the installed local server when needed.
pause
