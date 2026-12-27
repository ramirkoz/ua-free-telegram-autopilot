# UA FREE Telegram Autopilot 2.4.35 — the VPN comes back by itself after a drop

Operator report: after a short internet outage the VPN stayed off, and OpenRouter was not used
for half an hour.

- Cause: the request that found the VPN link dead closed it, and Autopilot did not try the VPN
  again for 90 seconds. In this pause requests went directly to OpenRouter, which refuses direct
  connections from the operator's network with HTTP 403. Autopilot took that refusal for a
  rejected key and stopped OpenRouter for 30 minutes.
- Autopilot now reconnects inside the request that finds the link dead and then sends that
  request. Nothing of it had been sent before, so nothing is paid twice; a request that had
  already been sent is never repeated.
- The pause of 90 seconds remains after a failed attempt to connect. Only while the computer
  itself is offline after a working connection, Autopilot looks again after 15 seconds.
- If the VPN is not back yet, OpenRouter is skipped for the current task only, and the status
  names the VPN instead of a rejected key. A refusal that comes from OpenRouter itself still
  stops it for 30 minutes, as before.

The VPN is still brought up by the first request that needs it, not while Autopilot is idle.
The choice of VPN servers, API key, models, budgets, editorial selection and publishing are
unchanged. The same fix is in Content Tool 2.0.0-rc76.
