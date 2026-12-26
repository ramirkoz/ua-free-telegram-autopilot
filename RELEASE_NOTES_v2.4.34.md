# UA FREE Telegram Autopilot 2.4.34 — Ollama starts without black windows

Operator report: after a restart of the computer about a dozen black windows open and close
within ten seconds.

- Cause: when the local model was needed and Ollama was not running, Autopilot started
  `ollama serve` with the Windows flags CREATE_NO_WINDOW and DETACHED_PROCESS together.
  Windows ignores the first one then and the server gets no console, so every helper that
  Ollama starts to look for a graphics card opened a window of its own.
- Autopilot now starts Ollama's own tray program with `--hide --fast-startup`, the way
  Ollama's command line does, and puts Ollama's folder on PATH, the way its installer does:
  the tray program finds its server only there. Without the tray program, or when it brought
  no answer, Autopilot starts `ollama serve` with one hidden console.
- The separate server also held port 11434. The tray program, which starts with Windows,
  then restarted its own server every second for as long as the computer was on. With one
  owner of the port this no longer happens.
- Ollama gets 30 seconds to answer instead of 15: it answers only after its search for a
  graphics card, and one start on the operator laptop took 15.3 seconds.

If Autopilot starts Ollama before Windows does, the later copy that starts with Windows opens
Ollama's ordinary window once. Ollama then looks for other AI tools with PowerShell, and a black
window may flash. Switching off Ollama under Settings, Apps, Startup prevents both: Autopilot
starts Ollama itself when it needs the local model.

Editorial selection, publishing, budgets, model choice, OpenRouter and VPN settings are unchanged.
