# UA FREE Telegram Autopilot 2.4.33 — large Telegram source videos

Includes the 2.4.32 OpenRouter model-access hotfix.

Operator report: 12 regional posts waited for a video since the morning. For larger
files the public page answers "Media is too big" and never serves the video, so
TELEGRAM_VIDEO_PENDING could not resolve: over the stored history one such post was
published and 1005 aged out.

- The collector keeps a reference to the exact source post when its own page confirms
  a video but serves no file. Collecting makes no API calls.
- Before any AI spending the worker reads the file size once through the existing
  Telegram Analytics session. Videos above the 45 MB bot upload bound are rejected at
  once instead of waiting for the age limit.
- At delivery the original file of that exact message is downloaded and uploaded.
  No screenshots, no neighbouring posts, no text-only substitute.
- Read-only access to public channels already configured as sources: no joins, no read
  marks. Channels or messages that forbid saving content are not downloaded. A flood
  limit or a revoked session pauses every request.
- Source videos, Telegram Analytics and its login now share one connection at a time:
  Telegram cancels a session that is used over two parallel connections.
- Without a configured session, or without the cryptg accelerator, behaviour is
  unchanged. cryptg 0.6.1 (CC0) is added to the portable runtime: pure Python
  decryption runs at about 0.5 MB/s and would freeze the application.

Editorial selection, publishing cadence, budgets, channel media policy, OpenRouter and
VPN settings are unchanged. Live download with the operator session is separate evidence.
