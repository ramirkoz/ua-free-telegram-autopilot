from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from .ai_gateway import AIGateway, GatewayExhausted
from .editorial_media_preflight_237 import MediaPreflightPending
from .dedupe import DedupeEngine
from .domain import BlockedBy, Decision, Stage, ChannelMode
from .editorial import EditorialEngine
from .editorial_pipeline_24 import ManualReview24, enabled as pipeline24_enabled
from .ingest import IngestService
from .loghub import event
from .media_pipeline import processing_media_gate, source_message_video_gate
from .publisher import Publisher
from .freshness_fence_241 import source_freshness_rejection, strict_runtime_source_rejection_2367
from .storage import V2Store
from . import science_slots_2425 as slots


@dataclass(slots=True)
class ChannelRuntimeState:
    channel_id: int
    last_collect_monotonic: float = 0.0
    last_publish_monotonic: float = 0.0
    last_expire_monotonic: float = 0.0
    processed: int = 0
    published: int = 0
    errors: int = 0
    jobs_started: int = 0
    jobs_completed: int = 0
    jobs_deferred: int = 0
    jobs_rejected: int = 0
    jobs_duplicates: int = 0
    jobs_expired: int = 0
    pre_ai_duplicates: int = 0
    cluster_updates: int = 0
    ai_calls_saved: int = 0
    collect_cycles: int = 0
    last_collect_duration_seconds: float = 0.0
    last_collect_completed_at: str = ""
    collecting: bool = False
    collect_started_at: str = ""
    collector_heartbeat_at: str = ""
    collector_errors: int = 0
    last_collect_seen: int = 0
    last_collect_added: int = 0
    last_collect_known_external_id: int = 0
    last_collect_known_canonical_url: int = 0
    input_zero_add_cycles: int = 0
    last_job_activity_at: str = ""
    heartbeat_at: str = ""
    phase: str = "idle"
    phase_started_at: str = ""
    last_ready_pause_notice_monotonic: float = 0.0





def _rc111_quality_retry_limit(detail: str) -> int:
    """Maximum completed QUALITY retries after the initial processing attempt."""
    low=str(detail or "").casefold()
    if any(x in low for x in ("editorial_voice_2392", "editorial_lost_lead_2392", "creative_headline_price_missing_2388", "metric_conversion_2390", "editorial_one_of_a_kind_2390", "monitoring_event_first_2391", "monitoring_followup_context_2391", "monitoring_outage_main_facts_2391", "monitoring_casualty_count_missing_2391")):
        return 1
    if "ai додав назву/модель" in low or "editorial_placeholder_leak_2380" in low or "ai додав число" in low or "не повернув json" in low or "пошкоджений json" in low:
        return 1
    if "не повернув природний український текст" in low or "empty assistant response" in low or "reasoning but no final content" in low:
        return 1
    if "понад жорсткий ліміт" in low or "source-body qa" in low or "атрибуц" in low:
        return 1
    return 2



def _media_gate_retry_seconds(channel: ChannelConfig, reason: str) -> int:
    """Retry cadence for media gates without channel-name special cases.

    A Telegram video placeholder changes only when ingest refreshes the source.
    Re-running the same job every five minutes merely burns worker capacity, so
    VIDEO_PENDING sleeps for at least 30 minutes (or six visible poll intervals).
    A successful source refresh already requeues it immediately in storage.
    """
    if str(reason or "") == "TELEGRAM_VIDEO_PENDING":
        return max(1800, max(1, int(channel.poll_interval_minutes or 1)) * 60 * 6)
    return 300

def _ready_buffer_counts(store: V2Store, channel_id: int) -> tuple[int, int]:
    """Only genuinely sendable READY rows consume the AI-preparation buffer.

    A MEDIA/QUALITY/TELEGRAM blocked row does not become sendable just because
    its retry timestamp elapsed: the preflight must actually clear its blocker.
    No publication limits or user-specified intervals are changed here.
    """
    with store.connect() as con:
        row = con.execute(
            """SELECT COUNT(*) AS total,
                      SUM(CASE WHEN COALESCE(blocked_by,'NONE')='NONE' THEN 1 ELSE 0 END) AS usable
               FROM articles WHERE channel_id=? AND stage='READY' AND decision='PUBLISH'""",
            (int(channel_id),),
        ).fetchone()
    return int(row["total"] or 0), int(row["usable"] or 0)


def _reject_source_ineligible_ready_2330(store: V2Store, channel_id: int, *, limit: int = 4) -> int:
    """Free READY capacity from posts the current publish hard gate will veto.

    Run only on buffer pressure, not on every poll. Never call AI/Telegram or
    change intervals. Previously attempted Telegram deliveries are left for
    durable receipt reconciliation, not reinterpreted by the worker.
    """
    from .editorial import hard_editorial_reject
    channel = store.get_channel(channel_id)
    if channel is None:
        return 0
    rejected = 0
    for article in store.ready_articles(channel_id, limit=max(1, int(limit))):
        article_id = int(article["id"])
        if store.delivery_journal(article_id):
            continue
        reason = hard_editorial_reject(channel, article, str(article["final_text"] or ""))
        if not reason:
            continue
        store.reject_editorial_article(article_id, reason)
        rejected += 1
        event("editorial", "2.3.30 previously READY source vetoed before buffer wait",
              channel_id=channel_id, article_id=article_id, reason=reason,
              before_paid_ai=True, no_telegram_attempt=True)
    return rejected


