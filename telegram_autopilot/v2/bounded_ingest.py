from __future__ import annotations

import json
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from typing import Callable

from ..database import content_hash
from ..models import CollectedArticle, Source
from . import ingest as base
from .loghub import event
from .strict_ingest import StrictIngestService, collect_strict
from .commercial_yield_237 import prioritize_commercial_sources, commercial_source_yield_rows_24h
from .commercial_diversity_257 import commercial_published_share_7d
from .commercial_fetch_effort_247 import commercial_page_fetch_limits
from .freshness_fence_241 import source_freshness_rejection, strict_runtime_source_rejection_2367
from .domain import ChannelMode
from .linked_teaser_hydration_253 import teaser_page_target, hydrate_linked_teaser


class BoundedStrictIngestService(StrictIngestService):
    """Keep one slow source from holding the whole monitoring channel hostage.

    RC52/RC53 used one aggregate 70-second channel clock after submitting every
    source behind only three workers. Queued sources were therefore marked failed
    before they even started. RC54 uses a rolling scheduler and a per-source clock.
    Finished sources are committed normally; only the source that actually exceeds
    its own deadline is cooled down and its late result is discarded.
    """

    source_timeout_seconds = 70.0
    active_source_slots = 3
    worker_headroom = 6

    def _repair_v2247_commercial_keyword_cooldowns(self, channel_id: int) -> int:
        """Undo only persisted false cooldowns caused by the 2.2.47 adapter TypeError.

        Keep real HTTP403/429/network failures and all success/failure history.
        The exact error match and channel profile make repeated calls idempotent.
        """
        with self.store.connect() as con:
            row = con.execute(
                "SELECT editorial_runtime_profile FROM channels WHERE id=?",
                (int(channel_id),),
            ).fetchone()
            if row is None or str(row["editorial_runtime_profile"]) != "commercial_editorial":
                return 0
            stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
            cur = con.execute(
                """UPDATE source_health
                   SET consecutive_failures=0, cooldown_until='',
                       last_outcome='RECOVERED_248', last_error='', updated_at=?
                   WHERE source_id IN (
                       SELECT id FROM sources WHERE channel_id=? AND enabled=1
                   )
                     AND last_outcome='ERROR'
                     AND last_error=?""",
                (stamp, int(channel_id),
                 "_collect_current() got an unexpected keyword argument 'rss_enrich_eligible'"),
            )
            repaired = int(cur.rowcount or 0)
        if repaired:
            event(
                "ingest", "recovered exact 2.2.47 commercial adapter cooldowns",
                level=30, channel_id=channel_id, sources=repaired,
                untouched_real_network_errors=True,
            )
        return repaired

    def _repair_legacy_budget_cooldowns(self, channel_id: int) -> int:
        """Clear only cooldowns created by the broken RC52/RC53 channel-wide timer."""
        stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        with self.store.connect() as con:
            cur = con.execute(
                """UPDATE source_health
                   SET consecutive_failures=0,cooldown_until='',last_outcome='RECOVERED',last_error='',updated_at=?
                   WHERE source_id IN (SELECT id FROM sources WHERE channel_id=?)
                     AND last_error LIKE 'Source collection exceeded the % channel budget; result was isolated and discarded.%'""",
                (stamp, int(channel_id)),
            )
            changed = int(cur.rowcount or 0)
        if changed:
            event("ingest", "repaired false RC52/RC53 source cooldowns", level=30, channel_id=channel_id, sources=changed)
        return changed

    def collect_channel(self, channel_id: int, heartbeat: Callable[[], None] | None = None) -> dict[str, int]:
        added = seen = errors = skipped = timed_out = known_external = known_url = sources_with_new = stale_filtered = restart_recovered = 0
        cfg = self.store.get_channel(channel_id)
        # Same bounded 24h rolling freshness already enforced by worker. Only
        # genuinely NEW source identities since last poll may cross an upgrade.
        editorial_rolling_hours = (
            min(24, max(1, int(cfg.max_age_hours or 24)))
            if cfg is not None and cfg.mode == ChannelMode.EDITORIAL else 0
        )
        with self.store.connect() as con:
            runtime_row = con.execute(
                "SELECT value FROM meta WHERE key='runtime_source_freshness_started_at'"
            ).fetchone()
        runtime_started_at = str(runtime_row[0] or "") if runtime_row else ""
        with self.store.connect() as con:
            checkpoints_row = con.execute(
                "SELECT value FROM meta WHERE key='runtime_source_restart_checkpoints_260'"
            ).fetchone()
        try:
            source_checkpoints = json.loads(str(checkpoints_row[0])) if checkpoints_row else {}
            if not isinstance(source_checkpoints, dict):
                source_checkpoints = {}
        except (ValueError, TypeError):
            source_checkpoints = {}
        # 2.2.53: at most TWO external article fetch attempts across the
        # ENTIRE channel collection cycle, even with parallel Telegram sources.
        # This count is consumed, not recycled after each finished request.
        linked_teaser_tokens = [2]
        linked_teaser_lock = Lock()
        # 2.3.1: a missing RSS item date can sometimes be recovered from the
        # exact article HTML. Limit this extra verification to two total
        # attempts per commercial cycle; admission still requires publisher
        # date, normal restart fence and fresh URL/external ID.
        rss_undated_tokens = [2]
        rss_undated_lock = Lock()
        # 2.3.4: three (instead of two) date-eligible, unseen thin commercial
        # articles may request a verified publisher page. All identity/date
        # checks and per-request network limits stay unchanged.
        commercial_fulltext_tokens = [6]
        commercial_fulltext_lock = Lock()

        def beat() -> None:
            if heartbeat is not None:
                try:
                    heartbeat()
                except Exception:
                    pass

        self._repair_v2247_commercial_keyword_cooldowns(channel_id)
        self._repair_legacy_budget_cooldowns(channel_id)

        # A source-owned override can request direct HTML even when this
        # channel normally prefers public feeds. Used for broken/stale feeds;
        # no hardcoded commercial channel or publisher names.
        page_first_source_ids: set[int] = set()
        recovered_page_caps: dict[int, int] = {}
        migrated_rss_230_ids: set[int] = set()
        sources: list[Source] = []
        for row in self.store.sources_for_channel(channel_id, enabled_only=True):
            beat()
            try:
                source_settings = json.loads(str(row["legacy_config_json"] or "{}"))
            except (ValueError, TypeError):
                source_settings = {}
            if isinstance(source_settings, dict):
                if str(row["kind"]) == "rss" and isinstance(source_settings.get("commercial_rss_rescue_230"), dict):
                    migrated_rss_230_ids.add(int(row["id"]))
                listing_262 = source_settings.get("commercial_listing_recovery_262")
                if isinstance(listing_262, dict) and (
                    listing_262.get("publisher_page_only") is True
                ):
                    try:
                        cap = int(listing_262.get("max_article_page_hydrations_per_cycle", 0))
                    except (ValueError, TypeError):
                        cap = 0
                    if 2 <= cap <= 4 and str(row["kind"]) == "page":
                        recovered_page_caps[int(row["id"])] = cap
                override = source_settings.get("commercial_sources_229")
                if isinstance(override, dict) and override.get("force_page_first") is True:
                    page_first_source_ids.add(int(row["id"]))
            source = Source(
                id=int(row["id"]), channel_id=int(row["channel_id"]), kind=str(row["kind"]),
                name=str(row["name"]), url=str(row["url"]), enabled=bool(row["enabled"]),
                initialized=bool(row["initialized"]), last_checked_at=str(row["last_checked_at"] or "") or None,
                last_error=str(row["last_error"] or "") or None, priority=int(row["priority"] or 100),
                reader_fallback_enabled=self.store.source_reader_fallback_enabled(int(row["id"])),
            )
            cooling, cooldown_until = self.store.source_cooldown_active(source.id)
            if cooling:
                skipped += 1
                event(
                    "ingest", "source cooldown skip", channel_id=channel_id, source_id=source.id,
                    source=source.name, cooldown_until=cooldown_until,
                )
                continue
            sources.append(source)

        if not sources:
            return {
                "seen": seen, "added": added, "errors": errors,
                "skipped_cooldown": skipped, "timed_out_sources": timed_out,
                "known_external_id": known_external, "known_canonical_url": known_url, "sources_with_new": sources_with_new,
            }

        # 2.2.37: commercial source queue runs high-yield, lower-latency feeds
        # sooner. Every eligible source is still collected once. Operator
        # source selection, cooldowns, editorial policy and quotas are unchanged.
        commercial_profile = str(getattr(cfg, "editorial_runtime_profile", "")) == "commercial_editorial"
        page_limits_by_source: dict[int, tuple[int, int]] = {}
        if commercial_profile:
            with self.store.connect() as con:
                health_rows = con.execute(
                    """SELECT source_id,last_added,last_duration_ms,last_outcome
                       FROM source_health
                       WHERE source_id IN (SELECT id FROM sources WHERE channel_id=?)""",
                    (int(channel_id),),
                ).fetchall()
            original_ids = [source.id for source in sources]
            # v2.2.40: recent *published* results, not just raw additions,
            # determine the mild fast-first weight. Noncommercial untouched.
            yield_rows = commercial_source_yield_rows_24h(self.store, channel_id)
            share_7d = commercial_published_share_7d(self.store, channel_id)
            sources = prioritize_commercial_sources(
                sources, health_rows, yield_rows,
                published_share_7d=share_7d["shares"],
                published_total_7d=share_7d["total_posts"],
                published_sources_7d=share_7d["source_count"],
            )
            if share_7d["total_posts"] >= 12:
                event(
                    "ingest", "commercial source diversity advisory 7d",
                    channel_id=channel_id, window_days=7,
                    published_total_7d=share_7d["total_posts"],
                    source_count=share_7d["source_count"],
                    largest_share=round(max(share_7d["shares"].values(), default=0.0), 4),
                    first_sources=[source.name for source in sources[:5]],
                    advisory_only=True, no_source_disabled=True,
                    no_post_quota=True,
                )
            page_limits_by_source = commercial_page_fetch_limits(
                sources, health_rows, yield_rows,
                page_fetch_limit=int(getattr(cfg, "page_fetch_limit", 8)),
                page_candidate_scan_limit=int(getattr(cfg, "page_candidate_scan_limit", 24)),
            )
            if page_limits_by_source:
                event(
                    "ingest", "commercial slow homepage fetch reduced",
                    channel_id=channel_id, sources=[
                        {"source_id": source.id, "name": source.name, "scan": page_limits_by_source[source.id][0],
                         "fetch": page_limits_by_source[source.id][1]}
                        for source in sources if source.id in page_limits_by_source
                    ], enabled_roster_unchanged=True, editorial_policy_unchanged=True,
                )
            if original_ids != [source.id for source in sources]:
                event(
                    "ingest", "commercial fast-first collection order",
                    channel_id=channel_id, source_count=len(sources),
                    first_sources=[source.name for source in sources[:4]],
                    unmodified_source_set=True, cooldowns_preserved=True,
                    fast_first_metric="published_source_cohort_24h_with_seven_day_concentration_advisory",
                )

        def fetch_one(source: Source) -> tuple[list[CollectedArticle], int]:
            started = time.monotonic()
            page_scan, page_fetch = page_limits_by_source.get(
                source.id,
                (int(getattr(cfg, "page_candidate_scan_limit", 24)),
                 int(getattr(cfg, "page_fetch_limit", 8))),
            )
            if commercial_profile and source.id in recovered_page_caps:
                page_fetch = min(page_fetch, recovered_page_caps[source.id])
            # Editorial sources have the original fetch path. For commercial
            # feeds, only enrich stories actually eligible AFTER runtime start;
            # source items still reach the ordinary date/dedupe pre-AI gate.
            def eligible_for_rss_enrichment(item: CollectedArticle) -> bool:
                rejection = strict_runtime_source_rejection_2367(
                    str(item.published_at or ""), runtime_started_at,
                    str(source_checkpoints.get(str(source.id), "")),
                    rolling_window_hours=editorial_rolling_hours, allow_prestart=channel_id in (1, 2), current_day_only=channel_id == 1,
                )
                if not rejection:
                    return True
                if (source.id not in migrated_rss_230_ids
                        or source.kind != "rss"
                        or rejection != "SOURCE_DATE_UNVERIFIED"):
                    return False
                # Never spend an HTTP request on an article already in Data.
                if self._existing_reason(channel_id, source.id, item.external_id, item.url):
                    return False
                from urllib.parse import urlsplit
                publisher_host = (urlsplit(source.url).hostname or "").lower().removeprefix("www.")
                article_host = (urlsplit(str(item.url or "")).hostname or "").lower().removeprefix("www.")
                if (urlsplit(str(item.url or "")).scheme != "https"
                        or not publisher_host or article_host != publisher_host):
                    return False
                with rss_undated_lock:
                    if rss_undated_tokens[0] <= 0:
                        return False
                    rss_undated_tokens[0] -= 1
                event("ingest", "2.3.1 source-owned date verification requested",
                      channel_id=channel_id, source_id=source.id,
                      source=source.name, article_url=str(item.url)[:350],
                      extra_fetch_attempt_budget=2, no_date_guess=True)
                return True

            freshness = (eligible_for_rss_enrichment
                         if commercial_profile and runtime_started_at else None)
            with base._GLOBAL_SOURCE_FETCH_LIMIT:
                kwargs = dict(
                    page_prefer_feed=bool(getattr(cfg, "page_prefer_feed", False)) and source.id not in page_first_source_ids,
                    page_candidate_scan_limit=page_scan, page_fetch_limit=page_fetch,
                )
                if freshness is not None and source.kind in {"rss", "page"}:
                    kwargs["rss_enrich_eligible"] = freshness
                if commercial_profile and source.kind == "page":
                    # Channel-scoped read-only known-URL check. Noncommercial
                    # and Telegram paths are untouched.
                    kwargs["page_url_eligible"] = lambda url: (
                        self.store.find_equivalent_article(int(channel_id), str(url)) is None
                    )
                items = collect_strict(source, **kwargs)
            if commercial_profile and source.kind in {"rss", "page"}:
                from .commercial_fulltext_233 import enrich_exact_commercial_article_233
                from .editorial_hard_floor import facts
                for item in items:
                    if (len(facts(str(item.raw_text or ""))) >= 2
                            or strict_runtime_source_rejection_2367(str(item.published_at or ""),
                                runtime_started_at, str(source_checkpoints.get(str(source.id), "")), rolling_window_hours=editorial_rolling_hours, allow_prestart=channel_id in (1, 2), current_day_only=channel_id == 1)
                            or self._existing_reason(channel_id, source.id, item.external_id, item.url)):
                        continue
                    with commercial_fulltext_lock:
                        if not commercial_fulltext_tokens[0]:
                            break
                        commercial_fulltext_tokens[0] -= 1
                    _, outcome = enrich_exact_commercial_article_233(item, source.url)
                    event("ingest", "2.3.4 exact commercial short-source article retrieval",
                          channel_id=channel_id, source_id=source.id, source=source.name,
                          article_url=item.url, status=outcome, limit_per_channel_cycle=6,
                          no_timestamp_guess=True, identity_media_unchanged=True)
            if source.kind == "telegram":
                for item in items:
                    if runtime_started_at and strict_runtime_source_rejection_2367(
                        str(item.published_at or ""), runtime_started_at,
                        str(source_checkpoints.get(str(source.id), "")),
                    ):
                        continue
                    regional_transport = False
                    if channel_id == 3 and runtime_started_at:
                        from .regional_integrity_2376 import transport_target
                        regional_transport = bool(transport_target(item))
                    if not (teaser_page_target(item, regional_transport=True) if regional_transport else teaser_page_target(item)):
                        continue
                    # Existing or duplicate post: never fetch linked pages again.
                    if self._existing_reason(
                        channel_id, source.id, item.external_id, item.url
                    ):
                        continue
                    with linked_teaser_lock:
                        if not linked_teaser_tokens[0]:
                            break
                        linked_teaser_tokens[0] -= 1
                    _, outcome = (hydrate_linked_teaser(item, regional_transport=True) if regional_transport else hydrate_linked_teaser(item))
                    event(
                        "ingest", "bounded external teaser detail hydration",
                        channel_id=channel_id, source_id=source.id,
                        article_url=item.url, status=outcome,
                        attempted_http=True, limit_per_channel_cycle=2,
                        source_identity_unchanged=True, media_unchanged=True,
                    )
                    # One fetch per exact Telegram source in this cycle.
                    break
            return items, int(max(0.0, time.monotonic() - started) * 1000)

        def commit_success(source: Source, items: list[CollectedArticle], duration_ms: int) -> None:
            nonlocal added, seen, known_external, known_url, sources_with_new, stale_filtered, restart_recovered
            seen += len(items)
            # 2.3.1: one bounded evidence record per migrated commercial feed
            # and collection cycle. Works on already downloaded items only.
            if source.id in migrated_rss_230_ids:
                from .commercial_freshness_231 import diagnose_migrated_feed_231
                evidence = diagnose_migrated_feed_231(
                    items, runtime_started_at,
                    str(source_checkpoints.get(str(source.id), "")),
                    lambda item: self._existing_reason(
                        channel_id, source.id, item.external_id, item.url
                    ),
                )
                event("ingest", "2.3.1 commercial RSS freshness audit",
                      channel_id=channel_id, source_id=source.id,
                      source=source.name, **evidence)
            source_added = 0
            owner_filtered_2368 = 0
            from .editorial_owner_2368 import source_reason
            if channel_id == 3 and source.kind == "telegram" and runtime_started_at:
                from .regional_integrity_2376 import stitch_fresh, fragment_meta, recover_component
                def eligible_2376(item):
                    return not strict_runtime_source_rejection_2367(
                        str(item.published_at or ""), runtime_started_at,
                        str(source_checkpoints.get(str(source.id), "")),
                        rolling_window_hours=editorial_rolling_hours, allow_prestart=channel_id in (1, 2), current_day_only=channel_id == 1,
                    ) and not source_reason(cfg, item)
                def known_2376(item):
                    return bool(self._existing_reason(channel_id, source.id, item.external_id, item.url))
                def lookup_2376(ids):
                    with self.store.connect() as con:
                        return con.execute("SELECT external_id,article_layout_json FROM articles WHERE channel_id=? AND source_id=? AND external_id IN (" + ",".join("?" for _ in ids) + ")", (channel_id,source.id,*ids)).fetchall()
                items = [recover_component(item, lookup_2376) if eligible_2376(item) and not known_2376(item) else item for item in items]
                items = stitch_fresh(items, eligible=eligible_2376, known=known_2376)
                from .editorial_integrity_2386 import school_batch
                items = school_batch(items, source_name=source.name, eligible=eligible_2376, known=known_2376)
                for item in items:
                    meta = fragment_meta(item)
                    if meta.get("role") == "anchor":
                        event("ingest", "regional source fragments stitched 2376", channel_id=channel_id,
                              source_id=source.id, anchor=meta["anchor"], component=meta["component"],
                              reason=meta["reason"], media_owner=meta["media_owner"])
            for item in items:
                stale_reason = strict_runtime_source_rejection_2367(
                    str(item.published_at or ""), runtime_started_at,
                    str(source_checkpoints.get(str(source.id), "")),
                    rolling_window_hours=editorial_rolling_hours, allow_prestart=channel_id in (1, 2), current_day_only=channel_id == 1,
                ) if runtime_started_at else ""
                if stale_reason:
                    stale_filtered += 1
                    continue
                # A digest is not a candidate at all; never enqueue for processing.
                if source_reason(cfg, item) == "MONITORING_NEWS_DIGEST_2368":
                    owner_filtered_2368 += 1
                    continue
                # Old/cross-source identities remain under the existing store and
                # Telegram delivery ledger. Never rescue existing pre-start rows.
                previous_reason = self._existing_reason(
                    channel_id, source.id, item.external_id, item.url
                )
                originally_prestart = bool(runtime_started_at) and (
                    source_freshness_rejection(
                        str(item.published_at or ""), runtime_started_at
                    ) == "SOURCE_PREDATES_RUNTIME_START"
                )
                if originally_prestart and previous_reason:
                    stale_filtered += 1
                    continue
                if '"source_reader"' in str(item.article_layout_json or ""):
                    event(
                        "reader", "optional source reader used",
                        channel_id=channel_id, source_id=source.id,
                        source=source.name, article_url=item.url, reader="jina",
                    )
                media_json = json.dumps(list(item.media_urls or []), ensure_ascii=False, separators=(",", ":"))
                reason = self._existing_reason(channel_id, source.id, item.external_id, item.url)
                before = bool(reason)
                if reason == "external_id": known_external += 1
                elif reason == "canonical_url": known_url += 1
                self.store.insert_collected(
                    channel_id=channel_id, source_id=source.id, external_id=item.external_id,
                    title=item.title, source_url=item.url, raw_text=item.raw_text,
                    content_hash=content_hash(item.title, item.raw_text),
                    source_published_at=str(item.published_at or ""), media_json=media_json,
                    article_layout_json=str(item.article_layout_json or "{}"),
                )
                if not before:
                    added += 1
                    source_added += 1
                    if originally_prestart:
                        restart_recovered += 1
                beat()
            if source_added:
                sources_with_new += 1
            self.store.record_source_success(source.id, duration_ms, items=len(items), added=source_added)
            with self.store.connect() as con:
                con.execute(
                    "UPDATE sources SET initialized=1,last_checked_at=?,last_error='' WHERE id=?",
                    (datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"), source.id),
                )
            event(
                "ingest", "source collected", channel_id=channel_id, source_id=source.id,
                source=source.name, items=len(items), added=source_added, duration_ms=duration_ms,
                digest_filtered_2368=owner_filtered_2368,
            )

        def commit_failure(source: Source, detail: str, duration_ms: int, *, timeout: bool = False) -> None:
            nonlocal errors, timed_out
            errors += 1
            if timeout:
                timed_out += 1
            failures, cooldown = self.store.record_source_failure(source.id, duration_ms, detail)
            with self.store.connect() as con:
                con.execute(
                    "UPDATE sources SET last_checked_at=?,last_error=? WHERE id=?",
                    (
                        datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                        detail[:1200], source.id,
                    ),
                )
            event(
                "ingest", "source collection timed out" if timeout else "source collection failed",
                level=30 if timeout else 40, channel_id=channel_id,
                source_id=source.id, source=source.name, detail=detail[:600], duration_ms=duration_ms,
                consecutive_failures=failures, cooldown_until=cooldown,
            )

        # RC54: never submit the whole channel behind three workers and then time out
        # queued futures with one channel-wide clock.  Keep only a small rolling set
        # of actually-started sources.  A timeout applies to that source alone.
        active_limit = max(1, min(int(self.active_source_slots), len(sources)))
        max_workers = max(active_limit, min(int(self.worker_headroom), len(sources)))
        pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix=f"ingest-{channel_id}")
        waiting_sources = deque(sources)
        active: dict[Future[tuple[list[CollectedArticle], int]], tuple[Source, float]] = {}
        abandoned: set[Future[tuple[list[CollectedArticle], int]]] = set()

        def submit_next() -> None:
            while waiting_sources and len(active) < active_limit:
                source = waiting_sources.popleft()
                future = pool.submit(fetch_one, source)
                active[future] = (source, time.monotonic())
                event(
                    "ingest", "source collection started", channel_id=channel_id,
                    source_id=source.id, source=source.name, active=len(active), queued=len(waiting_sources),
                )

        submit_next()
        try:
            while active:
                beat()
                now = time.monotonic()
                progressed = False

                for future in list(active):
                    if not future.done():
                        continue
                    progressed = True
                    source, started_at = active.pop(future)
                    try:
                        items, duration_ms = future.result()
                        commit_success(source, items, duration_ms)
                    except Exception as exc:
                        duration_ms = int(max(0.0, now - started_at) * 1000)
                        commit_failure(source, str(exc), duration_ms)
                    finally:
                        beat()

                # Only running/submitted active sources can time out. Sources still in
                # waiting_sources have no clock and therefore cannot be falsely failed.
                now = time.monotonic()
                for future, (source, started_at) in list(active.items()):
                    if now - started_at < max(5.0, float(self.source_timeout_seconds)):
                        continue
                    progressed = True
                    active.pop(future, None)
                    abandoned.add(future)
                    future.cancel()
                    duration_ms = int(max(0.0, now - started_at) * 1000)
                    detail = (
                        f"Source collection exceeded its {int(self.source_timeout_seconds)} s per-source timeout; "
                        "late result was isolated and discarded."
                    )
                    commit_failure(source, detail, duration_ms, timeout=True)
                    beat()

                submit_next()
                if not progressed:
                    time.sleep(0.20)

            # Futures that timed out may still be unwinding their own network deadline.
            # Their result is intentionally ignored and they never block the next source.
            for future in abandoned:
                future.cancel()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            beat()

        if restart_recovered:
            event("ingest", "restart checkpoint admitted unseen current-day sources",
                  channel_id=channel_id, admitted=restart_recovered,
                  max_gap_minutes=120, identity_dedupe_preserved=True,
                  telegram_unknown_replay=False)
        if stale_filtered:
            event("ingest", "source day/start fence skipped old items",
                  channel_id=channel_id, skipped=stale_filtered,
                  runtime_started_at=runtime_started_at)
        return {
            "seen": seen, "added": added, "errors": errors,
            "skipped_cooldown": skipped, "timed_out_sources": timed_out,
            "known_external_id": known_external, "known_canonical_url": known_url, "sources_with_new": sources_with_new,
            "stale_filtered": stale_filtered, "restart_checkpoint_admitted": restart_recovered,
        }


__all__ = ["BoundedStrictIngestService"]
