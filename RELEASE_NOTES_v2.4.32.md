# UA FREE Telegram Autopilot 2.4.32 — OpenRouter model-access hotfix

Based on the separately qualified 2.4.31 candidate. Real operator report: an
OpenRouter HTTP 502 envelope contained a downstream "Model not allowed" /
"Forbidden" error. 2.4.31 incorrectly elevated the upstream word Forbidden to
provider-wide AUTH_ERROR, interrupting other eligible models.

- Recognize the explicit model denial in the OpenRouter 502 envelope and
  isolate only that model. A generic 5xx stays a model-scoped transport failure;
  embedded words do not grant or deny account access.
- Do not retry an explicitly denied model inside the transport. A subsequent
  eligible, configured route may be tried under the existing limits.
- Genuine provider-level 401/403 and typed authentication errors still fail
  closed. No API keys, VPN, provider configuration, routing allowlists, cost
  budgets, editorial policy, publishing cadence or delivery guarantees change.
- Existing startup freshness and authenticated recovery are retained; no
  runtime Data, journal, queue or delivery ledger edits or replay.

Native Windows QA and operator telemetry are separate evidence.