class RuntimeEngine:
    """Clean V2 scheduler with one isolated preparation loop per channel."""

    def __init__(self, store: V2Store):
        self.store = store
        self.gateway = AIGateway(store)
        self.ingest = IngestService(store)
        self.dedupe = DedupeEngine(store)
        self.editorial = EditorialEngine(store, self.gateway)
        self.publisher = Publisher(store)
        self.publisher._reader_gateway_2359 = self.gateway
        self.stop_event = threading.Event()
        self.stop_event.set()  # not running until start() explicitly clears it
        self._threads: dict[int, threading.Thread] = {}
        self._collector_threads: dict[int, threading.Thread] = {}
        self._watchdog_thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self.states: dict[int, ChannelRuntimeState] = {}
        self.started_at: str = ""
        self.restart_checkpoints_260: dict[str, str] = {}

    @staticmethod
    def _touch(state: ChannelRuntimeState, phase: str | None = None) -> None:
        stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        state.heartbeat_at = stamp
        if phase is not None and phase != state.phase:
            state.phase = str(phase)
            state.phase_started_at = stamp

    @staticmethod
    def _touch_collector(state: ChannelRuntimeState) -> None:
        state.collector_heartbeat_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    @staticmethod
    def _job_activity(state: ChannelRuntimeState, kind: str) -> None:
        stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        state.last_job_activity_at = stamp
        state.heartbeat_at = stamp
        if kind == "started": state.jobs_started += 1
        elif kind == "completed": state.jobs_completed += 1
        elif kind == "deferred": state.jobs_deferred += 1
        elif kind == "rejected": state.jobs_rejected += 1
        elif kind == "duplicate": state.jobs_duplicates += 1
        elif kind == "expired": state.jobs_expired += 1

    def start(self) -> None:
        with self._lock:
            live = any(t.is_alive() for t in [*self._threads.values(), *self._collector_threads.values()])
        if live:
            event("app", "V2 runtime start ignored; already running", level=logging.WARNING)
            return
        from .editorial_pipeline_24 import activate_configured_channels
        activated = activate_configured_channels(self.store)
        event("editorial", "2.4 configured editorial profiles enabled", activated=activated)
        self.store.recover_stale_leases()
        self.stop_event.clear()
        self.started_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        # 2.3.67: a fresh start never admits the gap since the previous poll.
        self.restart_checkpoints_260 = {}
        with self.store.connect() as con:
            prior = con.execute("SELECT value FROM meta WHERE key='runtime_source_freshness_started_at'").fetchone()
            previous_started_at = str(prior[0]) if prior else ""
            con.execute("INSERT INTO meta(key,value) VALUES('runtime_source_restart_checkpoints_260','{}') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
            con.execute("INSERT INTO meta(key,value) VALUES('runtime_source_freshness_started_at',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (self.started_at,))
        from .start_fence_2367 import retire_prestart_unattempted_2367
        retired = retire_prestart_unattempted_2367(self.store, self.started_at)
        from .creative_restart_2385 import recover_creative_2385
        recovered = recover_creative_2385(self.store, self.started_at)
        from .output_recovery_2419 import recover_science
        recovered_science = recover_science(self.store, self.started_at)
        recovered_midnight = recover_science(self.store, self.started_at, midnight=True)
        event("ingest", "2425 CTRL calendar-only recovery", restored=recovered_midnight)
        event("ingest", "2419 current-day science continuation", restored=recovered_science)
        from .retry_recovery_242 import recover
        recovered_retries = recover(self.store, previous_started_at, self.started_at)
        from ..media_provenance_2414 import retry_legacy_vision_once
        recovered_media = retry_legacy_vision_once(self.store, self.started_at)
        event("media", "2414 legacy media retry advanced", count=recovered_media)
        if recovered_retries:
            event("worker", "2.4.2 confirmed retry jobs restored", channels=recovered_retries)
        event("ingest", "strict runtime start fence 2367", retired=retired, restart_gap_admission=False, creative_rolling_recovered_2385=recovered)
        # UI must never repeat Nov-9 NETWORK_DOWN as a verified Nov-11 result.
        # No API calls or paid tokens are spent by this presentation repair.
        self.gateway.mark_stale_provider_health_on_start(self.started_at)
        event("ai", "startup live AI probes skipped; health will update on real work or explicit manual test")
        for row in self.store.list_channels(enabled_only=True):
            self._start_channel(int(row["id"]))
        if not self._watchdog_thread or not self._watchdog_thread.is_alive():
            self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name="V2-Runtime-Watchdog", daemon=True)
            self._watchdog_thread.start()
        event("app", "V2 runtime started", channels=len(self._threads), collectors=len(self._collector_threads))

    def stop(self, timeout: float = 8.0) -> None:
        self.stop_event.set()
        deadline = time.monotonic() + max(0.5, float(timeout))
        threads = [*list(self._threads.values()), *list(self._collector_threads.values())]
        if self._watchdog_thread is not None:
            threads.append(self._watchdog_thread)
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(remaining)
        lingering = [thread.name for thread in threads if thread.is_alive()]
        if lingering:
            event("app", "V2 runtime stop incomplete", level=logging.ERROR, lingering_threads=lingering, timeout_seconds=float(timeout))
        else:
            event("app", "V2 runtime stopped", channels=len(self._threads), collectors=len(self._collector_threads))

    def _watchdog_loop(self) -> None:
        """Continuously restore dead per-channel workers/collectors while runtime is expected to run."""
        lease_recovery_tick = 0
        while not self.stop_event.wait(5.0):
            try:
                lease_recovery_tick += 1
                if lease_recovery_tick >= 12:
                    recovered = int(self.store.recover_stale_leases() or 0)
                    lease_recovery_tick = 0
                    if recovered:
                        event("worker", "watchdog recovered stale leases", level=logging.WARNING, recovered=recovered)
                enabled = [int(row["id"]) for row in self.store.list_channels(enabled_only=True)]
                for channel_id in enabled:
                    with self._lock:
                        worker_was_alive = bool(self._threads.get(channel_id) and self._threads[channel_id].is_alive())
                        collector_was_alive = bool(self._collector_threads.get(channel_id) and self._collector_threads[channel_id].is_alive())
                    self._start_channel(channel_id)
                    with self._lock:
                        worker_is_alive = bool(self._threads.get(channel_id) and self._threads[channel_id].is_alive())
                        collector_is_alive = bool(self._collector_threads.get(channel_id) and self._collector_threads[channel_id].is_alive())
                    if not worker_was_alive and worker_is_alive:
                        event("worker", "self-heal restarted channel worker", level=logging.WARNING, channel_id=channel_id)
                    if not collector_was_alive and collector_is_alive:
                        event("worker", "self-heal restarted channel collector", level=logging.WARNING, channel_id=channel_id)
            except Exception as exc:
                event("worker", "runtime watchdog error", level=logging.ERROR, detail=str(exc)[:1200])

    def refresh_channels(self) -> None:
        enabled = {int(row["id"]) for row in self.store.list_channels(enabled_only=True)}
        with self._lock:
            for channel_id in enabled:
                self._start_channel(channel_id)

    def _start_channel(self, channel_id: int) -> None:
        with self._lock:
            self.states[channel_id] = self.states.get(channel_id) or ChannelRuntimeState(channel_id)
            worker = self._threads.get(channel_id)
            if not worker or not worker.is_alive():
                worker = threading.Thread(target=self._channel_loop, args=(channel_id,), name=f"V2-Channel-{channel_id}", daemon=True)
                self._threads[channel_id] = worker
                worker.start()
            collector = self._collector_threads.get(channel_id)
            if not collector or not collector.is_alive():
                collector = threading.Thread(target=self._collector_loop, args=(channel_id,), name=f"V2-Collector-{channel_id}", daemon=True)
                self._collector_threads[channel_id] = collector
                collector.start()

    def _channel_loop(self, channel_id: int) -> None:
        """Processing/publishing loop. Collection is deliberately isolated in RC8."""
        state = self.states[channel_id]
        worker_id = f"channel-{channel_id}"
        while not self.stop_event.is_set():
            try:
                channel = self.store.get_channel(channel_id)
            except Exception as exc:
                state.errors += 1
                event("worker", "channel lookup error", level=logging.ERROR, channel_id=channel_id, detail=str(exc)[:1200])
                self.stop_event.wait(2.0)
                continue
            if channel is None or not channel.enabled:
                event("worker", "channel worker stopped because channel disabled/missing", channel_id=channel_id)
                return
            self._touch(state, "loop")
            try:
                self._maybe_expire_stale(channel_id, channel.max_age_hours, state)
                # Drain an already prepared post before spending another AI request.
                self._touch(state, "publish")
                state.published += self.publisher.publish_ready(channel_id, heartbeat=lambda: self._touch(state, "publish"))

                # Keep only a tiny READY buffer.  A 10-minute publication interval must
                # not allow the worker to spend AI quota preparing dozens of posts that
                # cannot be published yet.
                ready_count, ready_usable = _ready_buffer_counts(self.store, channel_id)
                if channel_id == 1 and channel.mode == ChannelMode.EDITORIAL and ready_usable:
                    ready_usable = slots.capacity(self.store, channel)
                ready_buffer = max(1, min(2, int(channel.max_posts_per_cycle or 1)))
                can_publish, publish_reason = self.publisher.can_publish_now(channel_id)
                if ready_usable >= ready_buffer and not can_publish:
                    self._touch(state, "idle")
                    # Before freezing AI preparation for 30 minutes, enforce
                    # the SAME hard publication policy on the two buffered
                    # posts. A source-proven rejected vacancy or shopping
                    # story must not occupy a slot while real news expires.
                    # Sweep at most once a minute; no publication/AI work.
                    notice_now = time.monotonic()
                    if notice_now - state.last_ready_pause_notice_monotonic >= 60.0:
                        state.last_ready_pause_notice_monotonic = notice_now
                        purged = _reject_source_ineligible_ready_2330(self.store, channel_id)
                        if purged:
                            ready_count, ready_usable = _ready_buffer_counts(self.store, channel_id)
                            if channel_id == 1 and channel.mode == ChannelMode.EDITORIAL:
                                ready_usable = slots.capacity(self.store, channel)
                        if ready_usable >= ready_buffer:
                            # 2.3.34: prune only source-proven ineligible pre-AI
                            # queued work while cadence temporarily fills READY.
                            # No AI, Telegram, TTL or interval mutation.
                            self._retire_restart_ineligible_2334(
                                channel_id, state, limit=48,
                            )
                            event(
                                "worker", "AI preparation paused by READY buffer",
                                channel_id=channel_id, ready=ready_count, ready_usable=ready_usable,
                                ready_blocked=ready_count-ready_usable, buffer=ready_buffer,
                                reason=publish_reason, min_publish_interval_minutes=int(channel.min_publish_interval_minutes),
                            )
                    if ready_usable >= ready_buffer:
                        self.stop_event.wait(1.0)
                        continue

                self._touch(state, "process")
                worked = self._process_one(channel_id, worker_id, state)
                self._touch(state, "publish")
                state.published += self.publisher.publish_ready(channel_id, heartbeat=lambda: self._touch(state, "publish"))
                self._touch(state, "idle")
                if not worked:
                    self.stop_event.wait(0.75)
            except Exception as exc:
                state.errors += 1
                event("worker", "channel loop error", level=logging.ERROR, channel_id=channel_id, detail=str(exc)[:1200])
                self.stop_event.wait(2.0)

    def _collector_loop(self, channel_id: int) -> None:
        """Independent collector so a slow 10-15 minute crawl cannot freeze processing/publish."""
        state = self.states[channel_id]
        while not self.stop_event.is_set():
            try:
                channel = self.store.get_channel(channel_id)
            except Exception as exc:
                state.collector_errors += 1
                event("worker", "collector channel lookup error", level=logging.ERROR, channel_id=channel_id, detail=str(exc)[:1200])
                self.stop_event.wait(2.0)
                continue
            if channel is None or not channel.enabled:
                event("worker", "channel collector stopped because channel disabled/missing", channel_id=channel_id)
                state.collecting = False
                return
            interval = max(30.0, float(max(1, int(channel.poll_interval_minutes))) * 60.0)
            now = time.monotonic()
            due = state.last_collect_monotonic <= 0 or now - state.last_collect_monotonic >= interval
            if not due:
                self._touch_collector(state)
                remaining = max(0.25, interval - (now - state.last_collect_monotonic))
                self.stop_event.wait(min(1.0, remaining))
                continue

            started = time.monotonic()
            # Poll interval is start-to-start, not finish-plus-interval.
            state.last_collect_monotonic = started
            state.collecting = True
            state.collect_started_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            self._touch_collector(state)
            try:
                result = self.ingest.collect_channel(channel_id, heartbeat=lambda: self._touch_collector(state))
                finished = time.monotonic()
                state.collect_cycles += 1
                state.last_collect_duration_seconds = round(max(0.0, finished - started), 2)
                state.last_collect_completed_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
                state.last_collect_seen = int(result.get("seen") or 0)
                state.last_collect_added = int(result.get("added") or 0)
                state.last_collect_known_external_id = int(result.get("known_external_id") or 0)
                state.last_collect_known_canonical_url = int(result.get("known_canonical_url") or 0)
                min_seen = max(1, int(getattr(channel, "input_starvation_min_seen", 40) or 40))
                state.input_zero_add_cycles = state.input_zero_add_cycles + 1 if state.last_collect_seen >= min_seen and state.last_collect_added == 0 else 0
                event("worker", "collection cycle", channel_id=channel_id, duration_seconds=state.last_collect_duration_seconds, input_zero_add_cycles=state.input_zero_add_cycles, **result)
            except Exception as exc:
                finished = time.monotonic()
                state.last_collect_duration_seconds = round(max(0.0, finished - started), 2)
                state.collector_errors += 1
                event("worker", "collector loop error", level=logging.ERROR, channel_id=channel_id, detail=str(exc)[:1200], duration_seconds=state.last_collect_duration_seconds)
                self.stop_event.wait(2.0)
            finally:
                state.collecting = False
                self._touch_collector(state)

    def _maybe_expire_stale(self, channel_id: int, max_age_hours: int, state: ChannelRuntimeState) -> None:
        now = time.monotonic()
        if state.last_expire_monotonic > 0 and now - state.last_expire_monotonic < 60.0:
            return
        state.last_expire_monotonic = now
        reconciled = self.store.reconcile_nonpending_jobs(channel_id)
        if reconciled:
            state.last_job_activity_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            event("worker", "ghost backlog reconciled", channel_id=channel_id, count=int(reconciled))
        expired = self.store.expire_stale_jobs(channel_id, max_age_hours)
        if expired:
            state.jobs_expired += int(expired)
            state.last_job_activity_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            event("worker", "stale jobs expired", channel_id=channel_id, count=int(expired), max_age_hours=int(max_age_hours or 0))


    def _retire_restart_ineligible_2334(
        self, channel_id: int, state: ChannelRuntimeState,
        *, limit: int = 48, now: datetime | None = None,
    ) -> int:
        """Bounded, no-AI cleanup during a full publication READY buffer.

        Reuse the exact restart/freshness decision made by _process_one, including
        safe same-day queued continuity. Only untouched editorial PENDING source
        rows with QUEUED process jobs can be retired. Editorial actions and any
        delivery journal evidence are immutable vetoes. Unknown or already
        prepared publications are never replayed or rewritten.
        """
        if not self.started_at:
            return 0
        channel = self.store.get_channel(channel_id)
        if channel is None or channel.mode != ChannelMode.EDITORIAL:
            return 0
        max_age = min(24, max(1, int(channel.max_age_hours or 24)))
        with self.store.connect() as con:
            rows = con.execute(
                """SELECT a.id,a.source_id,a.source_published_at,a.discovered_at,
                          a.published_at,a.telegram_message_id,a.title,a.raw_text,a.channel_id
                   FROM articles a JOIN jobs j ON j.article_id=a.id
                   WHERE a.channel_id=? AND a.decision='PENDING'
                     AND a.stage IN ('COLLECTED','EXTRACTED')
                     AND a.blocked_by='NONE'
                     AND j.state='QUEUED' AND j.job_type='process'
                     AND NOT EXISTS (
                         SELECT 1 FROM publication_delivery_journal d
                         WHERE d.article_id=a.id
                     )
                     AND NOT EXISTS (
                         SELECT 1 FROM delivery_receipt_archive h WHERE h.article_id=a.id
                     )
                     AND NOT EXISTS (
                         SELECT 1 FROM editorial_actions ea
                         WHERE ea.article_id=a.id AND ea.action IN (
                             'approve','edit','publish_attempt','publish_now'
                         )
                     )
                   ORDER BY julianday(a.source_published_at) ASC,a.id ASC
                   LIMIT ?""",
                (int(channel_id), max(1, min(100, int(limit)))),
            ).fetchall()
        retired = 0
        reasons: dict[str, int] = {}
        for row in rows:
            if self.stop_event.is_set():
                break
            if str(row["published_at"] or "") or str(row["telegram_message_id"] or ""):
                continue
            checkpoint = self.restart_checkpoints_260.get(str(row["source_id"]), "")
            reason = strict_runtime_source_rejection_2367(
                str(row["source_published_at"] or ""), self.started_at,
                checkpoint, discovered_at=str(row["discovered_at"] or ""),
                rolling_window_hours=max_age, now=now, allow_prestart=channel_id in (1, 2),
            )
            if reason:
                detail = ("SOURCE_FRESHNESS:" + reason)[:2000]
                job_error = "SOURCE_FRESHNESS"
            else:
                # Same definitive source-only policy as _process_one. No AI
                # admission, no guess about editorial value, no lease takeover.
                from .editorial_owner_2368 import source_reason
                reason = source_reason(channel, row)
                from .newsdesk_2429 import recoverable_source_veto
                if not reason or recoverable_source_veto(channel,row,reason):
                    continue
                detail = reason[:2000]
                job_error = "EDITORIAL_HARD_REJECT"
            # Re-check every veto inside a single SQLite write transaction.
            # Unlike an unguarded two-step archive, this cannot change a row
            # concurrently approved, leased, or journalled after the read.
            with self.store.transaction() as con:
                con.execute("BEGIN IMMEDIATE")
                changed = con.execute(
                    """UPDATE articles SET stage='ARCHIVED',decision='REJECT',
                           blocked_by='QUALITY',reject_reason=?,
                           status_detail=?,last_error_code='EDITORIAL_HARD_REJECT',
                           last_error_detail=?,next_retry_at=''
                       WHERE id=? AND channel_id=? AND decision='PENDING'
                         AND source_published_at=? AND discovered_at=? AND source_id=?
                         AND title=? AND raw_text=?
                         AND stage IN ('COLLECTED','EXTRACTED')
                         AND blocked_by='NONE'
                         AND COALESCE(published_at,'')=''
                         AND COALESCE(telegram_message_id,'')=''
                         AND EXISTS (
                             SELECT 1 FROM jobs j
                             WHERE j.article_id=articles.id
                               AND j.state='QUEUED' AND j.job_type='process'
                         )
                         AND NOT EXISTS (
                             SELECT 1 FROM publication_delivery_journal d
                             WHERE d.article_id=articles.id
                         )
                         AND NOT EXISTS (
                             SELECT 1 FROM delivery_receipt_archive h WHERE h.article_id=articles.id
                         )
                         AND NOT EXISTS (
                             SELECT 1 FROM editorial_actions ea
                             WHERE ea.article_id=articles.id AND ea.action IN (
                                 'approve','edit','publish_attempt','publish_now'
                             )
                         )""",
                    (detail, detail, detail, int(row["id"]), int(channel_id),
                     str(row["source_published_at"] or ""),
                     str(row["discovered_at"] or ""), int(row["source_id"]),
                     row["title"], row["raw_text"]),
                ).rowcount
                if changed:
                    con.execute(
                        """UPDATE jobs SET state='DONE',lease_owner='',
                               lease_until='',error_code=?,
                               error_detail=?,updated_at=?
                           WHERE article_id=? AND state='QUEUED'
                             AND job_type='process'""",
                        (job_error, detail, datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"), int(row["id"])),
                    )
                con.commit()
            if changed:
                retired += 1
                reasons[reason] = reasons.get(reason, 0) + 1
                state.processed += 1
                self._job_activity(state, "rejected")
                self._job_activity(state, "completed")
        if retired:
            event("worker", "2.3.34 ineligible queued source preflight during READY hold",
                  channel_id=channel_id, retired=retired, reason_counts=reasons,
                  saved_paid_ai=True, publish_interval_unchanged=True)
        return retired

    def _process_one(self, channel_id: int, worker_id: str, state: ChannelRuntimeState) -> bool:
        job = self.store.claim_job(channel_id=channel_id, worker_id=worker_id, lease_seconds=240)
        if job is None:
            return False
        job_id = int(job["id"])
        article_id = int(job["article_id"])
        article = self.store.get_article(article_id)
        if article is None:
            self.store.cancel_job(job_id, "ARTICLE_MISSING")
            self._job_activity(state, "completed")
            return True
        self._job_activity(state, "started")
        # Existing DB rows cannot be rescued into publication by a restart.
        # Apply the source's own date before dedupe, media or any paid AI.
        if self.started_at:
            channel_for_freshness = self.store.get_channel(channel_id)
            # Cross-midnight editorial news is eligible only inside the original
            # channel's age cap. Old runs cannot replay historic source rows.
            editorial_hours = (
                min(24, max(1, int(channel_for_freshness.max_age_hours or 24)))
                if channel_for_freshness is not None
                and channel_for_freshness.mode == ChannelMode.EDITORIAL
                else 0
            )
            stale_reason = strict_runtime_source_rejection_2367(
                str(article["source_published_at"] or ""), self.started_at,
                self.restart_checkpoints_260.get(str(article["source_id"]), ""),
                discovered_at=str(article["discovered_at"] or ""),
                rolling_window_hours=editorial_hours, allow_prestart=channel_id in (1, 2),
            )
            if stale_reason == "SOURCE_PREDATES_RUNTIME_START" and channel_for_freshness is not None:
                from .retry_recovery_242 import allowed
                if allowed(self.store, channel_for_freshness, article, self.started_at):
                    stale_reason = ""
            if not stale_reason and channel_id == 1 and editorial_hours:
                ahead = slots.capacity(self.store, channel_for_freshness)
                slot = slots.next_slot(channel_for_freshness, self.store.last_published_at(1), ahead=ahead)
                if not slots.fits(channel_for_freshness, article["source_published_at"], slot):
                    stale_reason = "EXPIRES_BEFORE_OPEN_2425"
            if stale_reason:
                self.store.reject_editorial_article(article_id, "SOURCE_FRESHNESS:" + stale_reason)
                state.processed += 1
                self._job_activity(state, "rejected")
                self._job_activity(state, "completed")
                event("worker", "stale source rejected before AI", channel_id=channel_id,
                      article_id=article_id, reason=stale_reason)
                return True
        event("worker", "job start", channel_id=channel_id, article_id=article_id, job_id=job_id, attempts=int(job["attempts"] or 0))
        current = article
        try:
            canonical = str(article["canonical_source_url"] or "").strip()
            if not canonical.startswith(("http://", "https://")):
                self.store.defer_job(job_id, blocked_by=BlockedBy.SOURCE, error_code="SOURCE_MISSING", detail="Немає canonical source URL", retry_seconds=1800, count_attempt=False)
                self._job_activity(state, "deferred")
                return True

            # Owner source-only admission before dedupe, media or paid AI.
            from .editorial_owner_2368 import source_reason as owner_source_reason_2368
            cfg_2368 = self.store.get_channel(channel_id)
            reason_2368 = owner_source_reason_2368(cfg_2368, article)
            from .newsdesk_2429 import recoverable_source_veto
            if reason_2368 and not recoverable_source_veto(cfg_2368,article,reason_2368):
                self.store.reject_editorial_article(article_id, reason_2368)
                state.processed += 1
                self._job_activity(state, "rejected")
                self._job_activity(state, "completed")
                event("editorial", "owner source rejected before dedupe 2368",
                      channel_id=channel_id, article_id=article_id, reason=reason_2368)
                return True

            if str(article["stage"]) in {str(Stage.COLLECTED), str(Stage.EXTRACTED)}:
                # 2.3.53: source eligibility precedes ALL event dedupe. Without
                # this, a 303-character rejected notice can become the canonical
                # anchor that silences two 686-character reports before editorial.
                # No AI call, no Data migration, no historical replay.
                channel_for_admission = self.store.get_channel(channel_id)
                if (channel_for_admission is not None
                        and channel_for_admission.mode == ChannelMode.MONITORING):
                    from .monitoring_short_material_2352 import monitoring_short_material_reason_2352, regional_publication_floor_2355, _content_text
                    source_veto = monitoring_short_material_reason_2352(channel_for_admission, article)
                    if source_veto:
                        self.store.reject_editorial_article(article_id, source_veto)
                        state.processed += 1
                        self._job_activity(state, "rejected")
                        self._job_activity(state, "completed")
                        event("editorial", "2.3.53 source rejected before event dedupe",
                              channel_id=channel_id, article_id=article_id, reason=source_veto,
                              source_chars=len(_content_text(str(article["raw_text"] or article["title"] or ""))),
                              source_min_chars=regional_publication_floor_2355(channel_for_admission),
                              source_id=int(article["source_id"] or 0))
                        return True
                self.store.update_article(article_id, stage=str(Stage.EXTRACTED))
                duplicate = self.dedupe.evaluate(article_id)
                if duplicate.relation == "DUPLICATE":
                    self.store.finish_job(job_id)
                    state.processed += 1
                    state.pre_ai_duplicates += 1
                    state.ai_calls_saved += 1
                    if str(getattr(duplicate, "reason", "") or "").startswith("breaking-incident cluster"):
                        state.cluster_updates += 1
                    self._job_activity(state, "duplicate")
                    self._job_activity(state, "completed")
                    return True

            current = self.store.get_article(article_id)
            if current is None:
                raise RuntimeError("ARTICLE_MISSING")
            channel = self.store.get_channel(channel_id)
            if channel is None:
                raise RuntimeError("CHANNEL_MISSING")
            media_ok, media_reason = processing_media_gate(channel, current)
            if media_ok and str(current["decision"]) == str(Decision.PENDING):
                media_ok, media_reason = source_message_video_gate(current)
            if media_reason == "TELEGRAM_SOURCE_VIDEO_TOO_LARGE":
                # The bot cannot upload it on any later attempt; waiting is pointless.
                self.store.reject_editorial_article(
                    article_id, f"{media_reason}: відео джерела більше за 45 МБ, бот не може його надіслати")
                state.processed += 1
                self._job_activity(state, "rejected")
                self._job_activity(state, "completed")
                event("worker", "source video too large for bot upload, rejected before AI",
                      channel_id=channel_id, article_id=article_id, reason=media_reason)
                return True
            if not media_ok:
                retry_seconds = _media_gate_retry_seconds(channel, media_reason)
                self.store.defer_job(job_id, blocked_by=BlockedBy.MEDIA, error_code=media_reason, detail="Monitoring channel requires valid media before AI processing", retry_seconds=retry_seconds, count_attempt=False)
                self._job_activity(state, "deferred")
                event("media", "required monitoring item deferred before AI", level=logging.WARNING, channel_id=channel_id, article_id=article_id, code=media_reason, retry_seconds=retry_seconds)
                return True
            if str(current["decision"]) != str(Decision.PENDING):
                self.store.finish_job(job_id)
                self._job_activity(state, "completed")
                return True

            # MediaPreflightPending is raised by the source-owned image gate.
            # No implicit policy downgrades and no Telegram replay.
            # Route-level cost attribution is scoped to this article ONLY.
            from .ai_economics_237 import ai_article_scope
            with ai_article_scope(channel_id, article_id):
                outcome = self.editorial.process_article(
                    article_id, heartbeat=lambda: self._touch(state, "process"))
            state.processed += 1
            self.store.finish_job(job_id)
            if str(outcome.decision) == str(Decision.REJECT):
                self._job_activity(state, "rejected")
            self._job_activity(state, "completed")
            event("worker", "job complete", channel_id=channel_id, article_id=article_id, job_id=job_id, decision=str(outcome.decision))
            return True
        except ManualReview24 as exc:
            self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                error_code="MANUAL_REVIEW_24", detail=str(exc))
            self.store.finish_job(job_id)
            self._job_activity(state, "completed")
            event("worker", "editorial manual review 24", channel_id=channel_id,
                  article_id=article_id, code=str(exc))
            return True
        except MediaPreflightPending as exc:
            # This is not an AI/text failure.  Source media can reappear on a
            # later publisher page refresh; no costly writer has been called.
            if channel_id in (1,2):
                from .output_recovery_2419 import prewrite_retry
                retry = prewrite_retry(self.store,job,article_id,str(exc),exc.retry_seconds)
                if retry is None:
                    self._job_activity(state,'rejected')
                    self._job_activity(state,'completed')
                    event('media','2419 prewriter media attempts exhausted',channel_id=channel_id,article_id=article_id)
                    return True
            else:
                retry=exc.retry_seconds
                self.store.defer_job(job_id,blocked_by=BlockedBy.MEDIA, error_code='MEDIA_PREWRITE',detail=str(exc),retry_seconds=retry,count_attempt=False)
            self._job_activity(state,'deferred')
            event('worker','required editorial media deferred before paid AI',
                  channel_id=channel_id,article_id=article_id,job_id=job_id,
                  retry_seconds=retry,reason=str(exc)[:180])
            return True
        except GatewayExhausted as exc:
            # 2.3.42: a full local provider-capacity queue is not article QA.
            # Never burn QUALITY retries or reject an article without an AI call.
            from .ai_gateway import ArticleBudgetExhausted
            if isinstance(exc, ArticleBudgetExhausted) and pipeline24_enabled(channel):
                self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                    error_code="MANUAL_REVIEW_24", detail="Article budget exhausted; preserved receipts")
                self.store.finish_job(job_id)
                self._job_activity(state, "completed")
                return True
            if isinstance(exc, ArticleBudgetExhausted) or str(exc).startswith("TARGETED_REPAIR_QA:"):
                outcome = self.store.exhaust_quality_job(job_id, detail=str(exc))
                self._job_activity(state, "completed")
                if outcome == "REJECTED":
                    self._job_activity(state, "rejected")
                event("worker", "bounded article repair stopped 2360", channel_id=channel_id,
                      article_id=article_id, outcome=outcome, detail=str(exc)[:500])
                return True
            ai_wait = exc.provider_outage or getattr(exc, "congested", False)
            blocker = BlockedBy.AI if ai_wait else BlockedBy.QUALITY
            code = ("AI_CAPACITY_WAIT" if getattr(exc, "congested", False)
                    else "WAITING_AI" if exc.provider_outage else "QUALITY_RETRY")
            attempts=int(job["attempts"] or 0)
            # Keep the original targeted failure for an outage retry, rather than
            # converting it into a new full selection/writer job.
            if ai_wait and str(job["job_type"]) == "rewrite_oversize":
                from .focused_rewrite import focused_rewrite_instructions
                if focused_rewrite_instructions(current):
                    self.store.defer_job(job_id, blocked_by=BlockedBy.AI,
                        error_code=str(current["last_error_code"]), detail=str(current["last_error_detail"]),
                        retry_seconds=exc.retry_seconds, count_attempt=False)
                    self._job_activity(state, "deferred")
                    return True
            if not ai_wait and attempts >= _rc111_quality_retry_limit(str(exc)):
                outcome=self.store.exhaust_quality_job(job_id, detail=str(exc))
                self._job_activity(state, "completed")
                if outcome == "REJECTED":
                    self._job_activity(state, "rejected")
                event(
                    "worker","quality retry budget exhausted",level=logging.WARNING,
                    channel_id=channel_id,article_id=article_id,job_id=job_id,
                    attempts=attempts,outcome=outcome,detail=str(exc)[:700],
                )
                return True
            retry = exc.retry_seconds if ai_wait else min(3600, max(180, exc.retry_seconds * (1 + attempts)))
            self.store.defer_job(job_id, blocked_by=blocker, error_code=code, detail=str(exc), retry_seconds=retry, count_attempt=not ai_wait)
            self._job_activity(state, "deferred")
            event("worker", "job deferred", channel_id=channel_id, article_id=article_id, blocked_by=str(blocker), code=code, retry_seconds=retry, detail=str(exc)[:700])
            return True
        except RuntimeError as exc:
            if str(exc) == "SOURCE_MISSING":
                self.store.defer_job(job_id, blocked_by=BlockedBy.SOURCE, error_code="SOURCE_MISSING", detail=str(exc), retry_seconds=1800, count_attempt=False)
            else:
                self.store.defer_job(job_id, blocked_by=BlockedBy.QUALITY, error_code="PIPELINE_RETRY", detail=str(exc), retry_seconds=600, count_attempt=True)
            self._job_activity(state, "deferred")
            return True
        except Exception as exc:
            state.errors += 1
            attempts = int(job["attempts"] or 0)
            retry = min(3600, 180 * (2 ** min(4, attempts)))
            self.store.defer_job(job_id, blocked_by=BlockedBy.QUALITY, error_code="PIPELINE_EXCEPTION", detail=str(exc), retry_seconds=retry, count_attempt=True)
            self._job_activity(state, "deferred")
            event("worker", "job exception deferred", level=logging.ERROR, channel_id=channel_id, article_id=article_id, job_id=job_id, retry_seconds=retry, detail=str(exc)[:1000])
            return True

    def health_snapshot(self) -> dict:
        with self._lock:
            channels = {
                cid: {
                    "alive": bool(self._threads.get(cid) and self._threads[cid].is_alive()),
                    "collector_alive": bool(self._collector_threads.get(cid) and self._collector_threads[cid].is_alive()),
                    "heartbeat_at": state.heartbeat_at,
                    "collector_heartbeat_at": state.collector_heartbeat_at,
                    "processed": state.processed,
                    "published": state.published,
                    "errors": state.errors,
                    "jobs_started": state.jobs_started,
                    "jobs_completed": state.jobs_completed,
                    "jobs_deferred": state.jobs_deferred,
                    "jobs_rejected": state.jobs_rejected,
                    "jobs_duplicates": state.jobs_duplicates,
                    "jobs_expired": state.jobs_expired,
                    "pre_ai_duplicates": state.pre_ai_duplicates,
                    "cluster_updates": state.cluster_updates,
                    "ai_calls_saved": state.ai_calls_saved,
                    "last_job_activity_at": state.last_job_activity_at,
                    "collect_cycles": state.collect_cycles,
                    "last_collect_duration_seconds": state.last_collect_duration_seconds,
                    "last_collect_completed_at": state.last_collect_completed_at,
                    "collecting": state.collecting,
                    "collect_started_at": state.collect_started_at,
                    "collector_errors": state.collector_errors,
                    "last_collect_seen": state.last_collect_seen,
                    "last_collect_added": state.last_collect_added,
                    "last_collect_known_external_id": state.last_collect_known_external_id,
                    "last_collect_known_canonical_url": state.last_collect_known_canonical_url,
                    "input_zero_add_cycles": state.input_zero_add_cycles,
                    "phase": state.phase,
                    "phase_started_at": state.phase_started_at,
                }
                for cid, state in self.states.items()
            }
        providers = [
            {"provider": item.provider, "state": str(item.state), "model": item.model, "detail": item.detail, "cooldown_until": item.cooldown_until, "enabled": not (str(item.state) == "UNKNOWN" and str(item.detail or "").strip().casefold() == "вимкнено вручну")}
            for item in self.store.provider_health()
        ]
        models = [
            {
                "provider": item.provider, "model": item.model, "state": str(item.state), "detail": item.detail,
                "cooldown_until": item.cooldown_until, "success_count": item.success_count, "failure_count": item.failure_count,
            }
            for item in self.store.ai_model_health()
        ]
        live_workers = sum(1 for cid in self.states if self._threads.get(cid) and self._threads[cid].is_alive())
        live_collectors = sum(1 for cid in self.states if self._collector_threads.get(cid) and self._collector_threads[cid].is_alive())
        stop_requested = self.stop_event.is_set()
        return {
            "running": bool(live_workers or live_collectors or not stop_requested),
            "stop_requested": stop_requested,
            "live_workers": live_workers,
            "live_collectors": live_collectors,
            "started_at": self.started_at, "channels": channels, "providers": providers, "models": models,
        }
