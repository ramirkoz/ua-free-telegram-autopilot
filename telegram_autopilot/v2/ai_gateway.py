from __future__ import annotations

import re
import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

from .. import ai_router as legacy_ai
from ..codex_engine import CodexEngineError, inspect_codex, run_codex
from ..local_ai_runtime import LocalAIRuntimeError, generate_local_text
from ..secrets_store import load_secrets
from .domain import AIModelHealth, BlockedBy, ProviderHealth, ProviderState
from .loghub import event
from .ai_economics_237 import current_ai_article
from .openrouter_catalog import _chat_compatible_id, candidate_model_ids_for_task, recommended_model_ids, model_catalog
from .provider_api import ProviderAPIError, gemini_generate, openai_compatible_chat
from .qa_route_efficiency_238 import conservative_completed_tail, suppress_reasoning_only_route, bounded_local_timeout
from .ai_route_circuit_263 import RouteContractCircuit
from .qa_adjacent_word_239 import repair_adjacent_repeated_word
from .cost_quality_232 import safe_format_candidate, PAID_EDITORIAL_PURPOSES, automatic_model_approved, estimated_request_usd, AUTO_CALL_USD
from .storage import V2Store, now_iso
from .support_routes_2364 import support_slots, reserve_support, validate_support_response


@dataclass(frozen=True, slots=True)
class AIResult:
    text: str
    provider: str
    model: str
    label: str
    attempted: tuple[str, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_openrouter_usd: float = 0.0
    actual_openrouter_usd: float = 0.0


_SELECTOR_CACHE_LOCK_2363 = threading.Lock()

_CONTRACT_FAILURE_MARKERS = (
    "не повернув json", "no json", "invalid json", "порожн", "empty", "reasoning but no final",
    "no final content", "invalid decision", "placeholder", "must be boolean", "invalid event_type",
    "editor_2330_publish_without_source_evidence", "support_2364_", "virality_2369_invalid_hook", "virality_2369_missing_retell_fact",
    "reader_2359_missing_boolean", "reader_2359_missing_reason", "reader_2359_invalid",
    "expecting value", "expecting property name", "unterminated string",
    "brief24_unverified_evidence", "brief24_date", "brief24_signature", "brief24_fact_list", "brief24_field_", "review24_checks", "review24_contradiction", "review24_local_qa_unresolved",
)


def _contract_class_failure(error: object) -> bool:
    """True when the model broke the OUTPUT CONTRACT (not when the text was judged)."""
    text = str(error or "").casefold()
    return any(marker in text for marker in _CONTRACT_FAILURE_MARKERS)


class GatewayExhausted(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        retry_seconds: int = 300,
        provider_outage: bool = True,
        failures: Iterable[str] = (),
        congested: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_seconds = max(30, int(retry_seconds))
        self.provider_outage = bool(provider_outage)
        # Capacity saturation is not an API outage or a content-quality failure.
        self.congested = bool(congested)
        self.failures = tuple(failures)


class ArticleBudgetExhausted(GatewayExhausted):
    def __init__(self):
        super().__init__('ARTICLE_AI_BUDGET_2360: paid editorial budget exhausted', provider_outage=False)


class CandidateRejected(RuntimeError):
    pass


# V2 owns the reviewed production routing list. Provider discovery may be used for
# diagnostics, but a newly exposed remote model never becomes an unattended writer
# until it is explicitly reviewed here.
_OPENROUTER_REFERENCE_PRICING_PER_M: dict[str, tuple[float, float]] = {
    "nvidia/nemotron-3-super-120b-a12b": (0.08, 0.45),
    "nvidia/nemotron-3-ultra-550b-a55b": (0.50, 2.20),
    "openai/gpt-oss-120b": (0.03, 0.17),
    "gemini-3.5-flash": (1.50, 9.00),
}

def _openrouter_reference_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = _OPENROUTER_REFERENCE_PRICING_PER_M.get(str(model or "").strip(), (0.0, 0.0))
    return (max(0,int(input_tokens or 0)) * rates[0] + max(0,int(output_tokens or 0)) * rates[1]) / 1_000_000.0


PRODUCTION_SLOTS: tuple[legacy_ai.Slot, ...] = (
    legacy_ai.Slot(1, "gemini", "gemini-3.5-flash", "Gemini 3.5 Flash / Google", "gemini"),
    legacy_ai.Slot(2, "nvidia", "nvidia/nemotron-3-ultra-550b-a55b", "Nemotron 3 Ultra 550B / NVIDIA"),
    legacy_ai.Slot(3, "groq", "openai/gpt-oss-120b", "GPT-OSS 120B / Groq"),
    legacy_ai.Slot(4, "nvidia", "nvidia/nemotron-3-super-120b-a12b", "Nemotron 3 Super 120B / NVIDIA"),
    legacy_ai.Slot(5, "groq", "qwen/qwen3.8-27b", "Qwen 3.8 27B / Groq"),
    legacy_ai.Slot(6, "cloudflare", "@cf/google/gemma-4-26b-a4b-it", "Gemma 4 26B / Cloudflare"),
    legacy_ai.Slot(7, "cloudflare", "@cf/zai-org/glm-4.7-flash", "GLM-4.7 Flash / Cloudflare"),
    legacy_ai.Slot(8, "local", "local-model", "Локальний AI · авто: Ollama → llama.cpp", "local"),
    legacy_ai.Slot(9, "codex", "codex-chatgpt", "Codex / ChatGPT", "codex"),
)

_RC109_COMPLEX_PURPOSES = {
    "final_editor", "dedupe_adjudication", "research", "deep_review", "complex_rewrite",
}

_RC109_CHEAP_MODEL_RANK: dict[str, int] = {
    "gemini-3.5-flash": 10,
    "qwen/qwen3.8-27b": 20,
    "openai/gpt-oss-120b": 25,
    "nvidia/nemotron-3-super-120b-a12b": 30,
    "@cf/zai-org/glm-4.7-flash": 35,
    "@cf/google/gemma-4-26b-a4b-it": 40,
    "nvidia/nemotron-3-ultra-550b-a55b": 80,
    "local-model": 90,
    "codex-chatgpt": 100,
}


def _rc109_route_slots(slots: Iterable[legacy_ai.Slot], purpose: str) -> list[legacy_ai.Slot]:
    """Purpose-aware, cost-conscious route order.

    Free/cheap reviewed routes are attempted before expensive reference routes.
    Ultra remains available, but moves forward only for explicitly complex tasks.
    This changes ordering only; health/cooldown/QA still decide actual usability.
    """
    value = str(purpose or "content").strip().casefold()
    complex_task = value in _RC109_COMPLEX_PURPOSES
    short_json = value in {"editorial_selector", "monitoring_selector", "value_gate", "health_probe"}

    def key(slot: legacy_ai.Slot) -> tuple[int, int]:
        model = str(slot.model or "")
        rank = int(_RC109_CHEAP_MODEL_RANK.get(model, 60))
        if complex_task:
            if model == "nvidia/nemotron-3-super-120b-a12b":
                rank = 10
            elif model == "nvidia/nemotron-3-ultra-550b-a55b":
                rank = 20
            elif model == "gemini-3.5-flash":
                rank = 30
        elif short_json:
            if model == "gemini-3.5-flash":
                rank = 10
            elif model == "qwen/qwen3.8-27b":
                rank = 15
            elif model == "nvidia/nemotron-3-super-120b-a12b":
                rank = 20
        else:
            if model == "nvidia/nemotron-3-super-120b-a12b":
                rank = 10
            elif model == "gemini-3.5-flash":
                rank = 20
            elif model == "openai/gpt-oss-120b":
                rank = 25
        if str(slot.provider or "").casefold() == "openrouter":
            rank = 55
        return rank, int(getattr(slot, "priority", 999) or 999)

    return sorted(list(slots), key=key)


def _cooldown_active(value: str) -> bool:
    if not value:
        return False
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc) > datetime.now(timezone.utc)
    except Exception:
        return False


def _until(seconds: int) -> str:
    if int(seconds) <= 0:
        return ""
    return (datetime.now(timezone.utc) + timedelta(seconds=int(seconds))).astimezone().isoformat(timespec="seconds")


def _codex_retry_after_seconds(message: str) -> int:
    """Parse a provider-supplied reset time without guessing a calendar date."""
    text = str(message or "")
    duration = re.search(
        r"(?:try\s+again\s+in|retry\s+after|resets?\s+in)\s+"
        r"(?:(\d+)\s*h(?:ours?)?\s*)?(?:(\d+)\s*m(?:in(?:utes?)?)?\s*)?"
        r"(?:(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?)?",
        text, flags=re.IGNORECASE,
    )
    if duration and any(value is not None for value in duration.groups()):
        hours, minutes, seconds = duration.groups()
        return min(14 * 86400, max(60, int(
            float(hours or 0) * 3600 + float(minutes or 0) * 60 + float(seconds or 0) + 90
        )))

    iso = re.search(
        r"(?:try\s+again\s+at|reset(?:s)?\s+at)\s+"
        r"(\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)",
        text, flags=re.IGNORECASE,
    )
    if iso:
        try:
            when = datetime.fromisoformat(iso.group(1).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=datetime.now().astimezone().tzinfo)
            return min(14 * 86400, max(60, int(
                (when.astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds() + 90
            )))
        except ValueError:
            pass

    match = re.search(
        r"(?:try\s+again\s+at|reset(?:s)?\s+at)\s+"
        r"([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,\s*(\d{4})\s+"
        r"(\d{1,2}):(\d{2})\s*(AM|PM)",
        text, flags=re.IGNORECASE,
    )
    if not match:
        return 0
    month, day, year, hour, minute, ampm = match.groups()
    raw = f"{month} {day} {year} {hour}:{minute} {ampm.upper()}"
    for fmt in ("%b %d %Y %I:%M %p", "%B %d %Y %I:%M %p"):
        try:
            parsed = datetime.strptime(raw, fmt)
            local_tz = datetime.now().astimezone().tzinfo or timezone.utc
            parsed = parsed.replace(tzinfo=local_tz)
            delta = int((parsed.astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds()) + 90
            return min(14 * 86400, max(60, delta))
        except ValueError:
            continue
    return 0


def _compact_local_prompt(prompt: str, *, limit: int) -> str:
    text = str(prompt or "").strip()
    if len(text) <= limit:
        return text
    marker = "\n\n[... локальний CPU-контекст скорочено без зміни вимог до відповіді ...]\n\n"
    # Keep policy/instructions from the front and output/evidence tail. This is much
    # cheaper than feeding a 4B CPU model the full cloud prompt for every attempt.
    head = max(1200, int(limit * 0.57))
    tail = max(900, limit - head - len(marker))
    return text[:head].rstrip() + marker + text[-tail:].lstrip()


def _failure_meta(exc: Exception) -> tuple[ProviderState, int, str]:
    """Return (visible state, cooldown seconds, scope).

    Only genuine transport/auth/quota/model failures poison model health. A valid
    HTTP/local response that fails article QA is a task failure and MUST NOT become
    NETWORK_DOWN. That distinction is the core RC46 health fix.
    """
    kind = str(getattr(exc, "kind", "") or "").casefold()
    text = str(exc).casefold()
    retry_after = int(getattr(exc, "retry_after", 0) or 0)

    if kind == "model_access":
        return ProviderState.MODEL_UNSUPPORTED, 6 * 3600, "model"
    if kind == "vpn_down":
        # Every OpenRouter model uses the same VPN: leave this task to the other
        # providers, and let the next task find the VPN up again.
        return ProviderState.NETWORK_DOWN, 60, "provider"
    # ProviderAPIError carries classified transport status; raw upstream
    # metadata (e.g. nested Forbidden in an OpenRouter 502) is not auth proof.
    status = int(getattr(exc, "status", 0) or 0)
    if kind == "auth" or (isinstance(exc, ProviderAPIError) and status in {401, 403}):
        return ProviderState.AUTH_ERROR, 1800, "provider"
    if kind == "configuration" or (not kind and ("не налаштовано" in text or "is missing" in text)):
        return ProviderState.CONFIG_ERROR, 900, "provider"
    if isinstance(exc, ProviderAPIError) and kind == "temporary" and status >= 500:
        return ProviderState.NETWORK_DOWN, 60, "model"
    if kind == "quota" or any(x in text for x in ("usage limit", "quota/rate limit", "credits exhausted")):
        if "usage limit" in text or "credits exhausted" in text:
            return ProviderState.QUOTA, min(14 * 24 * 3600, max(60, retry_after)) if retry_after > 0 else 3600, "model"
        return ProviderState.QUOTA, min(6 * 3600, max(300, retry_after or 900)), "model"
    # An HTTP 410 or explicit end-of-life is permanent; do not retry every
    # six hours. The quarantine is scoped to this model, never the provider.
    if status == 410 or kind == "gone" or any(x in text for x in ("end of life", "no longer available")):
        return ProviderState.MODEL_UNSUPPORTED, 30 * 24 * 3600, "model"
    # A plain 404 or unknown model may still be a temporary catalog problem.
    if kind == "model" or any(x in text for x in ("model_not_found", "model unavailable", "unknown model")):
        return ProviderState.MODEL_UNSUPPORTED, 6 * 3600, "model"
    if kind == "request_too_large" or any(x in text for x in ("request too large", "context length", "context_length")):
        return ProviderState.MODEL_UNSUPPORTED, 0, "task"
    if kind == "timeout" or any(x in text for x in ("timed out", "не завершила", "перевищено ліміт")):
        return ProviderState.TIMEOUT, 120, "model"
    if kind == "network" or any(x in text for x in ("network request failed", "dns", "name resolution")):
        return ProviderState.NETWORK_DOWN, 60, "model"
    if kind in {"bad_response", "validation", "quality"}:
        return ProviderState.UNKNOWN, 0, "task"
    if kind == "temporary":
        status = int(getattr(exc, "status", 0) or 0)
        if status == 429:
            return ProviderState.RATE_LIMIT, max(60, min(900, retry_after or 120)), "model"
        return ProviderState.NETWORK_DOWN, 60, "model"
    return ProviderState.UNKNOWN, 0, "task"



def _rc111_qa_signature(error: Exception) -> str:
    """Collapse deterministic QA messages into stable failure classes."""
    low=str(error or "").casefold()
    if "reader_2390_contradictory_approval" in low:
        return "reader_contradictory_approval"
    if "metric_conversion_2390" in low:
        return "metric_conversion"
    if "science_reader_acronym" in low:
        return "unexplained_acronym"
    if "понад жорсткий ліміт" in low or "надто довго" in low:
        return "length"
    if "незавершене речення або обірваний текст" in low or "останнє речення обірване" in low:
        return "truncated_tail"
    if "жорсткий qa: сусіднє слово повторено двічі" in low:
        return "repeated_word"
    if "ai додав число" in low:
        return "invented_number"
    if "ai додав назву/модель" in low:
        return "invented_name"
    if "editorial_placeholder_leak_2380" in low:
        return "placeholder_leak"
    if "source-body qa" in low or "атрибуц" in low or "джерело має лишатися тільки у footer" in low:
        return "source_attribution"
    if "суцільна стіна" in low or "надто довгий абзац" in low:
        return "structure"
    if "не повернув природний український текст" in low:
        return "ukrainian_language"
    if "надто коротко" in low:
        return "too_short"
    if "неповернув json" in low or "не повернув json" in low or "пошкоджений json" in low:
        return "json"
    return ""



class AIGateway:
    """Modular V2 AI router with provider-aware health and local full fallback."""

    PROVIDER_ORDER = ("gemini", "nvidia", "groq", "cloudflare", "openrouter", "local", "codex")
    LOCAL_SHORT_TASK_MAX_OUTPUT = 220
    LOCAL_LONG_MAX_OUTPUT = 720
    # 2.3.42: Windows runs three editorial workers. One Lock for ALL OpenRouter
    # models serialized them and consumed paid-attempt caps on lock failures.
    # Permit at most three concurrent OpenRouter API calls, independently of
    # chosen model. All other providers keep their previous single-call limit.
    # Shared across gateway instances; bounded release catches double-release.
    _PROVIDER_CALL_LOCKS = {
        name: threading.BoundedSemaphore(3 if name == "openrouter" else 1)
        for name in PROVIDER_ORDER
    }

    def __init__(self, store: V2Store):
        self.store = store
        self._route_circuit = RouteContractCircuit()

    def _provider_call_lock(self, provider: str) -> threading.BoundedSemaphore:
        return self._PROVIDER_CALL_LOCKS.setdefault(str(provider), threading.BoundedSemaphore(1))

    def _health_map(self) -> dict[str, ProviderHealth]:
        return {item.provider: item for item in self.store.provider_health()}

    def _model_health_map(self) -> dict[tuple[str, str], AIModelHealth]:
        return {(item.provider, item.model): item for item in self.store.ai_model_health()}

    @staticmethod
    def _ai_mode(cfg) -> str:
        value = str(getattr(cfg, "ai_mode", "") or "").strip().casefold()
        if value in {"free", "openrouter", "codex"}:
            return value
        if bool(getattr(cfg, "codex_enabled", False)):
            return "codex"
        if bool(getattr(cfg, "openrouter_enabled", False)):
            return "openrouter"
        return "free"

    @staticmethod
    def _mode_allows(mode: str, provider: str) -> bool:
        """Downward-only AI cascade.

        codex      -> codex, openrouter, free providers
        openrouter -> openrouter, free providers
        free       -> free providers only
        """
        free = {"gemini", "nvidia", "groq", "cloudflare", "local"}
        if mode == "codex":
            return provider == "codex" or provider == "openrouter" or provider in free
        if mode == "openrouter":
            return provider == "openrouter" or provider in free
        return provider in free

    def _configured(self, provider: str, cfg) -> bool:
        mode = self._ai_mode(cfg)
        if not self._mode_allows(mode, provider):
            return False
        if provider == "codex":
            try:
                status = inspect_codex()
                return bool(status.installed)
            except Exception:
                return True
        if provider == "openrouter":
            return bool(getattr(cfg, "openrouter_api_key", ""))
        if provider == "gemini":
            return bool(cfg.gemini_api_key)
        if provider == "nvidia":
            return bool(cfg.nvidia_api_key)
        if provider == "groq":
            return bool(cfg.groq_api_key)
        if provider == "cloudflare":
            return bool(cfg.cloudflare_account_id and cfg.cloudflare_api_token)
        if provider == "local":
            return bool(cfg.local_enabled)
        return False

    def _runtime_slots(self, cfg) -> list[legacy_ai.Slot]:
        return [
            slot for slot in PRODUCTION_SLOTS
            if slot.provider in {"gemini", "nvidia", "groq", "cloudflare", "local", "codex"}
        ]

    def _openrouter_task_slots(
        self,
        cfg,
        *,
        purpose: str,
        prompt_chars: int,
        max_output_tokens: int,
    ) -> list[legacy_ai.Slot]:
        manual = [
            str(item or "").strip()
            for item in (getattr(cfg, "openrouter_models", []) or [])
            if _chat_compatible_id(str(item or "").strip())
        ][:8]
        if manual:
            models = tuple(manual)
        else:
            strategy = str(getattr(cfg, "openrouter_strategy", "balanced") or "balanced").strip().casefold()
            try:
                models = candidate_model_ids_for_task(
                    purpose=str(purpose or "content"),
                    prompt_chars=max(0, int(prompt_chars)),
                    max_output_tokens=max(1, int(max_output_tokens)),
                    strategy=strategy,
                    limit=5,
                )
            except Exception as exc:
                event(
                    "ai", "OpenRouter task catalog unavailable", level=30,
                    purpose=str(purpose or "content"), detail=str(exc)[:700],
                )
                models = ()
        eligible = tuple(model_id for model_id in models if _chat_compatible_id(model_id))
        if len(eligible) != len(models):
            event(
                "ai", "specialized OpenRouter endpoints excluded from chat routing",
                purpose=str(purpose), filtered=len(models) - len(eligible),
            )
        return [
            legacy_ai.Slot(20 + index, "openrouter", model_id, f"{model_id} / OpenRouter")
            for index, model_id in enumerate(eligible, start=1)
        ]

    # 2.3.23: measured output-contract success per (purpose, model). A model that
    # keeps failing a task's contract (no JSON, empty answer, reasoning only) is
    # tried last for that task instead of burning the first attempt of every
    # article. In-memory only: operator configuration and saved health untouched.
    _CONTRACT_MIN_SAMPLES = 4
    _CONTRACT_BAD_RATE = 0.34

    def _contract_stats(self) -> dict[tuple[str, str], list[int]]:
        stats = getattr(self, "_contract_outcomes", None)
        if stats is None:
            stats = {}
            self._contract_outcomes = stats
        return stats

    def _note_contract_outcome(self, purpose: str, model: str, *, ok: bool, error: object = None) -> None:
        if not ok and not _contract_class_failure(error):
            return   # a factual/readability objection is about the article, not the model
        key = (str(purpose or "content").casefold(), str(model or "").casefold())
        record = self._contract_stats().setdefault(key, [0, 0])
        record[0 if ok else 1] += 1
        # A sequence of broken JSON/evidence contracts is not a valid negative
        # editorial verdict. Demote only this purpose/model, never provider health.
        if not hasattr(self, "_contract_failure_streak_2365"):
            self._contract_failure_streak_2365 = {}
        self._contract_failure_streak_2365[key] = 0 if ok else self._contract_failure_streak_2365.get(key, 0) + 1
        if sum(record) > 40:          # keep a moving picture, not a lifetime verdict
            record[0], record[1] = record[0] // 2, record[1] // 2

    def _contract_unreliable(self, purpose: str, model: str) -> bool:
        # LIVE 2.3.24: ling tiny repeatedly returns no JSON on selectors.
        # Put it last from the first job, without touching user configuration.
        if (str(purpose or "").casefold() in {"editorial_selector", "monitoring_selector"}
                and str(model or "").casefold() == "inclusionai/ling-3.0-tiny"):
            return True
        key = (str(purpose or "content").casefold(), str(model or "").casefold())
        if key[0] in {"editorial_selector", "monitoring_selector", "reader_gate", "value_gate", "commercial_value_gate", "writer", "final_editor", "rewrite", "complex_rewrite"} and getattr(self, "_contract_failure_streak_2365", {}).get(key, 0) >= 2:
            return True
        ok, bad = self._contract_stats().get(
            (str(purpose or "content").casefold(), str(model or "").casefold()), (0, 0))
        total = ok + bad
        return total >= self._CONTRACT_MIN_SAMPLES and ok / total < self._CONTRACT_BAD_RATE

    def _order_by_contract_success(self, slots: list, purpose: str) -> list:
        demoted = [s for s in slots if self._contract_unreliable(purpose, s.model)]
        if not demoted or len(demoted) == len(slots):
            return slots
        event("ai", "unreliable models tried last for this task", purpose=str(purpose or "content"),
              models=[s.model for s in demoted][:6], operator_configuration_unchanged=True)
        return [s for s in slots if s not in demoted] + demoted

    def _story_review_order(self, slots):
        def rank(slot):
            model = slot.model.casefold()
            return (self._contract_unreliable("reader_gate", model),
                    model == "qwen/qwen3.7-flash")
        return sorted(slots, key=rank)

    def _provider_slots(self, provider: str, cfg) -> list[legacy_ai.Slot]:
        if provider == "openrouter":
            return self._openrouter_task_slots(
                cfg,
                purpose="health_probe",
                prompt_chars=20,
                max_output_tokens=96,
            )
        return [slot for slot in self._runtime_slots(cfg) if slot.provider == provider]

    def _openrouter_budget_status(self, cfg) -> tuple[bool, str]:
        daily=max(0.0,float(getattr(cfg,"openrouter_daily_budget_usd",0.0) or 0.0))
        monthly=max(0.0,float(getattr(cfg,"openrouter_monthly_budget_usd",0.0) or 0.0))
        spent_24h=self.store.openrouter_spend_usd(hours=24)
        spent_month=self.store.openrouter_spend_usd(month=True)
        if daily > 0 and spent_24h >= daily:
            return False, f"24h budget exhausted: ${spent_24h:.4f}/${daily:.4f}"
        if monthly > 0 and spent_month >= monthly:
            return False, f"monthly budget exhausted: ${spent_month:.4f}/${monthly:.4f}"
        return True, f"24h ${spent_24h:.4f}/${daily:.4f} · month ${spent_month:.4f}/${monthly:.4f}"

    def _mark_openrouter_budget_block(self, cfg) -> None:
        ok, detail=self._openrouter_budget_status(cfg)
        if ok:
            return
        health=self._health_map().get("openrouter", ProviderHealth(provider="openrouter"))
        health.state=ProviderState.QUOTA
        health.detail=detail
        health.cooldown_until=_until(300)
        health.updated_at=now_iso()
        self.store.set_provider_health(health)
        event("ai","OpenRouter budget blocked",provider="openrouter",detail=detail)
    def _provider_blocked(self, provider: str) -> bool:
        current = self._health_map().get(provider)
        return bool(
            current
            and current.state in {ProviderState.AUTH_ERROR, ProviderState.CONFIG_ERROR}
            and _cooldown_active(current.cooldown_until)
        )

    def _model_blocked(self, provider: str, model: str) -> bool:
        current = self._model_health_map().get((provider, model))
        # 2.3.42: a confirmed HTTP 410/404 or unsupported output contract
        # does not magically recover when an old cooldown timestamp expires.
        # Keep operator configuration intact: a successful EXPLICIT health
        # probe can still restore this model through _mark_probe_success().
        return bool(current and (
            current.state == ProviderState.MODEL_UNSUPPORTED
            or _cooldown_active(current.cooldown_until)
        ))

    def _outage_retry_seconds(self, slots, configured: set[str]) -> int:
        """Avoid repeated queue claims while every eligible route is cooling.
        Keep the established short retry for unknown/mixed causes. A proven
        recovery wakes only AI-blocked work through the existing store path.
        """
        try:
            health = self._health_map()
            models = self._model_health_map()
        except Exception as exc:
            # Retry optimization is optional; persistent diagnostics must not
            # replace the original GatewayExhausted with a store read failure.
            event("ai", "route cooldown evidence unavailable 2431",
                  cause=type(exc).__name__)
            return 180
        remaining = []
        now = datetime.now(timezone.utc)
        for slot in slots:
            if slot.provider not in configured:
                continue
            provider = health.get(slot.provider)
            model = models.get((slot.provider, slot.model))
            if (provider and provider.state in {ProviderState.AUTH_ERROR, ProviderState.CONFIG_ERROR}
                    and _cooldown_active(provider.cooldown_until)):
                row = provider
            elif model and (model.state == ProviderState.MODEL_UNSUPPORTED or _cooldown_active(model.cooldown_until)):
                row = model
            else:
                return 180
            if row.state == ProviderState.MODEL_UNSUPPORTED:
                remaining.append(900)
                continue
            try:
                deadline = datetime.fromisoformat(row.cooldown_until.replace("Z", "+00:00"))
                if deadline.tzinfo is None:
                    deadline = deadline.replace(tzinfo=timezone.utc)
                remaining.append(int((deadline - now).total_seconds()) + 1)
            except (ValueError, TypeError, AttributeError):
                return 180
        return max(180, min(900, min(remaining))) if remaining else 180

    def _mark_model_success(self, provider: str, model: str, detail: str = "") -> None:
        current = self._model_health_map().get((provider, model), AIModelHealth(provider=provider, model=model))
        current.state = ProviderState.HEALTHY
        current.detail = str(detail or "request OK")[:1200]
        current.consecutive_failures = 0
        current.success_count += 1
        current.cooldown_until = ""
        current.updated_at = now_iso()
        self.store.set_ai_model_health(current)

    def _mark_task_failure(self, provider: str, model: str, exc: Exception) -> None:
        event(
            "ai",
            "AI output/task failure; provider health preserved",
            provider=provider,
            model=model,
            detail=str(exc)[:700],
        )

    def _mark_model_failure(self, provider: str, model: str, exc: Exception) -> tuple[ProviderState, str]:
        state, seconds, scope = _failure_meta(exc)
        if scope == "task":
            self._mark_task_failure(provider, model, exc)
            return state, scope

        current = self._model_health_map().get((provider, model), AIModelHealth(provider=provider, model=model))
        next_failure = int(current.consecutive_failures or 0) + 1
        if provider == "local" and state == ProviderState.TIMEOUT:
            # Local CPU can recover immediately after a single slow article. Do not
            # repeat RC42's 30-minute self-ban.
            seconds = min(max(seconds, 120), 300)
        elif state == ProviderState.NETWORK_DOWN and next_failure >= 2:
            seconds = max(seconds, min(600, 60 * (2 ** min(3, next_failure - 1))))
        current.state = state
        current.detail = str(exc)[:1200]
        current.consecutive_failures = next_failure
        current.failure_count += 1
        current.cooldown_until = _until(seconds)
        current.updated_at = now_iso()
        self.store.set_ai_model_health(current)

        if scope == "provider":
            health = self._health_map().get(provider, ProviderHealth(provider=provider))
            health.state = state
            health.model = model
            health.detail = str(exc)[:1200]
            health.consecutive_failures += 1
            health.failure_count += 1
            health.cooldown_until = _until(seconds)
            health.updated_at = now_iso()
            self.store.set_provider_health(health)

        event(
            "ai",
            "model failure",
            provider=provider,
            model=model,
            state=str(state),
            scope=scope,
            cooldown_seconds=seconds,
            detail=str(exc)[:700],
        )
        return state, scope

    def mark_stale_provider_health_on_start(self, started_at: str) -> int:
        """Mark prior-run provider failures UNVERIFIED, without making API calls.

        Only display-level summary is touched; model errors, cooldowns and
        historical counters remain intact until a real probe/work succeeds.
        """
        changed = 0
        for current in self.store.provider_health():
            models = self.store.ai_model_health(current.provider)
            if current.state == ProviderState.CONFIG_ERROR:
                continue
            latest = max((str(m.updated_at or "") for m in models), default="")
            if latest and latest >= str(started_at or ""):
                continue
            if current.state == ProviderState.UNKNOWN and current.detail.startswith("STALE:"):
                continue
            old_state = str(current.state)
            current.state = ProviderState.UNKNOWN
            current.detail = f"STALE: попередній стан {old_state}; немає API-перевірки після запуску"
            current.cooldown_until = ""
            current.updated_at = now_iso()
            self.store.set_provider_health(current)
            changed += 1
        if changed:
            event("ai", "persisted provider health marked unverified after runtime restart",
                  providers=changed, live_api_probe_performed=False)
        return changed

    def _refresh_provider_summary(self, provider: str, cfg) -> ProviderHealth:
        current = self._health_map().get(provider, ProviderHealth(provider=provider))
        if provider == "codex" and not bool(getattr(cfg, "codex_enabled", False)):
            current.state = ProviderState.UNKNOWN
            current.model = ""
            current.detail = "вимкнено вручну"
            current.cooldown_until = ""
            current.updated_at = now_iso()
            self.store.set_provider_health(current)
            return current
        if not self._configured(provider, cfg):
            current.state = ProviderState.CONFIG_ERROR
            current.model = ""
            current.detail = "не налаштовано / secret відсутній"
            current.cooldown_until = ""
            current.updated_at = now_iso()
            self.store.set_provider_health(current)
            return current
        if provider == "openrouter":
            budget_ok, budget_detail = self._openrouter_budget_status(cfg)
            if not budget_ok:
                current.state = ProviderState.QUOTA
                current.model = ""
                current.detail = budget_detail
                current.cooldown_until = _until(300)
                current.updated_at = now_iso()
                self.store.set_provider_health(current)
                return current

        # An earlier model success is not evidence of recovery from a newer
        # provider-wide auth/config failure. Only a real successful request or
        # authenticated probe clears it. Retain its original cooldown/timestamp.
        if current.state in {ProviderState.AUTH_ERROR, ProviderState.CONFIG_ERROR} and current.cooldown_until:
            return current

        models = {slot.model for slot in self._provider_slots(provider, cfg)}
        rows = [item for item in self.store.ai_model_health(provider) if item.model in models]
        # Even a HEALTHY model row is not live evidence when it predates the
        # runtime. Otherwise a failed new probe can surface an old success.
        with self.store.connect() as con:
            boot_row = con.execute("SELECT value FROM meta WHERE key='runtime_source_freshness_started_at'").fetchone()
        boot_at = str(boot_row[0] or "") if boot_row else ""
        healthy = [item for item in rows
                   if item.state == ProviderState.HEALTHY
                   and not _cooldown_active(item.cooldown_until)
                   and (not boot_at or str(item.updated_at or "") >= boot_at)]
        total = len(models)
        if healthy:
            winner = max(healthy, key=lambda item: item.updated_at or "")
            restored = current.state != ProviderState.HEALTHY
            current.state = ProviderState.HEALTHY
            current.model = winner.model
            current.detail = f"моделей healthy {len(healthy)}/{total}; активна {winner.model}"
            current.consecutive_failures = 0
            current.success_count = sum(int(item.success_count or 0) for item in rows)
            current.failure_count = sum(int(item.failure_count or 0) for item in rows)
            current.cooldown_until = ""
            current.updated_at = now_iso()
            self.store.set_provider_health(current)
            if restored:
                woke = self.store.wake_blocked(BlockedBy.AI, limit=500)
                event("ai", "provider restored", provider=provider, model=winner.model, woke_waiting_ai=woke)
            return current

        if rows:
            latest = max(rows, key=lambda item: item.updated_at or "")
            # A current summary timestamp is NOT a new API validation.
            with self.store.connect() as con:
                marker = con.execute("SELECT value FROM meta WHERE key='runtime_source_freshness_started_at'").fetchone()
            started_at = str(marker[0] or "") if marker else ""
            if started_at and str(latest.updated_at or "") < started_at:
                current.state = ProviderState.UNKNOWN
                current.model = latest.model
                current.detail = f"STALE: {latest.model} — перевірка до запуску, {latest.state}; нову API-перевірку не підтверджено"
                current.cooldown_until = ""
                current.updated_at = now_iso()
                self.store.set_provider_health(current)
                return current
            current.state = latest.state
            current.model = latest.model
            current.detail = f"0/{total} моделей healthy; остання: {latest.model}: {latest.detail[:700]}"
            current.consecutive_failures = sum(int(item.consecutive_failures or 0) for item in rows)
            current.success_count = sum(int(item.success_count or 0) for item in rows)
            current.failure_count = sum(int(item.failure_count or 0) for item in rows)
            active = [item.cooldown_until for item in rows if _cooldown_active(item.cooldown_until)]
            current.cooldown_until = min(active) if active else ""
        else:
            current.state = ProviderState.UNKNOWN
            current.model = ""
            current.detail = f"0/{total} моделей перевірено"
            current.cooldown_until = ""
        current.updated_at = now_iso()
        self.store.set_provider_health(current)
        return current

    def _mark_success(self, provider: str, slot_model: str, runtime_model: str, detail: str = "") -> None:
        self._mark_model_success(provider, slot_model, detail or f"success via {runtime_model}")
        current = self._health_map().get(provider, ProviderHealth(provider=provider))
        restored = current.state != ProviderState.HEALTHY
        current.state = ProviderState.HEALTHY
        current.model = runtime_model or slot_model
        current.detail = detail or "AI request OK"
        current.consecutive_failures = 0
        current.cooldown_until = ""
        current.updated_at = now_iso()
        self.store.set_provider_health(current)
        if restored:
            woke = self.store.wake_blocked(BlockedBy.AI, limit=500)
            event("ai", "provider restored", provider=provider, model=current.model, woke_waiting_ai=woke)


    def _mark_probe_success(self, provider: str, slot_model: str, runtime_model: str) -> None:
        current = self._model_health_map().get((provider, slot_model), AIModelHealth(provider=provider, model=slot_model))
        current.state = ProviderState.HEALTHY
        current.detail = f"manual/authenticated health probe OK via {runtime_model or slot_model}"
        current.consecutive_failures = 0
        current.cooldown_until = ""
        current.updated_at = now_iso()
        self.store.set_ai_model_health(current)
        health = self._health_map().get(provider, ProviderHealth(provider=provider))
        restored = health.state != ProviderState.HEALTHY
        health.state = ProviderState.HEALTHY
        health.model = runtime_model or slot_model
        health.detail = "manual/authenticated health probe OK"
        health.consecutive_failures = 0
        health.cooldown_until = ""
        health.updated_at = now_iso()
        self.store.set_provider_health(health)
        if restored:
            woke = self.store.wake_blocked(BlockedBy.AI, limit=500)
            event("ai", "provider restored by authenticated probe 2431", provider=provider,
                  model=health.model, woke_waiting_ai=woke)

    def _mark_probe_failure(self, provider: str, model: str, exc: Exception) -> tuple[ProviderState, str]:
        state, seconds, scope = _failure_meta(exc)
        current = self._model_health_map().get((provider, model), AIModelHealth(provider=provider, model=model))
        current.state = state
        current.detail = f"health probe: {str(exc)[:1100]}"
        current.consecutive_failures = max(1, int(current.consecutive_failures or 0))
        current.cooldown_until = _until(seconds) if scope != "task" else ""
        current.updated_at = now_iso()
        self.store.set_ai_model_health(current)
        if scope == "provider":
            health = self._health_map().get(provider, ProviderHealth(provider=provider))
            health.state = state
            health.model = model
            health.detail = current.detail
            health.consecutive_failures = max(1, int(health.consecutive_failures or 0))
            health.cooldown_until = current.cooldown_until
            health.updated_at = now_iso()
            self.store.set_provider_health(health)
        return state, scope

    def _set_last_actual_cost(self, value: float) -> None:
        ctx = getattr(self, "_openrouter_cost_context", None)
        if ctx is None:
            ctx = threading.local()
            self._openrouter_cost_context = ctx
        ctx.value = max(0.0, float(value or 0.0))

    def _consume_last_actual_cost(self) -> float:
        ctx = getattr(self, "_openrouter_cost_context", None)
        value = max(0.0, float(getattr(ctx, "value", 0.0) or 0.0)) if ctx is not None else 0.0
        if ctx is not None:
            ctx.value = 0.0
        return value
    def _call_slot(
        self,
        slot: legacy_ai.Slot,
        cfg,
        prompt: str,
        *,
        max_output_tokens: int,
        timeout_seconds: int,
        json_mode: bool = False,
        exact_model: bool = False,
        single_request: bool = False,
    ) -> tuple[str, str, str, int, int, int]:
        provider = slot.provider
        self._set_last_actual_cost(0.0)
        if provider == "codex":
            try:
                return str(run_codex(prompt)).strip(), slot.model, slot.label, 0, 0, 0
            except CodexEngineError as exc:
                low = str(exc).casefold()
                if any(x in low for x in ("usage limit", "quota", "rate limit", "429", "credits")):
                    retry = _codex_retry_after_seconds(str(exc))
                    raise ProviderAPIError(str(exc), kind="quota", retry_after=retry or None) from exc
                if any(x in low for x in ("login", "auth", "not authenticated", "не авториз")):
                    raise ProviderAPIError(str(exc), kind="auth") from exc
                raise ProviderAPIError(str(exc), kind="temporary") from exc

        if provider == "gemini":
            reply = gemini_generate(
                model=slot.model,
                api_key=cfg.gemini_api_key,
                prompt=prompt,
                max_output_tokens=max_output_tokens,
                timeout_seconds=max(8, int(timeout_seconds)),
                json_mode=json_mode,
            )
            return reply.text, reply.model, slot.label, reply.input_tokens, reply.output_tokens, reply.total_tokens

        if provider in {"nvidia", "groq", "cloudflare", "openrouter"}:
            key = {
                "nvidia": cfg.nvidia_api_key,
                "groq": cfg.groq_api_key,
                "cloudflare": cfg.cloudflare_api_token,
                "openrouter": getattr(cfg, "openrouter_api_" + "key", ""),
            }[provider]
            reply = openai_compatible_chat(
                provider,
                model=slot.model,
                api_key=key,
                account_id=getattr(cfg, "cloudflare_account_id", ""),
                **({"exact_model": True} if exact_model else {}),
                **({"single_request": True} if single_request else {}),
                prompt=prompt,
                max_output_tokens=max_output_tokens,
                timeout_seconds=max(8, int(timeout_seconds)),
                json_mode=json_mode,
            )
            self._set_last_actual_cost(float(getattr(reply, "actual_cost_usd", 0.0) or 0.0))
            return (
                reply.text,
                reply.model,
                slot.label,
                int(getattr(reply, "input_tokens", 0) or 0),
                int(getattr(reply, "output_tokens", 0) or 0),
                int(getattr(reply, "total_tokens", 0) or 0),
            )

        if provider == "local":
            requested = int(max_output_tokens)
            short = requested <= self.LOCAL_SHORT_TASK_MAX_OUTPUT
            local_prompt = _compact_local_prompt(prompt, limit=3200 if short else 5600)
            local_budget = max(48, min(requested, self.LOCAL_SHORT_TASK_MAX_OUTPUT if short else self.LOCAL_LONG_MAX_OUTPUT))
            if local_budget <= 96 and len(local_prompt) <= 1600:
                local_timeout = 90
            elif short:
                local_timeout = 120
            else:
                local_timeout = 300
            try:
                text, target = generate_local_text(
                    preferred_model=cfg.local_model,
                    manual_base_url=cfg.local_base_url,
                    manual_model=cfg.local_model,
                    prompt=local_prompt,
                    max_output_tokens=local_budget,
                    temperature=0.0,
                    timeout_seconds=bounded_local_timeout(local_timeout, caller_timeout=timeout_seconds),
                )
            except LocalAIRuntimeError as exc:
                low = str(exc).casefold()
                kind = "timeout" if any(x in low for x in ("timeout", "не завершила", "секунд")) else "temporary"
                raise ProviderAPIError(str(exc), kind=kind) from exc
            return str(text).strip(), str(getattr(target, "model", "") or slot.model), str(getattr(target, "label", "") or slot.label), 0, 0, 0

        raise ProviderAPIError(f"Unknown provider {provider}", kind="configuration")

    def _repair_local_candidate(
        self,
        cfg,
        *,
        prompt: str,
        bad_output: str,
        error: Exception,
        max_output_tokens: int,
    ) -> tuple[str, str, str]:
        repair = (
            "Виправ попередню відповідь так, щоб вона пройшла перевірку нижче. "
            "Не додавай жодних нових фактів, чисел, дат, назв або висновків. "
            "Якщо потрібен JSON, поверни лише валідний JSON без markdown.\n\n"
            f"ПОМИЛКА ПЕРЕВІРКИ: {error}\n\n"
            f"ПОПЕРЕДНЯ ВІДПОВІДЬ:\n{str(bad_output)[:2800]}\n\n"
            f"ПОЧАТКОВЕ ЗАВДАННЯ:\n{_compact_local_prompt(prompt, limit=2600)}"
        )
        text, target = generate_local_text(
            preferred_model=cfg.local_model,
            manual_base_url=cfg.local_base_url,
            manual_model=cfg.local_model,
            prompt=repair,
            max_output_tokens=max(96, min(int(max_output_tokens), self.LOCAL_LONG_MAX_OUTPUT)),
            temperature=0.0,
            timeout_seconds=150,
        )
        return str(text).strip(), str(getattr(target, "model", "") or "local-model"), str(getattr(target, "label", "") or "local")

    def run(
        self,
        prompt: str,
        *,
        validator: Callable[[str], object] | None = None,
        max_output_tokens: int = 800,
        timeout_seconds: int = 25,
        allowed_providers: Iterable[str] | None = None,
        purpose: str = "content",
        json_mode: bool | None = None,
        wire_contract: str = "",
    ) -> AIResult:
        # Test/runtime subclasses may bypass __init__; retain a fresh
        # per-gateway circuit without changing operator state or provider config.
        if not hasattr(self, "_route_circuit"):
            self._route_circuit = RouteContractCircuit()
        text_prompt = str(prompt or "").strip()
        if not text_prompt:
            raise ValueError("Empty AI prompt")
        cfg = load_secrets()
        allowed = None if allowed_providers is None else {str(x).casefold() for x in allowed_providers}
        attempted: list[str] = []
        failures: list[str] = []
        validation_failures = 0
        validation_signatures: dict[str, int] = {}
        transport_attempts = 0
        configured: set[str] = set()
        provider_suppressed: set[str] = set()
        busy_routes = 0
        # Small editorial gates are JSON tasks. Long writer/final-edit calls remain
        # plain text so no provider-specific JSON mode can corrupt the article body.
        if json_mode is None:
            json_mode = validator is not None and int(max_output_tokens) <= 260

        mode = self._ai_mode(cfg)
        free_slots = [
            slot for slot in _rc109_route_slots(self._runtime_slots(cfg), str(purpose or "content"))
            if slot.provider in {"gemini", "nvidia", "groq", "cloudflare", "local"}
        ]
        openrouter_slots = self._openrouter_task_slots(
            cfg,
            purpose=str(purpose or "content"),
            prompt_chars=len(text_prompt),
            max_output_tokens=max_output_tokens,
        ) if mode in {"codex", "openrouter"} else []
        # 2.3.64 owner contract: only explicitly allowlisted validated support
        # tasks may use direct models. Every other purpose is OpenRouter-only,
        # including writer/rewrite/final editor, even on outage or budget block.
        # Codex/free settings cannot silently authorize non-OpenRouter copy.
        editorial_cost_guard = str(purpose or "").casefold() in PAID_EDITORIAL_PURPOSES
        direct = support_slots(free_slots, purpose, validator, text_prompt, max_output_tokens, wire_contract=wire_contract) if wire_contract else support_slots(free_slots, purpose, validator, text_prompt, max_output_tokens)
        direct = self._order_by_contract_success(direct, purpose)
        ordered_paid = self._order_by_contract_success(openrouter_slots, purpose)
        auto_copy = editorial_cost_guard and not getattr(cfg, "openrouter_models", None)
        prices = {}
        if auto_copy:
            # Discovery, health demotion and fallback cannot bypass the same gate.
            try:
                prices = {row.id: row for row in model_catalog()}
            except Exception:
                prices = {}
            ordered_paid = [slot for slot in ordered_paid
                            if automatic_model_approved(slot.model, purpose) and slot.model in prices]
            if purpose != "reader_gate":
                # A content QA rejection is not a reason to escalate the next article.
                # Explicitly configured models retain their order. Automatic pro is
                # a fallback after ordinary routes, subject to the existing caps.
                ordered_paid.sort(key=lambda slot: (slot.model.casefold().endswith("-pro"),
                    self._contract_unreliable(purpose, slot.model),
                    estimated_request_usd(prices[slot.model], len(text_prompt), max_output_tokens)))
            elif wire_contract == "story_review_24":
                # Budget admits at most two attempts. Keep a reasoning-only
                # fallback behind other healthy reviewers for this JSON task.
                ordered_paid = self._story_review_order(ordered_paid)
        # 2.4.16: the owner copy rule applies even to manual routes. Known
        # nonzero pricing and the exact approved model list are mandatory.
        from .writing_quality_2416 import COPY_PURPOSES, paid_copy_slot
        if str(purpose or "").casefold() in COPY_PURPOSES:
            direct = []
            if not auto_copy:
                try: prices = {row.id: row for row in model_catalog()}
                except Exception: prices = {}
            ordered_paid = [slot for slot in ordered_paid if paid_copy_slot(slot, prices.get(slot.model))]
            auto_copy = True  # retain cost admission for explicit manual routes too
        if purpose in {"editorial_selector", "monitoring_selector"} and not getattr(cfg, "openrouter_models", None):
            # LIVE 2.3.69: Solar Mini returned valid selector decisions; prefer
            # it only when already admitted by the catalog and not demoted.
            ordered_paid = sorted(ordered_paid, key=lambda s: (self._contract_unreliable(purpose,s.model), s.model.casefold() != "upstage/solar-mini-4-5"))
        route_slots = direct + ordered_paid
        direct_attempted = False
        direct_admission_denied = set()
        if not route_slots:
            raise GatewayExhausted("2.3.64: немає дозволеного маршруту; написання та редактура тільки OpenRouter.",
                                   provider_outage=True, retry_seconds=300)
        # Cache only a validated selector response for an identical scoped
        # prompt/route, for at most 15 minutes. Caller-side source, policy,
        # freshness, and saturation checks still execute on every retry.
        cache_key = None
        if (mode == "openrouter" and validator is not None and purpose in
                {"editorial_selector", "monitoring_selector"} and all(current_ai_article())):
            cache_key = (current_ai_article(), purpose,
                         hashlib.sha256(text_prompt.encode("utf-8")).hexdigest(),
                         tuple((slot.provider, slot.model) for slot in route_slots),
                         tuple(sorted(allowed or ())), int(max_output_tokens))
            with _SELECTOR_CACHE_LOCK_2363:
                if not hasattr(self, "_selector_cache_2363"):
                    self._selector_cache_2363 = {}
                cached = self._selector_cache_2363.get(cache_key)
            if cached and time.monotonic() - cached[0] <= 900:
                try:
                    validator(cached[1].text)
                except Exception:
                    with _SELECTOR_CACHE_LOCK_2363:
                        self._selector_cache_2363.pop(cache_key, None)
                else:
                    event("editorial", "validated selector response reused 2363",
                          channel_id=current_ai_article()[0], article_id=current_ai_article()[1],
                          purpose=purpose, ai_calls_saved=1)
                    return AIResult(cached[1].text, cached[1].provider, cached[1].model,
                                    "validated selector checkpoint")
        retry_instruction_2370 = ""
        paid_attempts_232 = 0
        paid_spend_232 = 0.0
        paid_attempt_limit_232 = 2
        paid_spend_limit_232 = 0.006  # USD per gateway invocation, not a per-day budget.
        for slot in route_slots:
            provider = slot.provider
            support_direct = provider != "openrouter"
            if support_direct and (direct_attempted or provider in direct_admission_denied):
                continue
            # Legacy caller whitelists may restrict direct support, but must not
            # exclude the explicitly authorized paid fallback or text writer.
            openrouter_contract = provider == "openrouter" and mode in {"openrouter", "codex"}
            if allowed is not None and provider not in allowed and not openrouter_contract:
                continue
            if not self._configured(provider, cfg):
                continue
            configured.add(provider)
            if provider == "openrouter":
                if editorial_cost_guard and (paid_attempts_232 >= paid_attempt_limit_232 or paid_spend_232 >= paid_spend_limit_232):
                    event("ai", "2.3.19 paid editorial attempt cap", purpose=str(purpose or ""),
                          attempts=paid_attempts_232, actual_usd=round(paid_spend_232, 6))
                    break
                budget_ok, _budget_detail = self._openrouter_budget_status(cfg)
                if not budget_ok:
                    self._mark_openrouter_budget_block(cfg)
                    continue
            if provider in provider_suppressed or self._provider_blocked(provider):
                continue
            if self._model_blocked(provider, slot.model):
                continue
            # 2.2.63: recurring reasoning-only and 120s CPU timeouts are
            # model-specific and temporary. Other configured routes remain live.
            circuit_delay = self._route_circuit.remaining(provider, slot.model)
            if circuit_delay > 0:
                event("ai", "model output-contract cooldown skip",
                      provider=provider, model=slot.model,
                      remaining_seconds=round(circuit_delay),
                      purpose=str(purpose or "content"),
                      operator_configuration_unchanged=True)
                continue

            from .editorial_policy_245 import selector_output_budget
            route_output_tokens=selector_output_budget(wire_contract,provider,slot.model,max_output_tokens)
            # Wait in a bounded provider-capacity queue. An OpenRouter call on
            # model A must not block otherwise free capacity for model B.
            # A lock timeout means NOTHING was sent: no paid attempt/token charge,
            # no model-health change and no reason to classify article QUALITY.
            lock = self._provider_call_lock(provider)
            wait_for_lock = 1.0 if support_direct else 6.0 if provider == "local" else min(
                25.0, max(8.0, float(timeout_seconds) * 0.75)
            )
            queued_at = time.monotonic()
            acquired = lock.acquire(timeout=wait_for_lock)
            if not acquired:
                busy_routes += 1
                failures.append(f"{slot.label}: local AI capacity queue timed out")
                event("ai", "AI work capacity wait timed out",
                      provider=provider, model=slot.model,
                      waited_seconds=round(time.monotonic() - queued_at, 2),
                      purpose=str(purpose or "content"),
                      paid_attempt_charged=False)
                continue
            # Check projected spend before consuming a paid attempt or sending.
            projected = 0.0
            if provider == "openrouter" and auto_copy:
                projected = estimated_request_usd(prices[slot.model], len(text_prompt + retry_instruction_2370), route_output_tokens)
                if projected > AUTO_CALL_USD or paid_spend_232 + projected > paid_spend_limit_232:
                    lock.release()
                    event("ai", "automatic route cost admission denied 2372", model=slot.model, purpose=purpose,
                          projected_usd=round(projected, 6), article_id=current_ai_article()[1])
                    continue
                daily = float(getattr(cfg, "openrouter_daily_budget_usd", 0) or 0)
                monthly = float(getattr(cfg, "openrouter_monthly_budget_usd", 0) or 0)
                try:
                    if ((daily > 0 and self.store.openrouter_spend_usd(hours=24) + projected > daily)
                        or (monthly > 0 and self.store.openrouter_spend_usd(month=True) + projected > monthly)):
                        lock.release()
                        continue
                except Exception:
                    lock.release()
                    raise
            if provider == "openrouter" and route_output_tokens > max_output_tokens:
                try:
                    price_row=next((x for x in model_catalog() if x.id==slot.model),None)
                    if price_row is None: route_output_tokens=max_output_tokens
                    else:
                        projected=estimated_request_usd(price_row,len(text_prompt+retry_instruction_2370),route_output_tokens)
                        daily=float(getattr(cfg,"openrouter_daily_budget_usd",0) or 0)
                        monthly=float(getattr(cfg,"openrouter_monthly_budget_usd",0) or 0)
                        if (projected>AUTO_CALL_USD or
                            (daily>0 and self.store.openrouter_spend_usd(hours=24)+projected>daily) or
                            (monthly>0 and self.store.openrouter_spend_usd(month=True)+projected>monthly)):
                            lock.release(); continue
                except Exception:
                    lock.release(); raise
            # Only a real admitted request consumes a per-task paid attempt.
            if provider == "openrouter":
                from .ai_cost_2360 import reserve_paid_attempt
                try:
                    admitted = reserve_paid_attempt(self.store, current_ai_article()[1], editorial=editorial_cost_guard, purpose=purpose, projected_usd=projected)
                except Exception:
                    lock.release()
                    raise
                if not admitted:
                    lock.release()
                    raise ArticleBudgetExhausted()
                if editorial_cost_guard:
                    paid_attempts_232 += 1
            if support_direct:
                try:
                    admitted = reserve_support(self.store, provider, text_prompt)
                except Exception as exc:
                    admitted = False
                    event("ai", "support admission unavailable 2364", provider=provider, error=type(exc).__name__)
                if not admitted:
                    lock.release()
                    direct_admission_denied.add(provider)
                    event("ai", "support admission limit 2364", provider=provider, purpose=purpose)
                    continue
                direct_attempted = True
                event("ai", "direct support request admitted 2364", provider=provider, model=slot.model,
                      purpose=purpose, channel_id=current_ai_article()[0], article_id=current_ai_article()[1])
            attempted.append(f"{provider}:{slot.model}")
            from .editorial_core_24 import attempt_shape
            trace = attempt_shape(text_prompt + retry_instruction_2370)
            trace.update(channel_id=current_ai_article()[0], article_id=current_ai_article()[1],
                         purpose=str(purpose), attempt=len(attempted), provider=provider, model=slot.model,
                         outcome="unknown", cause="", input_tokens=0, output_tokens=0,
                         total_tokens=0, actual_openrouter_usd=None)
            started = time.monotonic()
            queue_wait = started - queued_at
            if queue_wait >= 0.5:
                event("ai", "AI work admitted after capacity wait",
                      provider=provider, model=slot.model,
                      waited_seconds=round(queue_wait, 2),
                      purpose=str(purpose or "content"))
            try:
                try:
                    output, runtime_model, label, input_tokens, output_tokens, total_tokens = self._call_slot(
                        slot,
                        cfg,
                        text_prompt + retry_instruction_2370,
                        max_output_tokens=route_output_tokens,
                        timeout_seconds=timeout_seconds,
                        json_mode=json_mode,
                        **({"exact_model": True, "single_request": True} if support_direct or provider == "openrouter" else {}),
                    )
                    actual_cost = self._consume_last_actual_cost()
                    trace.update(model=runtime_model, input_tokens=int(input_tokens or 0),
                                 output_tokens=int(output_tokens or 0), total_tokens=int(total_tokens or 0),
                                 actual_openrouter_usd=actual_cost, outcome="received")
                    if provider == "openrouter" and editorial_cost_guard:
                        paid_spend_232 += max(0.0, float(actual_cost or 0.0))
                    transport_attempts += 1
                    estimated_cost = _openrouter_reference_cost(runtime_model, input_tokens, output_tokens)
                    self.store.record_ai_usage(
                        provider=provider, model=runtime_model, purpose=str(purpose or "content"),
                        input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total_tokens,
                        estimated_openrouter_usd=estimated_cost,
                        actual_openrouter_usd=actual_cost,
                    )
                finally:
                    lock.release()
                if str(purpose or "").casefold() in COPY_PURPOSES and runtime_model != slot.model:
                    raise ProviderAPIError("COPY2416_UNAPPROVED_RESPONSE_MODEL", kind="bad_response")
                if not output:
                    raise ProviderAPIError("Provider returned empty text", kind="bad_response")

                if validator is not None:
                    try:
                        if support_direct:
                            validate_support_response(output, purpose, wire_contract=wire_contract) if wire_contract else validate_support_response(output, purpose)
                        validator(output)
                    except Exception as first_error:
                        trace.update(outcome="qa_rejected", cause=type(first_error).__name__)
                        if purpose == "final_editor" and "REJECT_READER_2360" in str(first_error):
                            # An explicit reader veto is terminal, not a reason to
                            # seek a more permissive model or fall back to the draft.
                            validation_failures += 1
                            failures.append(f"{slot.label}: {first_error}")
                            event("editorial", "explicit reader veto terminal 2363",
                                  article_id=current_ai_article()[1], channel_id=current_ai_article()[0])
                            break
                        # v2.2.38: delete only a short, incomplete trailing clause,
                        # then rerun the unchanged FULL editorial/source validator.
                        # A rejection of unsupported facts/polarity can never be
                        # repaired by clipping or promoted to a publication.
                        original_length = len(output)
                        salvaged = None if support_direct else conservative_completed_tail(output, first_error)
                        repaired_ok = False
                        if salvaged:
                            try:
                                validator(salvaged)
                            except Exception:
                                pass
                            else:
                                output = salvaged
                                repaired_ok = True
                                event(
                                    "ai", "truncated AI tail rescued by full QA",
                                    provider=provider, model=runtime_model,
                                    removed_chars=original_length - len(output),
                                    purpose=str(purpose or "content"),
                                )
                        # 2.2.39: duplicate-word hard QA triggered expensive
                        # cascades across 8+ models in LIVE. Propose a strictly
                        # local one-word deduplication ONLY for the exact error
                        # and only if the original full source/editorial QA passes.
                        # An unchanged/unsupported factual claim remains rejected.
                        if not repaired_ok:
                            word_candidate = None if support_direct else repair_adjacent_repeated_word(output, first_error)
                            if word_candidate:
                                try:
                                    validator(word_candidate)
                                except Exception:
                                    pass
                                else:
                                    removed = len(output) - len(word_candidate)
                                    output = word_candidate
                                    repaired_ok = True
                                    event(
                                        "ai", "adjacent repeated word repaired by full QA",
                                        provider=provider, model=runtime_model,
                                        removed_chars=removed, purpose=str(purpose or "content"),
                                    )
                        # Content-preserving source-footer/paragraph formatting
                        # repair. Original full validator must accept it.
                        if not repaired_ok:
                            formal_candidate = None if support_direct else safe_format_candidate(output, first_error)
                            if formal_candidate:
                                try:
                                    validator(formal_candidate)
                                except Exception:
                                    pass
                                else:
                                    output = formal_candidate
                                    repaired_ok = True
                                    event("ai", "2.3.2 safe formatting repaired by full QA",
                                          provider=provider, model=runtime_model,
                                          purpose=str(purpose or "content"))
                        if not repaired_ok:
                            validation_failures += 1
                            self._note_contract_outcome(purpose, runtime_model, ok=False, error=first_error)
                            signature=_rc111_qa_signature(first_error)
                            if purpose in {"writer", "final_editor", "rewrite", "complex_rewrite"} or wire_contract in {"story_brief_24", "story_review_24"}:
                                from .cost_quality_232 import retry_instruction_2370 as repair_hint
                                retry_instruction_2370 = repair_hint(first_error)
                            if signature and not support_direct:
                                validation_signatures[signature]=int(validation_signatures.get(signature,0))+1
                            self._mark_task_failure(provider, runtime_model, first_error)
                            # Local is our last-resort deterministic engine. One bounded
                            # repair turn is cheaper than throwing the article back into
                            # WAITING_AI for another full queue cycle.
                            if provider == "local":
                                try:
                                    repaired, repaired_model, repaired_label = self._repair_local_candidate(
                                        cfg,
                                        prompt=text_prompt,
                                        bad_output=output,
                                        error=first_error,
                                        max_output_tokens=max_output_tokens,
                                    )
                                    validator(repaired)
                                    output, runtime_model, label = repaired, repaired_model, repaired_label
                                    event("ai", "local candidate repaired", provider="local", model=runtime_model)
                                except Exception as repair_error:
                                    failures.append(f"{label}: QA: {first_error}; repair: {repair_error}")
                                    event(
                                        "ai", "local candidate rejected after repair", provider="local", model=runtime_model,
                                        elapsed=round(time.monotonic() - started, 2), detail=str(repair_error)[:600],
                                    )
                                    continue
                            else:
                                failures.append(f"{label}: QA: {first_error}")
                                event(
                                    "ai", "candidate rejected by QA", provider=provider, model=runtime_model,
                                    elapsed=round(time.monotonic() - started, 2), detail=str(first_error)[:600],
                                    purpose=str(purpose or "content"),
                                    channel_id=current_ai_article()[0], article_id=current_ai_article()[1],
                                    input_tokens=int(input_tokens or 0), output_tokens=int(output_tokens or 0),
                                    actual_openrouter_usd=round(float(actual_cost or 0.0), 6),
                                )
                                # RC111: if two independent reviewed routes hit the same
                                # deterministic QA class, a third/fourth model is usually
                                # pure token burn. Stop this gateway cycle and let the
                                # bounded job retry policy decide whether another cycle is warranted.
                                if signature and validation_signatures.get(signature,0)>=2:
                                    event(
                                        "ai","deterministic QA fail-fast",
                                        purpose=str(purpose or "content"),signature=signature,
                                        failures=int(validation_signatures.get(signature,0)),
                                    )
                                    break
                                continue

                self._route_circuit.clear(provider, slot.model)
                self._mark_success(provider, slot.model, runtime_model)
                self._note_contract_outcome(purpose, runtime_model, ok=True)
                summary = self._refresh_provider_summary(provider, cfg)
                event(
                    "ai", "AI success", provider=provider, model=runtime_model,
                    elapsed=round(time.monotonic() - started, 2), chars=len(output),
                    provider_state=str(summary.state), attempted=len(attempted), purpose=str(purpose or "content"),
                    input_tokens=int(input_tokens or 0), output_tokens=int(output_tokens or 0), total_tokens=int(total_tokens or 0),
                    prompt_chars=len(text_prompt), channel_id=current_ai_article()[0], article_id=current_ai_article()[1],
                    estimated_openrouter_usd=round(float(estimated_cost or 0.0), 6),
                    actual_openrouter_usd=round(float(actual_cost or 0.0), 6),
                )
                result = AIResult(output, provider, runtime_model, label, tuple(attempted), int(input_tokens or 0), int(output_tokens or 0), int(total_tokens or 0), float(estimated_cost or 0.0), float(actual_cost or 0.0))
                if cache_key is not None:
                    with _SELECTOR_CACHE_LOCK_2363:
                        if len(self._selector_cache_2363) >= 256:
                            self._selector_cache_2363.pop(next(iter(self._selector_cache_2363)), None)
                        self._selector_cache_2363[cache_key] = (time.monotonic(), result)
                trace.update(outcome="accepted", cause="")
                return result
            except Exception as exc:
                prior_outcome = trace["outcome"]
                trace.update(outcome="route_failed", cause=type(exc).__name__)
                # A returned usage receipt is charge evidence even without final content.
                reported = getattr(exc, "reported_usage", None)
                if provider == "openrouter" and reported is not None:
                    failed_model, inp, out, total, cost = reported
                    trace.update(model=failed_model, input_tokens=int(inp or 0), output_tokens=int(out or 0),
                                 total_tokens=int(total or 0), actual_openrouter_usd=cost)
                    self.store.record_ai_usage(provider=provider, model=failed_model,
                        purpose=str(purpose or "content"), input_tokens=inp, output_tokens=out,
                        total_tokens=total, estimated_openrouter_usd=_openrouter_reference_cost(failed_model, inp, out),
                        actual_openrouter_usd=cost)
                    paid_spend_232 += cost
                    transport_attempts += 1
                    from ..video_recovery_2381 import completion_failure_kind
                    event("ai", "failed completion usage recorded 2370", provider=provider, model=failed_model,
                          purpose=purpose, article_id=current_ai_article()[1], actual_openrouter_usd=cost,
                          failure_kind_2381=completion_failure_kind(exc))
                # Keep absolute attempts and invoice accounting. A transport or
                # empty completion does not consume a *content* revision slot.
                if (provider == "openrouter" and editorial_cost_guard
                        and isinstance(exc, ProviderAPIError)
                        and (prior_outcome == "unknown" or (prior_outcome == "received" and not output))):
                    from .ai_cost_2360 import release_failed_editorial_attempt
                    try:
                        release_failed_editorial_attempt(self.store, current_ai_article()[1])
                    except Exception as refund_error:
                        event("ai", "editorial attempt refund unavailable", cause=type(refund_error).__name__)
                # lock is already released by the inner finally for call failures.
                failures.append(f"{slot.label}: {exc}")
                self._note_contract_outcome(purpose, slot.model, ok=False, error=exc)
                state, scope = self._mark_model_failure(provider, slot.model, exc)
                if self._route_circuit.note_failure(provider, slot.model, exc):
                    event("ai", "model output-contract temporary cooldown",
                          provider=provider, model=slot.model,
                          purpose=str(purpose or "content"),
                          operator_configuration_unchanged=True)
                if scope == "provider":
                    provider_suppressed.add(provider)
                if suppress_reasoning_only_route(provider, exc):
                    # A second Cloudflare model with the same reasoning-only
                    # response contract wastes tokens in THIS task. The next
                    # article may try Cloudflare again; saved health unchanged.
                    provider_suppressed.add(provider)
                    event("ai", "reasoning-only Cloudflare route skipped for this task",
                          provider=provider, model=slot.model, purpose=str(purpose or "content"))
                from ..video_recovery_2381 import completion_failure_kind
                event("ai", "route failed", provider=provider, model=slot.model, state=str(state), purpose=str(purpose or "content"), detail=str(exc)[:600],
                      article_id=current_ai_article()[1], failure_kind_2381=completion_failure_kind(exc))
                continue
            finally:
                # Separate audit event; do not charge or duplicate usage rows.
                # No source, prompt body, exception text, token or credentials.
                event("ai", "editorial attempt trace 24", **trace)

        for provider in configured:
            self._refresh_provider_summary(provider, cfg)
        if not configured:
            raise GatewayExhausted("Не налаштовано жодного AI-провайдера.", retry_seconds=600, provider_outage=True, failures=failures)

        # If at least one engine returned text but every candidate failed article QA,
        # this is a content-quality retry, not a provider outage.
        if validation_failures and transport_attempts:
            raise GatewayExhausted(
                "AI відповів, але кандидати не пройшли редакційний QA. " + " | ".join(failures[-6:]),
                retry_seconds=180,
                provider_outage=False,
                failures=failures,
            )
        if busy_routes and transport_attempts == 0 and validation_failures == 0:
            raise GatewayExhausted(
                "Черга AI тимчасово заповнена; спробу не надіслано. " + " | ".join(failures[-6:]),
                retry_seconds=30,
                provider_outage=False,
                congested=True,
                failures=failures,
            )
        retry = self._outage_retry_seconds(route_slots, configured)
        if retry > 180:
            event("ai", "all eligible routes cooling 2431", purpose=purpose,
                  retry_seconds=retry, configured_providers=sorted(configured))
        raise GatewayExhausted(
            "Тимчасово немає придатного AI-маршруту. " + " | ".join(failures[-6:]),
            retry_seconds=retry,
            provider_outage=True,
            failures=failures,
        )

    def _probe_provider(self, provider: str, cfg, *, force_configured: bool = False) -> ProviderHealth:
        if force_configured and provider == "openrouter":
            configured = bool(str(getattr(cfg, "openrouter_api_key", "") or "").strip())
        elif force_configured and provider == "codex":
            try:
                configured = bool(inspect_codex().installed)
            except Exception:
                configured = True
        else:
            configured = self._configured(provider, cfg)
        if not configured:
            event("ai", "manual AI provider test skipped (not configured)", provider=provider)
            return self._refresh_provider_summary(provider, cfg)
        event("ai", "manual AI provider probe started", provider=provider,
              models_to_try=len(self._provider_slots(provider, cfg)))
        if provider == "openrouter":
            budget_ok, _detail = self._openrouter_budget_status(cfg)
            if not budget_ok:
                self._mark_openrouter_budget_block(cfg)
                return self._refresh_provider_summary(provider, cfg)

        # Probes intentionally ignore stale model cooldowns. An upgrade/restart is a
        # legitimate opportunity to prove a token/network/model recovered and clear
        # yesterday's state immediately.
        for slot in self._provider_slots(provider, cfg):
            known = self._model_health_map().get((provider, slot.model))
            detail = str(getattr(known, "detail", "") or "").casefold()
            if (known and known.state == ProviderState.MODEL_UNSUPPORTED
                    and ("http 410" in detail or "end of life" in detail)):
                event("ai", "retired model probe skipped 2363", provider=provider,
                      model=slot.model, status_unchanged=True)
                continue
            started = time.monotonic()
            lock = self._provider_call_lock(provider)
            # Manual diagnostics must never wait ahead of editor requests.
            # Nonblocking probes can only use spare provider capacity.
            if not lock.acquire(blocking=False):
                event("ai", "health probe deferred: work capacity reserved",
                      provider=provider, model=slot.model,
                      status_unchanged=True)
                continue
            try:
                try:
                    text, runtime_model, _label, input_tokens, output_tokens, total_tokens = self._call_slot(
                        slot,
                        cfg,
                        "Reply with OK only.",
                        max_output_tokens=48 if provider == "local" else (1024 if provider in {"groq", "cloudflare"} else 96),
                        timeout_seconds=90 if provider == "local" else (35 if provider in {"groq", "cloudflare"} else 20),
                        json_mode=False,
                        **({"exact_model": True} if provider in {"groq", "cloudflare"} else {}),
                    )
                    actual_cost = self._consume_last_actual_cost()
                    self.store.record_ai_usage(
                        provider=provider, model=runtime_model, purpose="health_probe",
                        input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=total_tokens,
                        estimated_openrouter_usd=_openrouter_reference_cost(runtime_model, input_tokens, output_tokens),
                        actual_openrouter_usd=actual_cost,
                    )
                finally:
                    lock.release()
                if not str(text or "").strip():
                    raise ProviderAPIError("health probe returned empty text", kind="bad_response")
                if provider in {"groq", "cloudflare"}:
                    if runtime_model != slot.model:
                        raise ProviderAPIError("health probe model identity mismatch", kind="bad_response")
                    if str(text).strip().rstrip(".").casefold() != "ok":
                        raise ProviderAPIError("health probe expected OK, got non-matching final content", kind="bad_response")
                self._mark_probe_success(provider, slot.model, runtime_model)
                event(
                    "ai", "model health probe success", provider=provider, model=runtime_model,
                    elapsed=round(time.monotonic() - started, 2),
                )
                if provider in {"groq", "cloudflare"}:
                    continue  # Probe every configured model; a healthy first slot must not mask the second.
                return self._refresh_provider_summary(provider, cfg)
            except Exception as exc:
                _state, scope = self._mark_probe_failure(provider, slot.model, exc)
                event(
                    "ai", "model health probe failed", provider=provider, model=slot.model, scope=scope,
                    elapsed=round(time.monotonic() - started, 2), detail=str(exc)[:700],
                )
                if scope == "provider":
                    break
                continue
        return self._refresh_provider_summary(provider, cfg)

    def probe_provider(self, provider: str, *, force_configured: bool = False) -> ProviderHealth:
        name = str(provider or "").strip().casefold()
        if name not in self.PROVIDER_ORDER:
            raise ValueError(f"Unknown AI provider: {provider}")
        return self._probe_provider(name, load_secrets(), force_configured=force_configured)
    def probe_all(self) -> list[ProviderHealth]:
        cfg = load_secrets()
        # A button click is an explicit live check, not a view of saved rows.
        check_id = datetime.now(timezone.utc).isoformat(timespec="seconds")
        event("ai", "manual AI all providers test started", check_id=check_id,
              providers=list(self.PROVIDER_ORDER))
        by_provider: dict[str, ProviderHealth] = {}
        with ThreadPoolExecutor(max_workers=len(self.PROVIDER_ORDER), thread_name_prefix="ai-probe") as pool:
            futures = {pool.submit(self._probe_provider, provider, cfg): provider for provider in self.PROVIDER_ORDER}
            for future in as_completed(futures):
                provider = futures[future]
                try:
                    by_provider[provider] = future.result()
                except Exception as exc:
                    event("ai", "provider health probe crashed", provider=provider, detail=str(exc)[:700])
                    current = self._health_map().get(provider, ProviderHealth(provider=provider))
                    current.state = ProviderState.UNKNOWN
                    current.detail = f"health probe crashed: {str(exc)[:900]}"
                    current.updated_at = now_iso()
                    self.store.set_provider_health(current)
                    by_provider[provider] = current
        results = [by_provider.get(provider) or self._refresh_provider_summary(provider, cfg)
                   for provider in self.PROVIDER_ORDER]
        event("ai", "manual AI all providers test finished", check_id=check_id,
              states={r.provider: str(r.state) for r in results},
              provider_count=len(results))
        return results
