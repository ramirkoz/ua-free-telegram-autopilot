from __future__ import annotations

import json
import re
from datetime import datetime, time as dt_time, timedelta, timezone
from typing import Any, Callable

from ..secrets_store import load_secrets
from ..fact_guard import clean_orphan_video_cues, strip_non_actionable_article_urls, strip_monitoring_nonform_urls
from ..facebook import FacebookError, publish_page_link
from ..telegram import (
    TelegramError,
    prepare_telegram_media_list,
    send_prepared_media_only,
)
from .source_attribution import attribution_for_article
from .domain import BlockedBy, ChannelMode, EditorialRuntimeProfile
from .loghub import event
from .media_pipeline import build_publication_media_bundle, media_asset_keys, media_bundle_complete, single_captioned_album_2340
from .evidence_first import video_required_by_copy
from .visual_media_dedupe import remove_visual_duplicates
from .storage import V2Store, now_iso
from .telegram_attribution import (
    build_attributed_post_text,
    send_prepared_media_group_attributed,
    send_prepared_publication_attributed,
    send_text_attributed,
)
from .urlnorm import normalize_url


def commercial_source_text_identity(title: str, raw_text: str) -> bool:
    """Fail closed on clear English title/body cross-story misbinding.

    This checks source language, not the Ukrainian generated summary. Generic
    editorial keywords are excluded; one shared distinctive title token
    is enough to avoid rejecting legitimate campaign paraphrases.
    """
    text = str(raw_text or "").strip()
    headline = str(title or "").strip()
    if len(text) < 130 or len(headline) < 12:
        return True  # Thin-input safeguards remain handled by the normal editorial gate.
    import re
    tokens = set(re.findall(r"[a-z]{4,}", headline.casefold()))
    stop = {"with", "from", "that", "this", "about", "what", "their", "really",
            "official", "news", "more", "into", "your", "they", "theyre",
            "campaign", "campaigns", "brand", "brands", "advertising",
            "launches", "launch", "latest", "story", "stories", "video",
            "new", "uses", "turns", "made", "make", "first", "after"}
    distinctive = tokens - stop
    if not distinctive or len(distinctive) == 1 and len(next(iter(distinctive))) <= 4:
        return True
    body_tokens = set(re.findall(r"[a-z]{4,}", text[:2200].casefold()))
    return bool(distinctive & body_tokens or any(
        len(word) >= 5 and any(body_word.startswith(word) or word.startswith(body_word) for body_word in body_tokens if len(body_word) >= 5)
        for word in distinctive
    ))


def strip_monitoring_system_placeholders(text: str) -> str:
    """Remove only standalone metatext promising a future system-inserted link.

    Do not strip actual addresses, attached-card descriptions or useful content.
    """
    pattern = (
        r"(?im)^\s*(?:Деталі|Подробиці|Більше інформації)\s*[—–:-]\s*"
        r"[^\n]{0,150}?\b(?:посиланням|лінком|покликанням)\b"
        r"[^\n]{0,100}?\b(?:додасть|вставить|підставить|додано буде|згенерує)\b"
        r"[^\n]{0,100}?\b(?:система|програма|бот|автопілот)\b[^\n]*$"
    )
    cleaned = re.sub(pattern, "", str(text or ""))
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _parse_time(value: str, fallback: dt_time) -> dt_time:
    try:
        hour, minute = str(value or "").split(":", 1)
        return dt_time(max(0, min(23, int(hour))), max(0, min(59, int(minute))))
    except Exception:
        return fallback


def _inside_window(start: str, end: str, now: datetime | None = None) -> bool:
    local = now or datetime.now().astimezone()
    current = local.time().replace(second=0, microsecond=0)
    a = _parse_time(start, dt_time(7, 0)); b = _parse_time(end, dt_time(0, 0))
    if a == b:
        return True
    if a < b:
        return a <= current < b
    return current >= a or current < b


def _last_gap_ok(last_iso: str, minutes: int) -> bool:
    if not last_iso:
        return True
    try:
        dt = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - dt.astimezone(timezone.utc) >= timedelta(minutes=max(0, int(minutes)))
    except Exception:
        return True



_VIDEO_TITLE_2374 = re.compile(r"(?iu)\b(?:video(?![ -]+games?\b|[ -]+gaming\b|[ -]+cards?\b)|trailer|teaser|footage|campaign film|music video|tv commercial|відео(?!ігр|гро)|відеоролик\w*|трейлер\w*|тизер\w*|рекламн\w*\s+ролик\w*)\b")
_VIDEO_BODY_2374 = re.compile(r"(?iu)\b(?:watch\s+(?:the|this|our)\s+(?:video|trailer|clip)|(?:video|trailer)\s+(?:below|above)|дивіться\s+відео|перегляньте\s+(?:відео|трейлер)|на\s+відео\s+(?:видно|показано))\b")


def _video_expected(article: Any) -> bool:
    # Title/final claims or explicit source evidence, not site navigation or
    # incidental 'video game', 'commercial', 'spot' substrings.
    from .event_memory import _v
    title, raw, final = (_v(article,k) for k in ("title","raw_text","final_text"))
    try:
        layout=json.loads(_v(article,"article_layout_json") or "{}")
    except (TypeError,ValueError):
        layout={}
    # Existing scoped extraction is positive evidence; navigation text is not.
    from ..video_links import scoped_video_links, canonical_video_url
    bound=bool(isinstance(layout,dict) and (scoped_video_links(layout) or any(
        canonical_video_url(str(u)) for u in (layout.get("video_links") or []) if isinstance(u,str))))
    from ..video_recovery_2381 import central_video_signal, source_video_evidence, original_video_source_layout
    source_url = _v(article,"canonical_source_url") or _v(article,"source_url")
    scoped = json.loads(original_video_source_layout(json.dumps(layout), source_url, title))
    return bool(bound or source_video_evidence(scoped) or central_video_signal(title, raw)
                or _VIDEO_BODY_2374.search(raw[:6000]))

def _telegram_video_recovery(article: Any) -> str:
    try:
        layout = json.loads(str(article["article_layout_json"] or "{}"))
    except Exception:
        return ""
    if not isinstance(layout, dict):
        return ""
    tg = layout.get("telegram")
    return str(tg.get("video_recovery") or "") if isinstance(tg, dict) else ""

def _web_media_provenance(article: Any) -> str:
    try:
        layout = json.loads(str(article["article_layout_json"] or "{}"))
    except Exception:
        return ""
    if not isinstance(layout, dict):
        return ""
    meta = layout.get("featured_meta")
    return str(meta.get("provenance") or "") if isinstance(meta, dict) else ""


_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|www\.)[^)]+\)", re.IGNORECASE)
_BARE_LINK_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_URL_TRAILING_PUNCT = ").,;:!?»]}"
_EMPTY_PROMO_LINE_RE = re.compile(
    r"(?iu)^\s*(?:детальніше|детали|деталі(?:/реєстрація)?|реєстрація|registration|read more|посилання|петиція)\s*[:：-]?\s*$"
)


def _strip_all_publication_links(text: str) -> str:
    """Remove clickable/bare URLs while preserving useful linked anchor text."""
    value = _MARKDOWN_LINK_RE.sub(lambda match: str(match.group(1) or "").strip(), str(text or ""))

    def strip_bare(match: re.Match[str]) -> str:
        token = str(match.group(0) or "")
        trailing = ""
        while token and token[-1] in _URL_TRAILING_PUNCT:
            trailing = token[-1] + trailing
            token = token[:-1]
        return trailing

    value = _BARE_LINK_RE.sub(strip_bare, value)
    value = re.sub(r"\(\s*\)", "", value)
    lines: list[str] = []
    for raw in value.splitlines():
        line = raw.strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if _EMPTY_PROMO_LINE_RE.fullmatch(line):
            continue
        lines.append(line)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines).strip()


def _source_urls(article: Any) -> list[str]:
    """Return canonical attribution URLs, preserving the primary source first."""
    urls: list[str] = []
    primary = normalize_url(str(article["canonical_source_url"] or article["source_url"] or "").strip())
    if primary.startswith(("http://", "https://")):
        urls.append(primary)
    try:
        layout = json.loads(str(article["article_layout_json"] or "{}"))
    except Exception:
        layout = {}
    candidates: list[Any] = []
    if isinstance(layout, dict):
        for key in ("source_urls", "sources", "evidence_sources"):
            value = layout.get(key)
            if isinstance(value, list):
                candidates.extend(value)
        tg = layout.get("telegram")
        if isinstance(tg, dict):
            value = tg.get("source_urls")
            if isinstance(value, list):
                candidates.extend(value)
    for item in candidates:
        value = (item.get("url") or item.get("source_url")) if isinstance(item, dict) else item
        url = normalize_url(str(value or "").strip())
        if url.startswith(("http://", "https://")) and url not in urls:
            urls.append(url)
    return urls[:8]


def _telegram_post_url(chat_id: str, message_id: str) -> str:
    target = str(chat_id or "").strip()
    mid = str(message_id or "").strip()
    if not target or not mid:
        return ""
    if target.startswith("@") and len(target) > 1:
        return f"https://t.me/{target[1:]}/{mid}"
    if target.startswith("https://t.me/") or target.startswith("http://t.me/"):
        base = target.rstrip("/").split("?", 1)[0]
        return f"{base}/{mid}"
    if target.startswith("-100") and target[4:].isdigit():
        return f"https://t.me/c/{target[4:]}/{mid}"
    if target and not target.lstrip("-").isdigit() and all(ch.isalnum() or ch == "_" for ch in target):
        return f"https://t.me/{target}/{mid}"
    return ""


def _facebook_message(text: str, telegram_post_url: str) -> str:
    body = str(text or "").strip()
    link = str(telegram_post_url or "").strip()
    if not link:
        return body
    return f"{body}\n\nДжерело: {link}".strip()


class Publisher:
    def __init__(self, store: V2Store):
        self.store = store

    def _recover_missing_source_media(self, channel: Any, article: Any, source_url: str, excluded_urls: set[str], *, force_provenance=False) -> tuple[Any, Any, str]:
        """One bounded source-page media refresh, without changing story identity.

        This is a universal repair for editorial channels requiring media. Do not
        use generic web image search or replace any user-authored content.
        """
        current = build_publication_media_bundle(channel, article, excluded_urls=excluded_urls)
        if not force_provenance and (current.count or channel.policy.normalized_media_policy() != "required"):
            return article, current, "not_needed"
        if (getattr(current,"source_kind","")=="telegram" or (not force_provenance and channel.mode != ChannelMode.EDITORIAL) or not source_url.startswith(("https://", "http://"))):
            return article, current, "not_eligible"
        try:
            from ..collector import hydrate_article_page, _article_title_identity
            refreshed = hydrate_article_page(
                source_url, title=str(article["title"] or ""),
                raw_text=str(article["raw_text"] or ""), media_urls=[],
            )
            layout = json.loads(str(refreshed.article_layout_json or "{}"))
            if not isinstance(layout, dict) or (layout.get("article_identity") or {}).get("status") == "MISMATCH":
                return article, current, "identity_mismatch"
            if not _article_title_identity(str(article["title"] or ""), str(refreshed.title or "")):
                return article, current, "identity_mismatch"
            # Only verified page-owned media is retained, not RSS ads or a new
            # article's text. The existing source URL and final caption stay immutable.
            candidates = list(refreshed.media_urls or [])
            meta = layout.get("featured_meta")
            if isinstance(meta, dict) and meta.get("provenance") in {"jsonld_article_image", "verified_og", "page_hero", "verified_video_poster"}:
                # These provenances are assigned by the existing exact-page
                # extractor; never reconstruct URLs from asset keys or alt text.
                featured = str(layout.get("featured") or "")
                if featured and featured not in candidates:
                    candidates.insert(0, featured)
            if force_provenance:
                from ..media_provenance_2414 import evidence_for
                proof_trial=dict(article, article_layout_json=json.dumps(layout,ensure_ascii=False))
                from ..media import encode_media
                candidates=list(dict.fromkeys([*candidates,*(encode_media(k,u) for k,u,_ in evidence_for(proof_trial) if k=="image")]))
            if not candidates:
                return article, current, "no_source_media"
            from ..media import valid_public_media
            candidates = [value for value in candidates if valid_public_media(str(value))]
            if not candidates:
                return article, current, "invalid_source_media"
            try:
                existing_layout = json.loads(str(article["article_layout_json"] or "{}"))
            except (TypeError, ValueError):
                existing_layout = {}
            if not isinstance(existing_layout, dict):
                existing_layout = {}
            # Retain immutable delivery and recovery metadata on READY articles.
            # Import only source-owned media evidence from the refreshed page.
            for key in ("featured", "featured_meta", "featured_video", "blocks", "page_image_assets", "video_links", "video_embed_count", "gallery_detected", "article_identity", "media_diagnostics", "media_provenance_2414"):
                if key in layout:
                    existing_layout[key] = layout[key]
            existing_layout.pop("video_source_snapshot_2381", None)
            if force_provenance:
                from ..media_provenance_2414 import KEY, evidence_for, receipt, filter_bundle
                # Keep exact item-level feed evidence across HTML refresh; do
                # not carry over old page evidence or infer proof from a URL.
                feed=[p for p in evidence_for(article) if p[2] in {"RSS_ITEM_IMAGE","RSS_ITEM_VIDEO"}]
                existing_layout[KEY]=list(layout.get(KEY) or [])[:2]
                if feed:
                    existing_layout[KEY].append(receipt(source_url,str(article["title"] or ""),feed))
                trial=dict(article)
                trial.update(media_json=json.dumps(candidates[:24],ensure_ascii=False),
                             article_layout_json=json.dumps(existing_layout,ensure_ascii=False))
                checked=filter_bundle(build_publication_media_bundle(channel,trial,excluded_urls=excluded_urls),excluded_urls)
                if not checked.count or checked.media_validation_error:
                    return article,checked,"provenance_unverified"
            existing_layout["media_page_recovered"] = True
            self.store.update_article(
                int(article["id"]), media_json=json.dumps(candidates[:24], ensure_ascii=False),
                article_layout_json=json.dumps(existing_layout, ensure_ascii=False),
            )
            updated = self.store.get_article(int(article["id"]))
            if updated is None:
                return article, current, "storage_missing"
            recovered = checked if force_provenance else build_publication_media_bundle(channel, updated, excluded_urls=excluded_urls)
            if force_provenance and hasattr(self.store,"recurrent_web_media_urls"):
                excluded = set(excluded_urls or ()) | self.store.recurrent_web_media_urls(int(article["id"]))
                recovered = filter_bundle(recovered, excluded)
                # New recurrence evidence may invalidate the selected lead after saving.
                # Rerank the same verified article once with the expanded exclusion set.
                if (not recovered.count and getattr(channel, "id", None) == 1
                        and excluded.difference(excluded_urls or ())):
                    alternative = build_publication_media_bundle(channel, updated, excluded_urls=excluded)
                    recovered = filter_bundle(alternative, excluded)
            if not recovered.count:
                return updated, recovered, "filtered_by_media_policy"
            return updated, recovered, "recovered"
        except Exception as exc:
            event("media", "source page recovery failed", level=30,
                  channel_id=int(channel.id), article_id=int(article["id"]), detail=str(exc)[:250])
            return article, current, "fetch_failed"

    def _recover_expected_video_2374(self, channel, article, source_url, bundle, excluded_urls):
        if channel.mode != ChannelMode.EDITORIAL or bundle.source_kind == "telegram" or not source_url.startswith(("https://","http://")):
            return bundle
        # A watch link is not a downloaded attachment. Rehydrate the exact article once.
        from .editorial_pipeline_24 import requires_central_video
        if any(x.kind=="video" for x in bundle.items) or not (bundle.video_link or bundle.video_links or _video_expected(article) or getattr(bundle,"central_source_video",False) or requires_central_video(self.store,channel,article)):
            return bundle
        try:
            from ..collector import hydrate_article_page, _article_title_identity
            from .event_memory import _v
            from dataclasses import replace
            refreshed=hydrate_article_page(source_url,title=_v(article,"title"),raw_text=_v(article,"raw_text"),media_urls=[])
            layout=json.loads(str(refreshed.article_layout_json or "{}"))
            if not isinstance(layout,dict) or (layout.get("article_identity") or {}).get("status")=="MISMATCH" or not _article_title_identity(_v(article,"title"),str(refreshed.title or "")):
                return bundle
            copy=dict(article)
            copy.update(article_layout_json=json.dumps(layout,ensure_ascii=False),media_json=json.dumps(refreshed.media_urls or [],ensure_ascii=False))
            from ..media_provenance_2414 import filter_bundle
            recovered=filter_bundle(build_publication_media_bundle(channel,copy,excluded_urls=excluded_urls),excluded_urls or ())
            # Only accepted source-bound video links, or actual validated video.
            # Keep original media selection unless a validated direct video exists.
            if any(x.kind=="video" for x in recovered.items) and not recovered.media_validation_error:
                if getattr(bundle,"gallery_required_2422",False):
                    from ..visual_story_2422 import gallery_incomplete
                    if gallery_incomplete(bundle,recovered.items):
                        return bundle
                event("media","2374 exact-page video recovered",article_id=int(article["id"]),mode="direct_video")
                # Do not carry forward a legacy link or photo whose original
                # provenance was not established by the refreshed article.
                return recovered
            if recovered.video_link and not recovered.media_validation_error and not getattr(bundle,"gallery_required_2422",False):
                event("media","2374 exact-page video recovered",article_id=int(article["id"]),mode="verified_link")
                return replace(recovered,video_embed_count=recovered.video_embed_count)
        except Exception as exc:
            event("media","2374 exact-page video recovery failed",level=30,article_id=int(article["id"]),detail=str(exc)[:250])
        # Dynamic recovery only for a confirmed central video and exact source.
        # Existing identity/provenance failures are never converted to approval.
        if not bundle.media_validation_error and (_video_expected(article) or getattr(bundle,"central_source_video",False) or requires_central_video(self.store,channel,article)):
            try:
                from ..browser_media_249 import discover
                from ..video_links import canonical_video_url
                from dataclasses import replace
                from .event_memory import _v
                from .media_pipeline import MediaItem
                from ..media import media_identity
                raw_layout=json.loads(str(_v(article,"article_layout_json") or "{}"))
                if (raw_layout.get("article_identity") or {}).get("status")=="MISMATCH":return bundle
                player,reason=discover(source_url,_v(article,"title"))
                event("media","249 browser player discovery",article_id=int(article["id"]),state=reason,player_found=bool(player))
                if not player or canonical_video_url(player)!=player:return bundle
                if any(media_identity('video',u)==media_identity('video',player) for u in (excluded_urls or ())):return bundle
                # Page placement proves discovery, not relevance. Only the
                # provider's independently retrieved video title may be evidence.
                from ..player_integrity_2412 import check_player
                media_title, verdict = check_player(player, _v(article,"title"))
                event("media","2412 browser player semantic gate",article_id=int(article["id"]),state=verdict)
                if verdict != "PASS": return bundle
                copy=dict(article)
                from ..media_provenance_2414 import receipt, KEY
                copy.update(article_layout_json=json.dumps({KEY:[receipt(source_url,_v(article,"title"),[("video",player,"BROWSER_EXACT_PLAYER")])],"blocks":[{"type":"media","kind":"iframe","url":player,"alt":media_title,"position":0.1,"index":1,"video_provenance":"article_iframe"}],"video_links":[player],"video_embed_count":1}),media_json="[]")
                recovered=build_publication_media_bundle(channel,copy,excluded_urls=excluded_urls)
                if not recovered.media_validation_error and recovered.items==(MediaItem('video',player),):
                    event("media","249 exact-page browser player recovered",article_id=int(article["id"]),mode="playwright")
                    if getattr(bundle,"gallery_required_2422",False):
                        if bundle.count>=10:return bundle
                        # Browser exact-player proof joins original independently
                        # validated gallery evidence, not an unproven poster.
                        return replace(bundle,items=recovered.items+bundle.items,
                            provenance=tuple(dict.fromkeys(bundle.provenance+recovered.provenance)),
                            declared_media_count=bundle.count+1,source_media_count=bundle.count+1,
                            central_source_video=True,video_embed_count=max(1,bundle.video_embed_count))
                    return replace(recovered,video_embed_count=1)
            except Exception as exc:
                event("media","249 browser recovery failed",level=30,article_id=int(article["id"]),detail=type(exc).__name__)
        return bundle

    def _central_video_backoff_2387(self, article, bundle, channel_id):
        # No new send or replay: bounded existing recovery state, not AI rewrite.
        article_id = int(article["id"])
        classification, retry_seconds, attempt = self._media_recovery_plan(article, bundle, video_expected=True)
        detail = f"Центральний відеофайл не підготовлено; посилання не замінює відео; attempt={attempt}"
        if classification == "permanent":
            self.store.archive_permanent_missing_media(article_id, detail=detail)
        else:
            self.store.publication_backoff(article_id, blocked_by=BlockedBy.MEDIA,
                error_code="CENTRAL_VIDEO_REQUIRED_2387", detail=detail,
                retry_seconds=retry_seconds, count_attempt=False)
        event("media", "central video publication blocked 2387", level=30,
              channel_id=channel_id, article_id=article_id, media_recovery=classification,
              media_recovery_attempt=attempt, retry_seconds=retry_seconds or 0)
        return "CENTRAL_VIDEO_REQUIRED_2387"

    def _gallery_backoff_2422(self, article, bundle, channel_id, code):
        article_id=int(article['id'])
        classification,retry_seconds,attempt=self._media_recovery_plan(article,bundle)
        detail=f"Неповна галерея: {code}; attempt={attempt}"
        if classification=='permanent':
            self.store.archive_permanent_missing_media(article_id,detail=detail)
        else:
            self.store.publication_backoff(article_id,blocked_by=BlockedBy.MEDIA,error_code=code,
                detail=detail,retry_seconds=retry_seconds,count_attempt=False)
        event('media','2422 essential gallery blocked',channel_id=channel_id,article_id=article_id,
            code=code,attempt=attempt,classification=classification,selected=bundle.count,
            gallery_items_found=bundle.gallery_items_found,gallery_items_kept=bundle.gallery_items_kept)
        return code

    def _media_recovery_plan(self, article: Any, bundle: Any, *, video_expected: bool = False) -> tuple[str, int | None, int]:
        """Classify missing required media as recoverable/probe/permanent."""
        article_id = int(article["id"] or 0)
        try:
            layout = json.loads(str(article["article_layout_json"] or "{}"))
        except Exception:
            layout = {}
        if not isinstance(layout, dict):
            layout = {}
        recovery = layout.get("media_recovery")
        if not isinstance(recovery, dict):
            recovery = {}
        attempts = int(recovery.get("attempts") or 0) + 1
        provenance = _web_media_provenance(article)
        source_kind = str(getattr(bundle, "source_kind", "") or "").casefold()
        source_media_count = int(getattr(bundle, "source_media_count", 0) or getattr(bundle, "declared_media_count", 0) or 0)
        strong_recoverable = bool(
            source_media_count > 0 or video_expected or source_kind == "telegram" or
            provenance in {"body", "jsonld_article_image", "og_image", "twitter_image"}
        )
        max_attempts = 4 if strong_recoverable else 2
        if attempts <= max_attempts:
            classification = "recoverable" if strong_recoverable else "probe"
            retry_seconds = min(7200, 600 * (2 ** min(3, attempts - 1)))
        else:
            classification = "permanent"
            retry_seconds = None
        # 2.2.3: remember which source assets were already tried. Re-collecting the
        # same assets must not clear this backoff (see ReadyBacklogStore).
        tried = set(str(x) for x in (recovery.get("tried_assets") or []) if str(x))
        try:
            tried |= media_asset_keys(str(article["media_json"] or "[]"))
        except (KeyError, IndexError, TypeError):
            pass
        recovery.update({
            "tried_assets": sorted(tried)[:64],
            "attempts": attempts,
            "classification": classification,
            "last_attempt_at": now_iso(),
            "source_media_count": source_media_count,
            "provenance": provenance,
            "video_expected": bool(video_expected),
            "next_retry_seconds": retry_seconds or 0,
        })
        layout["media_recovery"] = recovery
        self.store.update_article(article_id, article_layout_json=json.dumps(layout, ensure_ascii=False, separators=(",", ":")))
        return classification, retry_seconds, attempts

    def _queue_facebook_after_telegram(self, article_id: int, channel: Any, message_id: str) -> None:
        page_ids = [str(x).strip() for x in (getattr(channel, "facebook_page_ids", []) or []) if str(x).strip()]
        if not page_ids:
            return
        telegram_url = _telegram_post_url(str(channel.telegram_chat_id or ""), str(message_id or ""))
        if not telegram_url:
            event(
                "facebook", "facebook repost skipped: telegram public link unavailable", level=30,
                channel_id=int(channel.id), article_id=int(article_id), telegram_chat_id=str(channel.telegram_chat_id or ""),
            )
            return
        try:
            queued = self.store.queue_facebook_reposts(
                article_id, int(channel.id), page_ids, telegram_message_id=str(message_id), telegram_post_url=telegram_url,
            )
            event(
                "facebook", "facebook reposts queued", channel_id=int(channel.id), article_id=int(article_id),
                pages=queued, telegram_post_url=telegram_url,
            )
            self.publish_pending_facebook(int(channel.id), limit=max(1, min(8, queued or 1)))
        except Exception as exc:
            event(
                "facebook", "facebook queue failed after telegram publish", level=40,
                channel_id=int(channel.id), article_id=int(article_id), detail=str(exc)[:1000],
            )

    def _mark_published(
        self, article_id: int, channel: Any, *, message_id: str, media_count: int = 0,
        message_ids: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.store.mark_published(
            article_id, message_id=str(message_id), media_count=int(media_count), message_ids=message_ids,
        )
        self._queue_facebook_after_telegram(article_id, channel, str(message_id))

    def _delivery_preflight(self, article_id: int, channel: Any) -> str:
        journal = self.store.delivery_journal(article_id)
        if not journal:
            return "CONTINUE"
        state = str(journal.get("state") or "")
        complete = bool(int(journal.get("complete") or 0))
        if state == "COMMITTED":
            row = self.store.get_article(article_id)
            return "PUBLISHED" if row is not None and str(row["stage"]) == str(Stage.PUBLISHED) else "DELIVERY_COMMITTED"
        if state == "ACKNOWLEDGED":
            message_id = str(journal.get("primary_message_id") or "")
            try:
                message_ids = json.loads(str(journal.get("message_ids_json") or "[]"))
            except Exception:
                message_ids = []
            clean_ids = [str(x) for x in message_ids if str(x).strip()] if isinstance(message_ids,list) else []
            if complete and message_id:
                self._mark_published(
                    article_id, channel, message_id=message_id, media_count=int(journal.get("media_count") or 0),
                    message_ids=clean_ids or None,
                )
                event("publish", "recovered acknowledged delivery after restart", channel_id=int(channel.id), article_id=article_id, message_id=message_id)
                return "PUBLISHED"
            if clean_ids:
                self.store.record_telegram_media_delivery(article_id, clean_ids, caption_attached=False, caption_message_id="")
                event("publish", "recovered partial media delivery journal", channel_id=int(channel.id), article_id=article_id, published_media_count=len(clean_ids))
        if state in {"SENDING", "UNKNOWN"}:
            # Do not mutate/log an already quarantined UNKNOWN delivery on every
            # publish sweep.  It may already exist in Telegram; retries are unsafe.
            row = self.store.get_article(article_id)
            if state == "UNKNOWN" and row is not None and str(row["last_error_code"] or "") in {
                "DELIVERY_OUTCOME_UNKNOWN", "TELEGRAM_OUTCOME_UNKNOWN",
            }:
                return "DELIVERY_OUTCOME_UNKNOWN"
            detail = str(journal.get("last_error") or "Delivery was in-flight when the previous process stopped; Telegram outcome is unknown.")
            self.store.fail_delivery(article_id, detail, outcome_unknown=True)
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.TELEGRAM, error_code="DELIVERY_OUTCOME_UNKNOWN", detail=detail, retry_seconds=None, count_attempt=False,
            )
            event("publish", "durable delivery outcome unknown; blind retry blocked", level=40, channel_id=int(channel.id), article_id=article_id)
            return "DELIVERY_OUTCOME_UNKNOWN"
        return "CONTINUE"

    def _delivery_sending(self, article_id: int, *, mode: str, expected_media_count: int = 0) -> None:
        self.store.mark_delivery_sending(article_id, mode=mode, expected_media_count=expected_media_count)

    def _delivery_ack(
        self, article_id: int, *, message_id: str, message_ids: list[str] | tuple[str, ...], media_count: int,
        complete: bool, mode: str, expected_media_count: int = 0,
    ) -> None:
        self.store.acknowledge_delivery(
            article_id, message_id=message_id, message_ids=message_ids, media_count=media_count, complete=complete,
            mode=mode, expected_media_count=expected_media_count,
        )

    def publish_pending_facebook(self, channel_id: int, *, limit: int = 6) -> int:
        rows = self.store.pending_facebook_reposts(channel_id, limit=max(1, int(limit)))
        if not rows:
            return 0
        try:
            secrets = load_secrets()
        except Exception as exc:
            event("facebook", "facebook secrets unavailable", level=40, channel_id=channel_id, detail=str(exc)[:800])
            return 0
        page_map = {
            str(item.get("id") or "").strip(): dict(item)
            for item in (getattr(secrets, "facebook_pages", []) or [])
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        }
        version = str(getattr(secrets, "facebook_graph_version", "v26.0") or "v26.0").strip() or "v26.0"
        published = 0
        for row in rows:
            article_id = int(row["article_id"] or 0)
            page_id = str(row["page_id"] or "").strip()
            page = page_map.get(page_id)
            if not page:
                retry_at = self.store.mark_facebook_repost_failed(
                    article_id, page_id, "Facebook Page credential відсутній у зашифрованих налаштуваннях", retryable=False,
                )
                event(
                    "facebook", "facebook page credential missing", level=30, channel_id=channel_id,
                    article_id=article_id, page_id=page_id, next_retry_at=retry_at,
                )
                continue
            token = str(page.get("access_token") or "").strip()
            page_name = str(page.get("name") or page_id).strip() or page_id
            message = _facebook_message(str(row["final_text"] or ""), str(row["telegram_post_url"] or ""))
            try:
                post_id = publish_page_link(
                    page_id, token, message=message, telegram_post_url=str(row["telegram_post_url"] or ""),
                    graph_version=version,
                )
            except FacebookError as exc:
                retry_at = self.store.mark_facebook_repost_failed(
                    article_id, page_id, str(exc), retryable=bool(exc.retryable),
                )
                event(
                    "facebook", "facebook repost failed", level=30 if exc.retryable else 40,
                    channel_id=channel_id, article_id=article_id, page_id=page_id, page_name=page_name,
                    retryable=exc.retryable, code=exc.code, next_retry_at=retry_at, detail=str(exc)[:1000],
                )
                continue
            except Exception as exc:
                retry_at = self.store.mark_facebook_repost_failed(article_id, page_id, str(exc), retryable=True)
                event(
                    "facebook", "facebook repost exception", level=40, channel_id=channel_id,
                    article_id=article_id, page_id=page_id, page_name=page_name, next_retry_at=retry_at, detail=str(exc)[:1000],
                )
                continue
            self.store.mark_facebook_repost_done(article_id, page_id, post_id)
            published += 1
            event(
                "facebook", "facebook repost published", channel_id=channel_id, article_id=article_id,
                page_id=page_id, page_name=page_name, facebook_post_id=post_id,
                telegram_post_url=str(row["telegram_post_url"] or ""),
            )
        return published

    def can_publish_now(self, channel_id: int) -> tuple[bool, str]:
        channel = self.store.get_channel(channel_id)
        if channel is None:
            return False, "CHANNEL_MISSING"
        if not channel.enabled:
            return False, "CHANNEL_DISABLED"
        if not channel.publish_24h and not _inside_window(channel.publish_start, channel.publish_end):
            return False, "OUTSIDE_WINDOW"
        # RC110: a durable human approval is editorial intent, not ordinary READY
        # inventory. Catch-up keeps the configured publication window but reduces
        # the spacing to one minute so multi-day approved backlogs drain promptly
        # without dumping a burst of posts in one loop.
        gap_minutes = 1 if bool(getattr(self, "_rc110_human_catchup", False)) else channel.min_publish_interval_minutes
        if not _last_gap_ok(self.store.last_published_at(channel_id), gap_minutes):
            return False, "MIN_INTERVAL"
        return True, "OK"

    def _telegram_failure(self, article_id: int, channel_id: int, exc: TelegramError) -> str:
        if exc.outcome_unknown:
            # Retrying an unknown outcome can duplicate a real Telegram post. Keep it
            # blocked until a human/source refresh resolves the ambiguity.
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.TELEGRAM, error_code="TELEGRAM_OUTCOME_UNKNOWN",
                detail=str(exc), retry_seconds=None,
            )
            event("publish", "telegram outcome unknown", level=40, channel_id=channel_id, article_id=article_id, detail=str(exc))
            return "TELEGRAM_OUTCOME_UNKNOWN"
        code = "TELEGRAM_RETRY" if exc.retryable else "TELEGRAM_REJECTED"
        retry_seconds = 180 if exc.retryable else None
        retry_at = self.store.publication_backoff(
            article_id, blocked_by=BlockedBy.TELEGRAM, error_code=code, detail=str(exc),
            retry_seconds=retry_seconds,
        )
        event(
            "publish", "telegram publication failed", level=40, channel_id=channel_id, article_id=article_id,
            detail=str(exc), retryable=exc.retryable, next_retry_at=retry_at,
        )
        return code

    def publish_one(self, article_id: int, heartbeat: Callable[[], None] | None = None) -> str:
        ok, reason = self.store.publication_guard(article_id)
        if not ok:
            if reason == "SOURCE_MISSING":
                self.store.block_article(article_id, blocked_by=BlockedBy.SOURCE, error_code=reason, detail="Немає canonical source URL")
            elif reason == "SOURCE_BINDING_MISMATCH":
                row = self.store.get_article(article_id)
                self.store.block_article(
                    article_id, blocked_by=BlockedBy.SOURCE, error_code=reason,
                    detail="Source URL/content identity changed after READY; publication blocked to prevent wrong-source attribution.",
                )
                event(
                    "publish", "source binding mismatch blocked publication", level=40,
                    channel_id=int(row["channel_id"] if row else 0), article_id=article_id,
                    source_id=int(row["source_id"] if row else 0),
                    source_url=str(row["source_url"] if row else ""),
                    canonical_source_url=str(row["canonical_source_url"] if row else ""),
                )
            elif reason == "TEXT_MISSING":
                self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY, error_code=reason, detail="Порожній final_text")
            elif reason.startswith("ALREADY_PUBLISHED:"):
                try: duplicate_of = int(reason.split(":", 1)[1])
                except Exception: duplicate_of = 0
                if duplicate_of > 0:
                    row = self.store.get_article(article_id)
                    self.store.mark_duplicate(article_id, duplicate_of, f"Already published normalized URL as article #{duplicate_of}")
                    event("publish", "duplicate publication blocked", level=30, channel_id=int(row["channel_id"] if row else 0), article_id=article_id, duplicate_of=duplicate_of)
                return "DUPLICATE_PUBLISHED"
            return reason

        article = self.store.get_article(article_id)
        if article is None:
            raise KeyError(article_id)
        channel_id = int(article["channel_id"])
        channel = self.store.get_channel(channel_id)
        if channel is None:
            raise ValueError("CHANNEL_MISSING")
        delivery_preflight = self._delivery_preflight(article_id, channel)
        if delivery_preflight != "CONTINUE":
            return delivery_preflight
        # Final LIVE barrier for all channels, including historical READY rows
        # carried over in Data during a Windows Portable upgrade. Never use
        # discovered_at as a substitute for the publisher's source timestamp.
        with self.store.connect() as con:
            fence_rows = con.execute(
                "SELECT key,value FROM meta WHERE key IN "
                "('runtime_source_freshness_started_at','runtime_source_restart_checkpoints_260')"
            ).fetchall()
        fence_meta = {str(row["key"]): str(row["value"] or "") for row in fence_rows}
        started_at = fence_meta.get("runtime_source_freshness_started_at", "")
        if started_at:
            from .freshness_fence_241 import strict_runtime_source_rejection_2367
            try:
                checkpoints = json.loads(fence_meta.get("runtime_source_restart_checkpoints_260", "{}"))
                if not isinstance(checkpoints, dict):
                    checkpoints = {}
            except (TypeError, ValueError):
                checkpoints = {}
            # Editorial-only rolling window mirrors ingest + worker.
            # Never waive the checkpoint/discovery-time/replay fence.
            editorial_hours = (
                min(24, max(1, int(channel.max_age_hours or 24)))
                if channel.mode == ChannelMode.EDITORIAL else 0
            )
            stale_reason = strict_runtime_source_rejection_2367(
                str(article["source_published_at"] or ""), started_at,
                str(checkpoints.get(str(article["source_id"]), "")),
                discovered_at=str(article["discovered_at"] or ""),
                rolling_window_hours=editorial_hours, allow_prestart=channel_id in (1, 2),
            )
            if stale_reason == "SOURCE_PREDATES_RUNTIME_START":
                from .retry_recovery_242 import allowed
                if allowed(self.store, channel, article, started_at):
                    stale_reason = ""
            if stale_reason:
                self.store.reject_editorial_article(article_id, "SOURCE_FRESHNESS:" + stale_reason)
                event("publish", "stale source refused before Telegram", level=30,
                      channel_id=channel_id, article_id=article_id, reason=stale_reason)
                return "SOURCE_FRESHNESS:" + stale_reason
        from .editorial_owner_2368 import source_reason as owner_source_reason_2368
        owner_reason = owner_source_reason_2368(channel, article)
        if not owner_reason and channel.mode == ChannelMode.EDITORIAL:
            from .editorial_policy_2390 import source_completeness_reason
            owner_reason = source_completeness_reason(article)
        if owner_reason:
            self.store.reject_editorial_article(article_id, owner_reason)
            event("publish", "owner source hard stop 2368", channel_id=channel_id,
                  article_id=article_id, reason=owner_reason)
            return owner_reason
        # Strongest safety boundary: abort before any image/video preparation
        # and before every Telegram call, including old READY rows on upgrade.
        from .publication_safety import is_ai_rejection_text
        if is_ai_rejection_text(str(article["final_text"] or "")):
            self.store.reject_editorial_article(
                article_id, "AI_REJECTION_LEAK_BLOCKED: службове повідомлення AI замість публікації"
            )
            event("publish", "AI_REJECTION_LEAK_BLOCKED", level=40,
                  channel_id=channel_id, article_id=article_id, gate="before_media")
            return "AI_REJECTION_LEAK_BLOCKED"
        # Publication hard stop: linked page is NOT the RSS story. Never publish
        # another campaign's URL or media alongside this article's generated text.
        try:
            identity_layout = json.loads(str(article["article_layout_json"] or "{}"))
        except (ValueError, TypeError):
            identity_layout = {}
        identity = identity_layout.get("article_identity") if isinstance(identity_layout, dict) else None
        if isinstance(identity, dict) and identity.get("status") == "MISMATCH":
            self.store.block_article(
                article_id, blocked_by=BlockedBy.SOURCE,
                error_code="ARTICLE_IDENTITY_MISMATCH",
                detail="Заголовок RSS не відповідає сторінці за URL; публікацію заблоковано.",
            )
            event("publish", "article identity mismatch blocked", level=40,
                  channel_id=channel_id, article_id=article_id,
                  rss_title=str(identity.get("rss_title") or "")[:200],
                  page_title=str(identity.get("page_title") or "")[:200],
                  source_url=str(identity.get("original_url") or "")[:350])
            return "ARTICLE_IDENTITY_MISMATCH"
        if (
            channel.mode != ChannelMode.MONITORING
            and str(getattr(channel, "editorial_runtime_profile", "")).casefold().find("commercial") >= 0
            and not commercial_source_text_identity(
                str(article["title"] or ""), str(article["raw_text"] or "")
            )
        ):
            self.store.block_article(
                article_id, blocked_by=BlockedBy.SOURCE,
                error_code="SOURCE_TEXT_IDENTITY_MISMATCH",
                detail="Зміст вебстатті не відповідає її заголовку; публікацію заблоковано.",
            )
            event("publish", "cross-story source text blocked", level=40,
                  channel_id=channel_id, article_id=article_id,
                  article_title=str(article["title"] or "")[:250],
                  source_url=str(article["source_url"] or "")[:350])
            return "SOURCE_TEXT_IDENTITY_MISMATCH"
        if channel_id == 2 and __import__("telegram_autopilot.v2.commercial_freshness", fromlist=["source_is_stale"]).source_is_stale(article["source_published_at"]):
            self.store.reject_editorial_article(article_id, "COMMERCIAL_SOURCE_TOO_OLD")
            return "COMMERCIAL_SOURCE_TOO_OLD"
        if channel_id == 2:
            from .commercial_campaign_guard import prior_published_campaign
            previous_campaign = prior_published_campaign(self.store, channel_id, article_id, article)
            if previous_campaign:
                self.store.mark_duplicate(article_id, previous_campaign, "COMMERCIAL_CAMPAIGN_ALREADY_PUBLISHED")
                return "DUPLICATE_PUBLISHED"
        current_text = str(article["final_text"] or "").strip()
        from .editorial_pipeline_24 import carryover as carryover24
        legacy_carryover24 = carryover24(self.store, channel, article, current_text)
        strip_body_links = self.store.source_strip_body_links(int(article["source_id"]))
        if strip_body_links:
            sanitized = _strip_all_publication_links(current_text)
            if sanitized != current_text:
                current_text = sanitized
                self.store.update_article(article_id, final_text=current_text)
                article = self.store.get_article(article_id) or article
                event(
                    "publish", "source setting removed URLs from article body",
                    channel_id=channel_id, article_id=article_id, source_id=int(article["source_id"]),
                )
        if channel.mode == ChannelMode.MONITORING:
            sanitized = strip_monitoring_system_placeholders(current_text)
            sanitized = strip_non_actionable_article_urls(article, sanitized)
            sanitized = strip_monitoring_nonform_urls(article, sanitized)
            if sanitized != current_text:
                current_text = sanitized
                self.store.update_article(article_id, final_text=current_text)
                article = self.store.get_article(article_id) or article
                event(
                    "publish", "removed non-actionable source/media URL from body",
                    channel_id=channel_id, article_id=article_id,
                )
        # Only a terminal wholly empty attribute may be removed. The remaining
        # text must still pass all existing source, quality and delivery gates.
        from .editorial_integrity_2380 import remove_empty_attribute_tail, placeholder_issue
        # Old READY cannot be silently edited under a human override: block
        # placeholders rather than bypass the full validation below.
        if placeholder_issue(current_text):
            cleaned_2380 = remove_empty_attribute_tail(current_text)
            if cleaned_2380 != current_text and not getattr(self, "_rc102_human_approved", False):
                current_text = cleaned_2380
                self.store.update_article(article_id, final_text=current_text)
                article = self.store.get_article(article_id) or article
                event("publish", "2380 removed empty terminal attribute", channel_id=channel_id, article_id=article_id)
        # Telegram Bot API is plain text (with attribution entities, not Markdown).
        # Normalize paired inline *journal names* / **emphasis** before both
        # single-text sends and captioned photo/album sends. Literal operators
        # and unbalanced/escaped stars are preserved.
        from .publication_markup_2347 import normalize_plaintext_markup_2347
        formatted = normalize_plaintext_markup_2347(current_text)
        if channel.mode == ChannelMode.EDITORIAL and channel_id in (1, 2) and not getattr(self, "_rc102_human_approved", False):
            from .editorial_policy_2388 import clean_popular_copy
            formatted = clean_popular_copy(formatted)
            from .editorial_policy_2390 import repair_copy
            from .metric_2390 import normalize
            formatted = normalize(article, repair_copy(article, formatted))
        if channel.mode == ChannelMode.MONITORING:
            formatted = clean_orphan_video_cues(formatted)
        if formatted != current_text:
            current_text = formatted
            self.store.update_article(article_id, final_text=current_text)
            article = self.store.get_article(article_id) or article
            event("publish", "normalized plain-text formatting and orphan video cues",
                  channel_id=channel_id, article_id=article_id)
        from .editorial_pipeline_24 import acceptance as acceptance24, enabled as pipeline24_enabled
        pipeline24 = pipeline24_enabled(channel) and not legacy_carryover24
        from .editorial_policy_244 import voice_issue, regional_reason
        from .editorial_policy_245 import copy_issue
        from .editorial_owner_2368 import role as owner_role
        role244=owner_role(channel)
        from .editorial_policy_2415 import source_reason as creative_reason_2415
        if reason2415:=creative_reason_2415(role244,article,current_text):
            self.store.reject_editorial_article(article_id,reason2415)
            event('editorial','2415 creative owner rejection',channel_id=channel_id,article_id=article_id,reason=reason2415)
            return reason2415
        if role244=='regional' and (reason244:=regional_reason(article,current_text)):
            self.store.reject_editorial_article(article_id,reason244)
            return reason244
        if role244 and (reason244:=(voice_issue(current_text) or copy_issue(article,current_text))):
            self.store.block_article(article_id,blocked_by=BlockedBy.QUALITY,error_code="READY_POLICY_244",detail=reason244)
            return "QUALITY_BLOCKED"
        if pipeline24_enabled(channel) and (legacy_carryover24 or acceptance24(self.store,channel,article,current_text)):
            from .editorial_pipeline_24 import revalidate_ready_244, ManualReview24
            from .ai_gateway import AIGateway, GatewayExhausted, ArticleBudgetExhausted
            from .ai_economics_237 import ai_article_scope
            if not hasattr(self,"_reader_gateway_2359"):
                self._reader_gateway_2359=AIGateway(self.store)
            try:
                with ai_article_scope(channel_id,article_id):
                    reason244=revalidate_ready_244(self.store,self._reader_gateway_2359,channel,article,current_text)
            except (GatewayExhausted,ArticleBudgetExhausted,ManualReview24,ValueError) as exc:
                reason244="READY_POLICY_244: "+str(exc)
            if reason244 and role244=='science' and reason244.startswith('SCIENCE_'):
                self.store.reject_editorial_article(article_id,reason244)
                event('editorial','2420 CTRL READY topic rejected',channel_id=channel_id,article_id=article_id,reason=reason244)
                return reason244
            if reason244 and role244=='creative' and reason244.startswith('CREATIVE_'):
                self.store.reject_editorial_article(article_id,reason244)
                event('editorial','2415 creative READY rejected',channel_id=channel_id,article_id=article_id,reason=reason244)
                return reason244
            if reason244:
                self.store.block_article(article_id,blocked_by=BlockedBy.QUALITY,error_code="READY_POLICY_244",detail=reason244)
                return "QUALITY_BLOCKED"
            if legacy_carryover24 and acceptance24(self.store,channel,article,current_text):
                pipeline24=True
        if pipeline24 and not acceptance24(self.store, channel, article, current_text):
            self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                error_code="MANUAL_REVIEW_24", detail="New pipeline acceptance missing or stale")
            return "QUALITY_BLOCKED"
        def quality_rewrite(*args, **kwargs):
            if pipeline24 or legacy_carryover24:
                self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                    error_code="MANUAL_REVIEW_24", detail=str(kwargs.get("error_code", "PREPUBLISH_QA")))
                return "QUALITY_BLOCKED"
            return self.store.requeue_quality_rewrite(*args, **kwargs)
        # Study reviews must contain a measured result, not only details
        # about sample size and experiment duration. Re-check old READY at
        # publication to prevent stale drafts from bypassing the writer gate.
        if channel.mode == ChannelMode.EDITORIAL:
            from .study_result_completeness_2347 import study_results_missing_2347
            missing_result = study_results_missing_2347(article, current_text)
            if missing_result:
                outcome = quality_rewrite(
                    article_id, error_code=missing_result.split(":", 1)[0],
                    detail=missing_result, max_attempts=3,
                )
                event("publish", "methods-only study result blocked",
                      level=30, channel_id=channel_id, article_id=article_id,
                      reason=missing_result, outcome=outcome)
                return outcome
        # 2.3.28: prevent truncated READY copy (e.g. #1854 ended
        # after "за інших умов:") from reaching Telegram as a valid caption.
        from .terminal_text_guard_228 import incomplete_terminal_text_228
        terminal_error = incomplete_terminal_text_228(current_text)
        if terminal_error:
            outcome = quality_rewrite(
                article_id, error_code=terminal_error,
                detail="Публікація обривається всередині речення; виправити за першоджерелом.",
                max_attempts=3,
            )
            event("publish", "incomplete final text blocked", level=40,
                  channel_id=channel_id, article_id=article_id,
                  reason=terminal_error, outcome=outcome)
            return outcome
        # Non-retryable hard stop. A model refusal, a one-word caption or
        # an active threat must never become a public post after an AI retry.
        from .editorial import hard_editorial_reject, prepublish_quality_issues
        from .source_gap_2373 import missing_local_context, issue as source_gap_issue
        from .residual_2373 import expired_outage_schedule, incompatible_unit_issue
        from . import editorial_pipeline_24 as pipeline24
        from .newsdesk_2427 import issue as desk_issue
        desk_stop = desk_issue(pipeline24.lane(channel), article, current_text) if pipeline24.enabled(channel) else ""
        critical = desk_stop or missing_local_context(article) or expired_outage_schedule(article) or source_gap_issue(current_text) or incompatible_unit_issue(current_text) or hard_editorial_reject(channel, article, current_text)
        if critical:
            self.store.reject_editorial_article(article_id, "2.1.0 editorial hard stop: " + critical)
            event(
                "publish", "editorial hard stop", level=30, channel_id=channel_id,
                article_id=article_id, reason=critical,
            )
            return critical
        # A source-owned correction of an already committed aggregate is a
        # compact update, never a replay of the whole earlier report.
        verified_update_2389 = False
        if channel_id == 3 and channel.mode == ChannelMode.MONITORING:
            from .editorial_policy_2389 import recent_correction, recent_correction_duplicate
            if repeat := recent_correction_duplicate(self.store, article):
                self.store.mark_duplicate(article_id, repeat, "MONITORING_COMMITTED_CORRECTION_DUPLICATE_2389")
                return "DUPLICATE_PUBLISHED"
            update = recent_correction(self.store, article)
            if update:
                from .source_fact_integrity import non_overridable_quality_issues
                issues = (*prepublish_quality_issues(channel, article, update),
                          *non_overridable_quality_issues(channel, article, update))
                if not issues:
                    if update != current_text:
                        current_text = update
                        self.store.update_article(article_id, final_text=update)
                        article = self.store.get_article(article_id) or article
                    verified_update_2389 = True
                    if pipeline24:
                        from .editorial_pipeline_24 import put_receipt, key
                        put_receipt(self.store,article_id,'accepted',key(channel,article,'accepted',update),{'reason':'verified deterministic committed correction'})
                    event("editorial", "verified aggregate correction at delivery 2389",
                          channel_id=channel_id, article_id=article_id)
        # 2.3.40: cross-source science milestone duplicate at the final
        # COMMITTED boundary. READY/UNKNOWN are not proof of Telegram delivery.
        if channel.mode == ChannelMode.EDITORIAL:
            from .editorial_live_2340 import same_science_milestone_without_new_facts
            with self.store.connect() as con:
                earlier = con.execute(
                    """SELECT a.title,a.source_id,a.id FROM articles a
                       WHERE a.channel_id=? AND a.id<>? AND a.stage='PUBLISHED'
                         AND datetime(a.published_at)>=datetime('now','-6 hours')
                         AND (EXISTS(SELECT 1 FROM publication_delivery_journal j
                                     WHERE j.article_id=a.id AND j.state='COMMITTED')
                              OR EXISTS(SELECT 1 FROM delivery_receipt_archive h
                                         WHERE h.article_id=a.id AND h.state='COMMITTED'))
                       ORDER BY datetime(a.published_at) DESC LIMIT 100""",
                    (channel_id, article_id),
                ).fetchall()
            for earlier_row in earlier:
                if (str(earlier_row['source_id']) != str(article['source_id']) and
                        same_science_milestone_without_new_facts(article, earlier_row)):
                    self.store.mark_duplicate(article_id, int(earlier_row['id']),
                                              'Same science milestone already COMMITTED')
                    event('publish', 'science milestone duplicate blocked', channel_id=channel_id,
                          article_id=article_id, duplicate_of=int(earlier_row['id']))
                    return 'DUPLICATE_PUBLISHED'

        # 2.3.39: cross-source paraphrases of an already COMMITTED local
        # event must not be republished. This source-only check does not
        # equate topic similarity with event identity, and allows updates.
        if channel.mode == ChannelMode.MONITORING:
            from .editorial_live_2339 import recent_committed_source_duplicate
            committed_duplicate = recent_committed_source_duplicate(
                self.store, channel_id, article_id, article,
                window_hours=int(channel.published_dedupe_window_hours),
            )
            if committed_duplicate:
                self.store.mark_duplicate(
                    article_id, committed_duplicate,
                    f"Confirmed same-source-facts event already published #{committed_duplicate}",
                )
                event("publish", "committed cross-source same-event duplicate blocked",
                      channel_id=channel_id, article_id=article_id,
                      duplicate_of=committed_duplicate)
                return "DUPLICATE_PUBLISHED"
        # LIVE 58853/58855: short newsroom summaries of the same reported
        # local strike must not both appear as independent channel posts.
        # Compare only previously committed posts from this exact monitoring
        # channel, within a short window, before any Telegram API call.
        if channel.mode == ChannelMode.MONITORING:
            from .incident_guard import recent_community_incident_duplicate
            incident_duplicate = recent_community_incident_duplicate(
                self.store, channel_id, article_id, article
            )
            if incident_duplicate:
                self.store.mark_duplicate(
                    article_id, incident_duplicate,
                    f"Previously published matching local incident #{incident_duplicate}",
                )
                event("publish", "monitoring incident duplicate blocked",
                      channel_id=channel_id, article_id=article_id,
                      duplicate_of=incident_duplicate)
                return "DUPLICATE_PUBLISHED"
        if channel.mode == ChannelMode.MONITORING:
            from .editorial_integrity_2382 import recent_update_duplicate
            repeat = recent_update_duplicate(self.store, channel_id, article_id, article)
            if repeat:
                self.store.mark_duplicate(article_id, repeat, "MONITORING_COMMITTED_UPDATE_DUPLICATE_2382")
                event("publish", "2382 repeated confirmed update blocked", channel_id=channel_id,
                      article_id=article_id, duplicate_of=repeat)
                return "DUPLICATE_PUBLISHED"
            from .editorial_integrity_2380 import recent_delivered_duplicate
            delivered_duplicate = recent_delivered_duplicate(
                self.store, channel_id, article_id, article,
                window_hours=int(channel.published_dedupe_window_hours))
            if delivered_duplicate:
                self.store.mark_duplicate(article_id, delivered_duplicate, "FINAL_DELIVERED_FACT_DUPLICATE_2380")
                event("publish", "2380 final delivered fact duplicate blocked", channel_id=channel_id,
                      article_id=article_id, duplicate_of=delivered_duplicate)
                return "DUPLICATE_PUBLISHED"
        # 2.2.26: never let a human approval (or force-publish) bypass
        # source ownership, factual certainty, casualties or source floor.
        # This is local per-publication state: no mutable global QA monkeypatch.
        from .source_fact_integrity import non_overridable_quality_issues
        hard_source_issues = non_overridable_quality_issues(channel, article, current_text)
        if hard_source_issues:
            detail = "; ".join(hard_source_issues[:6])
            outcome = quality_rewrite(
                article_id, error_code="PREPUBLISH_SOURCE_SAFETY",
                detail=detail, max_attempts=2 if "MONITORING_SOURCE_POLARITY_FLIP" in detail else 3,
            )
            event("publish", "non-overridable source safety blocked READY article",
                  level=40, channel_id=channel_id, article_id=article_id,
                  human_approved=bool(getattr(self, "_rc102_human_approved", False)),
                  outcome=outcome, detail=detail[:1200])
            return outcome
        qa_issues = (() if bool(getattr(self, "_rc102_human_approved", False))
                     else prepublish_quality_issues(channel, article, current_text))
        if qa_issues:
            detail = "; ".join(qa_issues[:6])
            outcome = quality_rewrite(
                article_id, error_code="PREPUBLISH_QA", detail=detail, max_attempts=3
            )
            event(
                "publish", "pre-publish QA blocked READY article", level=30,
                channel_id=channel_id, article_id=article_id, outcome=outcome, detail=detail[:1200],
            )
            return outcome
        schedule_ok, schedule_reason = self.can_publish_now(channel_id)
        if not schedule_ok:
            return schedule_reason

        source_urls = _source_urls(article)
        source_url = source_urls[0] if source_urls else ""
        if not source_url.startswith(("http://", "https://")):
            self.store.block_article(article_id, blocked_by=BlockedBy.SOURCE, error_code="SOURCE_MISSING", detail="Немає canonical source URL")
            return "SOURCE_MISSING"
        attribution_urls, attribution_labels = attribution_for_article(
            channel,
            article,
            source_url=source_url,
            source_urls=source_urls,
        )

        # An image reused on unrelated pages of one website is not reliable
        # article evidence. Exclude it and continue seeking story-owned art.
        recurring = (
            self.store.recurrent_web_media_urls(article_id)
            if channel.mode == ChannelMode.EDITORIAL else set()
        )
        partial=bool((self.store.telegram_delivery_state(article_id) or {}).get("media_message_ids"))
        if recurring:
            event(
                "media", "repeated site-wide media excluded",
                level=30, channel_id=channel_id, article_id=article_id,
                repeated_count=len(recurring),
            )
            bundle = build_publication_media_bundle(channel, article, excluded_urls=recurring, **({"prefer_provenance":False} if partial else {}))
        else:
            bundle = build_publication_media_bundle(channel, article, **({"prefer_provenance":False} if partial else {}))
        from ..media_provenance_2414 import filter_bundle
        filtered=filter_bundle(bundle,recurring)
        if partial and bundle.source_kind!="telegram" and filtered.items!=bundle.items:
            self.store.publication_backoff(article_id,blocked_by=BlockedBy.MEDIA,error_code="MEDIA_PROVENANCE_PARTIAL_DELIVERY",detail="Existing partial delivery requires exact media list",retry_seconds=None,count_attempt=False)
            return "MEDIA_PROVENANCE_PARTIAL_DELIVERY"
        needs_refresh=(channel.policy.normalized_media_policy()=="required" or bundle.count or bundle.video_links or bundle.video_link)
        bundle=filtered
        # A single source refresh per attempt; success means final proof survived.
        from ..visual_story_2422 import gallery_incomplete
        if not partial and bundle.source_kind!="telegram" and needs_refresh and (not bundle.count or gallery_incomplete(bundle)):
            article, bundle, recovery_outcome = self._recover_missing_source_media(channel, article, source_url, recurring,force_provenance=True)
            event("media", "source page media recovery", channel_id=channel_id,
                  article_id=article_id, outcome=recovery_outcome,
                  recovered_media_count=bundle.count,
                  media_drop_reasons=dict(getattr(bundle, "drop_reasons", ()) or ()))
        # 2.2.7: exact-source photo/album/video parity before any delivery.
        if bundle.source_kind == "telegram":
            from .telegram_media_publish_guard import enforce_source_media_parity
            verified = enforce_source_media_parity(
                self, channel, article_id, article, bundle, source_url)
            if isinstance(verified, str):
                return verified
            article, bundle = verified

        # Refresh only before delivery begins; never alter an inflight media list.
        if channel.mode == ChannelMode.EDITORIAL and not (self.store.telegram_delivery_state(article_id) or {}).get("media_message_ids"):
            bundle = self._recover_expected_video_2374(channel, article, source_url, bundle, recurring)
        bundle=filter_bundle(bundle,recurring)
        # One story, one captioned Telegram album. Cap AFTER exact original
        # media parity checks and BEFORE downloading or contacting Telegram.
        if bundle.count > 10:
            event('media', 'publication gallery capped at one captioned album',
                  channel_id=channel_id, article_id=article_id,
                  source_candidates=bundle.count, selected=10, omitted=bundle.count - 10)
            bundle = single_captioned_album_2340(bundle)

        # RC56: if the story is actually about a video, a YouTube/Vimeo embed must
        # remain reachable from the Telegram post even when Telegram receives only a
        # preview image.  Add the canonical video as a dedicated clickable footer.
        verified_videos = list(dict.fromkeys(
            [*getattr(bundle, "video_links", ()), *([bundle.video_link] if bundle.video_link else [])]
        ))
        # Scope alone must never authorize a video footer or a download.
        # This also covers stored/inherited layouts created by earlier versions.
        if bundle.source_kind != "telegram":
            from ..player_integrity_2412 import check_player
            from ..video_links import canonical_video_url
            from .editorial_core_24 import field
            approved_links = []
            checked_players = {}
            for candidate in dict.fromkeys([*verified_videos, *(x.url for x in bundle.items if x.kind == "video")]):
                player = canonical_video_url(candidate)
                if not player:
                    continue
                _, verdict = check_player(player, str(field(article, "title")))
                checked_players[player] = verdict
                event("media", "2412 external player evidence gate", channel_id=channel_id,
                      article_id=article_id, state=verdict)
                if verdict == "PASS" and candidate in verified_videos:
                    approved_links.append(candidate)
            for item in bundle.items:
                if item.kind != "video":
                    continue
                player = canonical_video_url(item.url)
                if player and checked_players.get(player) != "PASS":
                    verdict = checked_players.get(player, "MEDIA_ENGINE_SEMANTIC_UNKNOWN")
                    self.store.publication_backoff(article_id, blocked_by=BlockedBy.MEDIA,
                        error_code=verdict, detail="Independent external player evidence unavailable",
                        retry_seconds=1800, count_attempt=False)
                    return verdict
            verified_videos = approved_links
        if verified_videos:
            if attribution_labels is None:
                count = len(attribution_urls)
                attribution_labels = ["Джерело" if count == 1 else f"Джерело {idx + 1}" for idx in range(count)]
            attribution_labels = list(attribution_labels or [])
            for idx, video_url in enumerate(verified_videos[:10]):
                if video_url in attribution_urls:
                    continue
                attribution_urls = [*attribution_urls, video_url]
                attribution_labels.append("🎬 Відео" if len(verified_videos) == 1 else f"🎬 Відео {idx + 1}")
            event("media", "source-owned video links attached", channel_id=channel_id,
                  article_id=article_id, video_link_count=len(verified_videos),
                  video_urls=verified_videos[:10], video_embed_count=bundle.video_embed_count)
        else:
            try:
                commercial_editorial = EditorialRuntimeProfile(str(channel.editorial_runtime_profile)) == EditorialRuntimeProfile.COMMERCIAL_EDITORIAL
            except Exception:
                commercial_editorial = False
            if commercial_editorial and _video_expected(article) and not any(x.kind == "video" for x in bundle.items):
                event("media", "VIDEO_EXPECTED_BUT_NOT_FOUND", level=30, channel_id=channel_id, article_id=article_id, source_url=source_url)

        text = str(article["final_text"] or "").strip()
        from .writing_quality_2416 import copy_issues
        if defects:=copy_issues(text, str(article["raw_text"] or "")):
            self.store.block_article(article_id,blocked_by=BlockedBy.QUALITY,error_code="COPY2416_FINAL",detail='; '.join(defects))
            return "QUALITY_BLOCKED"
        if role244 and (reason244:=voice_issue(text)):
            self.store.block_article(article_id,blocked_by=BlockedBy.QUALITY,error_code="READY_POLICY_244",detail=reason244)
            return "QUALITY_BLOCKED"
        if role244=="regional" and (reason244:=regional_reason(article,text)):
            self.store.reject_editorial_article(article_id,reason244)
            return reason244
        from .publication_safety import is_ai_rejection_text
        if is_ai_rejection_text(text):
            self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                error_code="AI_REJECTION_LEAK_BLOCKED",
                detail="Службова відмова AI не є публікацією.")
            event("publish", "AI_REJECTION_LEAK_BLOCKED", level=40,
                  channel_id=channel_id, article_id=article_id)
            return "AI_REJECTION_LEAK_BLOCKED"
        event(
            "publish", "publication source binding",
            channel_id=channel_id, article_id=article_id, source_id=int(article["source_id"]),
            article_title=str(article["title"] or "")[:300],
            source_url=str(article["source_url"] or ""),
            canonical_source_url=str(article["canonical_source_url"] or ""),
            published_source_url=source_url,
        )
        try:
            post_text = build_attributed_post_text(
                text,
                source_url=source_url,
                source_urls=attribution_urls,
                source_labels=attribution_labels,
                include_source_link=True,
                hard_limit=900,
            )
        except TelegramError as exc:
            detail = str(exc)
            if "перевищує ліміт" in detail.casefold():
                outcome = quality_rewrite(article_id, error_code="TELEGRAM_OVERSIZE", detail=detail, max_attempts=3)
                event("publish", "oversize article removed from READY and queued for rewrite", level=30, channel_id=channel_id, article_id=article_id, chars=len(text), outcome=outcome)
                return outcome
            self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY, error_code="TELEGRAM_TEXT_INVALID", detail=detail)
            return "TELEGRAM_TEXT_INVALID"

        policy = channel.policy.normalized_media_policy()
        from ..video_recovery_2381 import video_delivery_outcome
        expected_video = bool(verified_videos or any(x.kind == "video" for x in bundle.items) or (bundle.source_kind != "telegram" and _video_expected(article)))
        source_media_count = int(bundle.source_media_count or bundle.declared_media_count or bundle.count)
        video_recovery = _telegram_video_recovery(article)
        event(
            "media", "publication media gate", channel_id=channel_id, article_id=article_id,
            media_policy=policy, source_media_count=source_media_count,
            bundle_media_count=bundle.count, declared_media_count=bundle.declared_media_count,
            source_kind=bundle.source_kind, stitched=bundle.stitched,
            telegram_video_recovery=video_recovery, web_media_provenance=_web_media_provenance(article),
            gallery_detected=bool(getattr(bundle,"gallery_detected",False)),
            gallery_items_found=int(getattr(bundle,"gallery_items_found",0) or 0),
            gallery_items_kept=int(getattr(bundle,"gallery_items_kept",0) or 0),
            gallery_required_2422=bool(getattr(bundle,"gallery_required_2422",False)),
            video_embed_count=int(getattr(bundle,"video_embed_count",0) or 0),
            video_expected_2381=expected_video, selected_video_count_2381=sum(x.kind == "video" for x in bundle.items),
            web_media_source=str(getattr(bundle,"web_media_source","") or ""),
            extracted_media_count=int(getattr(bundle,"extracted_media_count",0) or 0),
            filtered_media_count=int(getattr(bundle,"filtered_media_count",0) or 0),
            media_validation_error=str(getattr(bundle,"media_validation_error","") or ""),
            media_drop_reasons=dict(getattr(bundle, "drop_reasons", ()) or ()),
        )
        from ..video_recovery_2381 import central_video_signal
        from .editorial_pipeline_24 import central_video_intent
        intent24=central_video_intent(self.store,channel,article) if pipeline24 else None
        headline_video=central_video_signal(str(article['title'] or ''),'')
        central_video_required_2387 = bool(channel.mode == ChannelMode.EDITORIAL
            and bundle.source_kind != "telegram"
            and (headline_video or intent24 is True or bundle.central_source_video or central_video_signal(str(article["title"] or ""), str(article["raw_text"] or ""))))
        if central_video_required_2387 and not any(x.kind == "video" for x in bundle.items):
            return self._central_video_backoff_2387(article, bundle, channel_id)
        if not partial and gallery_incomplete(bundle):
            return self._gallery_backoff_2422(article,bundle,channel_id,"MEDIA_GALLERY_INCOMPLETE_2422")
        if policy == "required" and not bundle.count:
            classification, retry_seconds, media_attempt = self._media_recovery_plan(article, bundle, video_expected=_video_expected(article))
            detail = f"Політика каналу вимагає валідне медіа; media_recovery={classification}; attempt={media_attempt}"
            if classification == "permanent":
                self.store.archive_permanent_missing_media(article_id, detail=detail)
            else:
                self.store.publication_backoff(article_id, blocked_by=BlockedBy.MEDIA, error_code="MEDIA_REQUIRED", detail=detail, retry_seconds=retry_seconds, count_attempt=False)
            event(
                "media", "required media missing at final publication gate", level=30, channel_id=channel_id, article_id=article_id,
                source_media_count=source_media_count, bundle_media_count=0, media_recovery=classification,
                media_recovery_attempt=media_attempt, retry_seconds=retry_seconds or 0,
            )
            return "MEDIA_REQUIRED"
        if policy == "required" and not media_bundle_complete(bundle):
            classification, retry_seconds, media_attempt = self._media_recovery_plan(article, bundle, video_expected=_video_expected(article))
            detail = f"Джерело має {source_media_count} медіа, але до publication bundle дійшло {bundle.count}; media_recovery={classification}; attempt={media_attempt}."
            if classification == "permanent":
                self.store.archive_permanent_missing_media(article_id, detail=detail)
            else:
                self.store.publication_backoff(article_id, blocked_by=BlockedBy.MEDIA, error_code="MEDIA_INCOMPLETE", detail=detail, retry_seconds=retry_seconds, count_attempt=False)
            event(
                "media", "required media bundle incomplete", level=40, channel_id=channel_id, article_id=article_id,
                source_media_count=source_media_count, bundle_media_count=bundle.count, media_recovery=classification,
                media_recovery_attempt=media_attempt, retry_seconds=retry_seconds or 0,
            )
            return "MEDIA_INCOMPLETE"

        secrets = load_secrets()
        token = str(secrets.channel_bot_tokens.get(str(channel_id)) or secrets.default_telegram_bot_token or "").strip()
        if not token or not channel.telegram_chat_id:
            self.store.publication_backoff(article_id, blocked_by=BlockedBy.CONFIG, error_code="TELEGRAM_CONFIG", detail="Не налаштовано bot token/Chat ID", retry_seconds=300, count_attempt=False)
            return "TELEGRAM_CONFIG"

        if heartbeat is not None:
            try: heartbeat()
            except Exception: pass

        # Paid reader only if the exact final body/source has no verified editor receipt.
        # Local QA, source ownership, schedule, media and delivery gates are never waived.
        from .ai_gateway import AIGateway, GatewayExhausted, ArticleBudgetExhausted
        from .ai_cost_2360 import review_receipt, save_review_receipt
        from .ai_economics_237 import ai_article_scope
        from .reader_gate_2359 import review
        from .editorial_core_24 import verified_schedule_body
        verified_schedule = verified_schedule_body(channel, article, text)
        reader_reason = ("verified source schedule 24" if verified_schedule else
                         review_receipt(self.store, channel, article, text))
        if verified_schedule:
            event("editorial", "verified deterministic schedule skips reader 24",
                  channel_id=channel_id, article_id=article_id, ai_calls_saved=1)
        from .editorial_pipeline_24 import acceptance as acceptance24, enabled as pipeline24_enabled
        if pipeline24:
            reader_reason = acceptance24(self.store, channel, article, text)
            if not reader_reason:
                self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                    error_code="MANUAL_REVIEW_24", detail="New pipeline acceptance missing or stale")
                return "QUALITY_BLOCKED"
        if not reader_reason:
            if not hasattr(self, "_reader_gateway_2359"):
                self._reader_gateway_2359 = AIGateway(self.store)
            try:
                with ai_article_scope(channel_id, article_id):
                    reader_issues, reader_reason = (review(self._reader_gateway_2359, channel, article, text, verified_update=True)
                        if verified_update_2389 and text == current_text else review(self._reader_gateway_2359, channel, article, text))
            except ArticleBudgetExhausted as exc:
                self.store.block_article(article_id, blocked_by=BlockedBy.QUALITY,
                    error_code="ARTICLE_AI_BUDGET_2360", detail=str(exc))
                return "QUALITY_BLOCKED"
            except (GatewayExhausted, ValueError) as exc:
                self.store.publication_backoff(article_id, blocked_by=BlockedBy.AI,
                    error_code="READER_GATE_2359_UNAVAILABLE", detail=str(exc), retry_seconds=300, count_attempt=False)
                return "READER_GATE_2359_UNAVAILABLE"
            if reader_issues and role244=='science' and reader_reason.upper().startswith('NO_STORY:'):
                reason2420='SCIENCE_NO_STORY_2420: '+reader_reason
                self.store.reject_editorial_article(article_id,reason2420)
                event('editorial','2420 CTRL READY topic rejected',channel_id=channel_id,article_id=article_id,reason=reason2420)
                return reason2420
            if reader_issues and role244=='creative' and reader_reason.startswith('NO_STORY:'):
                reason2415='CREATIVE_NO_STORY_2415: '+reader_reason
                self.store.reject_editorial_article(article_id,reason2415)
                event('editorial','2415 creative READY rejected',channel_id=channel_id,article_id=article_id,reason=reason2415)
                return reason2415
            if reader_issues:
                detail = "READER_GATE_2359: " + ", ".join(reader_issues) + "; " + reader_reason
                outcome = quality_rewrite(article_id,
                    error_code="READER_GATE_2359", detail=detail, max_attempts=2)
                event("editorial", "reader acceptance blocked READY", channel_id=channel_id,
                      article_id=article_id, detail=detail, outcome=outcome)
                return outcome
            save_review_receipt(self.store, channel, article, text, reader_reason)
            event("editorial", "reader acceptance passed READY", channel_id=channel_id,
                  article_id=article_id, reason=reader_reason)
        else:
            event("editorial", "reader receipt reused 2360", channel_id=channel_id,
                  article_id=article_id, ai_calls_saved=1)

        # RC17 publication contract:
        #   * no media -> one normal text post;
        #   * one media -> one photo/video post with <=900-char caption;
        #   * 2..10 media -> one Telegram media group with the caption on the first item;
        #   * >10 media -> multiple groups; only the FINAL group carries the caption so
        #     the text remains visually below all preceding media.
        # Media policy (required/preferred/optional) is configured by the operator.
        if not bundle.count:
            self._delivery_sending(article_id, mode="text", expected_media_count=0)
            try:
                text_result = send_text_attributed(
                    token,
                    channel.telegram_chat_id,
                    post_text,
                    source_url=source_url,
                    source_urls=attribution_urls,
                    source_labels=attribution_labels,
                    timeout=45.0,
                )
            except TelegramError as exc:
                self.store.fail_delivery(article_id, str(exc), outcome_unknown=bool(getattr(exc, "outcome_unknown", False)))
                return self._telegram_failure(article_id, channel_id, exc)
            self._delivery_ack(article_id, message_id=text_result.message_id, message_ids=list(text_result.message_ids), media_count=0, complete=True, mode="text")
            self._mark_published(article_id, channel, message_id=text_result.message_id, media_count=0, message_ids=text_result.message_ids)
            event(
                "publish", "published text", channel_id=channel_id, article_id=article_id,
                message_id=text_result.message_id, message_ids=list(text_result.message_ids),
                media_policy=policy, source_media_count=source_media_count, bundle_media_count=0,
                published_media_count=0, media_outcome=video_delivery_outcome(expected_video, 0, bool(verified_videos), "NO_MEDIA"),
                video_expected_2381=expected_video, published_video_count_2381=0, source_url=source_url,
            )
            return "PUBLISHED"

        # RC17: media is fetched by Autopilot first and uploaded as multipart files.
        # Telegram never receives third-party URLs, eliminating WEBPAGE_CURL_FAILED
        # from CDN/hotlink restrictions and letting us dedupe exact binary clones.
        prepared, prepare_failures = prepare_telegram_media_list(bundle.encoded_items, timeout=35.0, heartbeat=heartbeat)
        if (bundle.source_kind == "telegram" and prepare_failures
                and len(prepare_failures) <= 3 and len(bundle.encoded_items) <= 12):
            # 2.3.3 one bounded second attempt BEFORE delivery SENDING begins.
            # Only source-owned failed URLs, no media borrowing/partial albums.
            failed_urls = [raw for raw, _error in prepare_failures]
            retried, still_failed = prepare_telegram_media_list(
                failed_urls, timeout=18.0, heartbeat=heartbeat)
            prepared.extend(retried)
            prepare_failures = still_failed
            event("media", "exact Telegram media download retry 2.3.3",
                  channel_id=channel_id, article_id=article_id,
                  retried=len(failed_urls), recovered=len(retried), still_failed=len(still_failed),
                  no_partial_publish=True)
        if channel.mode == ChannelMode.EDITORIAL and bundle.source_kind != "telegram":
            from ..video_recovery_2381 import valid_video_container
            checked_media = []
            for item in prepared:
                if item.kind == "video" and not valid_video_container(item.data, item.mime_type):
                    prepare_failures.append(("video|" + item.source_url, TelegramError(
                        "VIDEO_CONTAINER_UNVERIFIED_2381: invalid or unsupported file container",
                        retryable=False, media_rejected=True)))
                else:
                    checked_media.append(item)
            prepared = checked_media
        # Independent final gate applies to every external canonical player,
        # including inherited READY, not just Playwright-recovered candidates.
        # A Telegram exact-message attachment uses its separate provenance.
        if bundle.source_kind != "telegram":
            from ..player_integrity_2412 import check_prepared_player
            from ..video_links import canonical_video_url
            from .editorial_core_24 import field
            for item in prepared:
                if item.kind != "video" or not canonical_video_url(item.source_url):
                    continue
                verdict = check_prepared_player(item, str(field(article, "title")))
                event("media", "2412 final external player integrity", channel_id=channel_id,
                      article_id=article_id, state=verdict)
                if verdict != "PASS":
                    self.store.publication_backoff(
                        article_id, blocked_by=BlockedBy.MEDIA, error_code=verdict,
                        detail="Independent player evidence or prepared bytes unverified",
                        retry_seconds=1800, count_attempt=False,
                    )
                    return verdict
        # A direct video failing before ANY send may degrade only to independently
        # validated story art, not to an unrelated poster. Preserve verified footer.
        if (channel.mode == ChannelMode.EDITORIAL and bundle.source_kind != "telegram"
                and not central_video_required_2387 and not prepared and prepare_failures and bundle.video_fallback_items
                and all(str(raw).startswith("video|") for raw, _ in prepare_failures)
                and not (self.store.telegram_delivery_state(article_id) or {}).get("media_message_ids")):
            original_failures = list(prepare_failures)
            fallback, fallback_failures = prepare_telegram_media_list(
                [x.encoded for x in bundle.video_fallback_items], timeout=18.0, heartbeat=heartbeat)
            if fallback and not fallback_failures:
                from dataclasses import replace
                event("media", "video fallback to validated source image 2381", level=30,
                      channel_id=channel_id, article_id=article_id,
                      failed_video_count_2381=len(original_failures),
                      detail="; ".join(str(e) for _, e in original_failures)[:300],
                      verified_link=bool(verified_videos))
                prepared, prepare_failures = fallback, []
                bundle = replace(bundle, items=bundle.video_fallback_items,
                                 declared_media_count=len(fallback), source_media_count=len(fallback))
        if prepare_failures:
            # Fixed vocabulary only: no raw stderr, URLs or credentials in telemetry.
            from ..media_engine_246 import classify_player_error
            failure_codes={}
            for raw, exc in prepare_failures:
                code=str(exc).split(':',1)[0]
                if not re.fullmatch(r'MEDIA_ENGINE_[A-Z0-9_]{1,60}|VIDEO_CONTAINER_UNVERIFIED_2381',code):
                    code=classify_player_error(str(exc)) if str(raw).startswith('video|') else 'MEDIA_DOWNLOAD_FAILED'
                failure_codes[code]=failure_codes.get(code,0)+1
            event('media','2410 media preparation failure codes',channel_id=channel_id,article_id=article_id,codes=failure_codes)
        before_visual_dedupe = list(prepared)
        prepared, visual_duplicate_count = remove_visual_duplicates(prepared)
        # 2.2.3: exact evidence for replaying a media incident from original bytes.
        kept_ids = {id(item) for item in prepared}
        media_trace = [
            {
                "kind": str(getattr(item, "kind", "") or ""),
                "url": str(getattr(item, "source_url", "") or "")[:500],
                "sha256": str(getattr(item, "digest", "") or ""),
                "bytes": len(getattr(item, "data", b"") or b""),
                "kept": id(item) in kept_ids,
            }
            for item in before_visual_dedupe[:12]
        ]
        duplicate_binary_count = max(0, bundle.count - len(prepared) - len(prepare_failures))
        event(
            "media", "media prepared for telegram upload", channel_id=channel_id, article_id=article_id,
            media_policy=policy, source_media_count=source_media_count, bundle_media_count=bundle.count,
            prepared_media_count=len(prepared), failed_media_count=len(prepare_failures),
            binary_duplicates_removed=duplicate_binary_count - visual_duplicate_count,
            visual_duplicates_removed=visual_duplicate_count, upload_mode="multipart_local",
            media_trace=media_trace,
            video_expected_2381=expected_video, prepared_video_count_2381=sum(x.kind == "video" for x in prepared),
            failed_video_count_2381=sum(str(raw).startswith("video|") for raw, _ in prepare_failures),
            gallery_detected=bool(getattr(bundle,"gallery_detected",False)),
            gallery_items_found=int(getattr(bundle,"gallery_items_found",0) or 0),
            gallery_items_kept=int(getattr(bundle,"gallery_items_kept",0) or 0),
            video_embed_count=int(getattr(bundle,"video_embed_count",0) or 0),
        )

        if central_video_required_2387 and not any(x.kind == "video" for x in prepared):
            return self._central_video_backoff_2387(article, bundle, channel_id)

        if not partial and gallery_incomplete(bundle,prepared):
            return self._gallery_backoff_2422(article,bundle,channel_id,"MEDIA_GALLERY_DOWNLOAD_2422")

        # Preserve source-owned media also when preferred/optional downloads fail.
        if bundle.source_kind == "telegram" and bundle.count and (prepare_failures or not prepared):
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.MEDIA,
                error_code="TELEGRAM_MEDIA_DOWNLOAD_PENDING",
                detail="Telegram source media could not be fully downloaded",
                retry_seconds=1800, count_attempt=False)
            event("media", "Telegram media download incomplete", level=30,
                  channel_id=channel_id, article_id=article_id,
                  source_media=bundle.count, prepared=len(prepared),
                  failures=len(prepare_failures))
            return "TELEGRAM_MEDIA_DOWNLOAD_PENDING"

        if prepare_failures and policy == "required":
            retryable = any(exc.retryable for _, exc in prepare_failures)
            detail = "; ".join(str(exc) for _, exc in prepare_failures[:3])
            # Before any send, reuse durable tried-asset recovery rather than
            # retry the same failed web media indefinitely. Preserve partial and
            # uncertain deliveries and all mandatory-media policy.
            if (channel.mode == ChannelMode.EDITORIAL and bundle.source_kind != "telegram"
                    and not partial and not self.store.delivery_journal(article_id)):
                classification, seconds, attempt = self._media_recovery_plan(article,bundle)
                from .editorial_core_24 import field as selection_field
                legacy_attempts = int(selection_field(article,'retry_count',0) or 0) if selection_field(article,'last_error_code') == 'MEDIA_DOWNLOAD_RETRY' else 0
                from .media_recovery_2428 import permanent_required_media
                permanent = permanent_required_media(retryable,classification,attempt,legacy_attempts,failure_codes)
                if permanent:
                    self.store.archive_permanent_missing_media(article_id,detail='2.4.28 bounded required media preparation: '+str(failure_codes))
                else:
                    self.store.publication_backoff(article_id,blocked_by=BlockedBy.MEDIA,
                        error_code='MEDIA_DOWNLOAD_RETRY',detail='2.4.28 bounded required media preparation: '+str(failure_codes),
                        retry_seconds=seconds)
                outcome='MEDIA_DOWNLOAD_FAILED' if permanent else 'MEDIA_DOWNLOAD_RETRY'
                event('media','required media preparation bounded 2428',level=30,channel_id=channel_id,
                      article_id=article_id,attempt=attempt,legacy_attempts=legacy_attempts,permanent=permanent,codes=failure_codes)
                return outcome
            retry_at = self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.MEDIA,
                error_code="MEDIA_DOWNLOAD_RETRY" if retryable else "MEDIA_DOWNLOAD_FAILED",
                detail=f"Не вдалося локально підготувати {len(prepare_failures)}/{bundle.count} медіа: {detail}",
                retry_seconds=600 if retryable else None,
            )
            event(
                "media", "required media download failed", level=40, channel_id=channel_id, article_id=article_id,
                source_media_count=source_media_count, bundle_media_count=bundle.count,
                prepared_media_count=len(prepared), failed_media_count=len(prepare_failures),
                retryable=retryable, next_retry_at=retry_at,
            )
            return "MEDIA_DOWNLOAD_RETRY" if retryable else "MEDIA_DOWNLOAD_FAILED"

        if (channel.mode == ChannelMode.MONITORING
                and not any(m.kind == "video" for m in prepared)
                and not verified_videos
                and video_required_by_copy(str(article["raw_text"] or ""), post_text)):
            # A news report promising source video cannot silently become bare
            # text merely because all transfers failed. Require manual review
            # rather than an unbounded media retry storm.
            detail = "Відео є необхідною частиною джерела, але завантаження не вдалося"
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.MEDIA,
                error_code="MONITORING_VIDEO_DELIVERY_INCOMPLETE",
                detail=detail, retry_seconds=None,
            )
            event(
                "media", "monitoring video integrity fail-closed",
                level=40, channel_id=channel_id, article_id=article_id,
                source_media_count=source_media_count,
                bundle_media_count=bundle.count,
                failed_media_count=len(prepare_failures),
            )
            return "MONITORING_VIDEO_DELIVERY_INCOMPLETE"

        # 2.3.73: avoid re-uploading photos of a verified same regional incident.
        # Never change the media list of a partially delivered publication.
        repeated_regional_photos = 0
        if channel_id == 3 and channel.mode == ChannelMode.MONITORING and prepared and not prepare_failures:
            prior_delivery = self.store.telegram_delivery_state(article_id) or {}
            if not prior_delivery.get("media_message_ids"):
                from .regional_photo_2373 import remove_repeated
                try:
                    unique, repeated = remove_repeated(self.store, article, prepared)
                    # Preserve required media and source-owned video promises.
                    if repeated and (unique or (policy in {"preferred","optional"} and not video_required_by_copy(str(article["raw_text"] or ""),post_text))):
                        prepared = unique
                        repeated_regional_photos = repeated
                        event("media", "2373 repeated incident photos removed", channel_id=channel_id,
                              article_id=article_id, removed=repeated, remaining=len(prepared))
                    elif repeated:
                        self.store.publication_backoff(article_id, blocked_by=BlockedBy.MEDIA,
                            error_code="REGIONAL_MEDIA_ALREADY_PUBLISHED_2373",
                            detail="Усі фото цієї події вже опубліковані; необхідне нове медіа",
                            retry_seconds=None, count_attempt=False)
                        return "REGIONAL_MEDIA_ALREADY_PUBLISHED_2373"
                except Exception as exc:
                    event("media","2373 photo history unavailable",level=30,channel_id=channel_id,
                          article_id=article_id,detail=str(exc)[:300])
        if not prepared:
            # Preferred/optional may intentionally degrade to text when media cannot
            # be fetched. Required was handled above and can never reach this branch.
            fallback_mode = "regional_update_text" if repeated_regional_photos else "text_fallback"
            self._delivery_sending(article_id, mode=fallback_mode, expected_media_count=0)
            try:
                text_result = send_text_attributed(
                    token,
                    channel.telegram_chat_id,
                    post_text,
                    source_url=source_url,
                    source_urls=attribution_urls,
                    source_labels=attribution_labels,
                    timeout=45.0,
                )
            except TelegramError as exc:
                self.store.fail_delivery(article_id, str(exc), outcome_unknown=bool(getattr(exc, "outcome_unknown", False)))
                return self._telegram_failure(article_id, channel_id, exc)
            self._delivery_ack(article_id, message_id=text_result.message_id, message_ids=list(text_result.message_ids), media_count=0, complete=True, mode=fallback_mode)
            self._mark_published(article_id, channel, message_id=text_result.message_id, media_count=0, message_ids=text_result.message_ids)
            event(
                "publish", "published text after media preparation failure", level=30, channel_id=channel_id, article_id=article_id,
                message_id=text_result.message_id, media_policy=policy, source_media_count=source_media_count,
                bundle_media_count=bundle.count, prepared_media_count=0, failed_media_count=len(prepare_failures),
                published_media_count=0, media_outcome=video_delivery_outcome(expected_video, 0, bool(verified_videos), "REGIONAL_UPDATE_PHOTOS_ALREADY_SENT" if repeated_regional_photos else "TEXT_FALLBACK"),
                video_expected_2381=expected_video, published_video_count_2381=0,
            )
            return "PUBLISHED"

        # v2.3.24: binary SHA256 and canonical asset identity against actual
        # earlier Telegram uploads, not merely the page's raw candidate list.
        # Fail closed on repeated image tied to a different source article.
        if channel.mode == ChannelMode.EDITORIAL:
            repeated = self.store.repeated_published_web_media_2324(article_id, prepared)
            if repeated:
                # A gallery can contain both a site's reused promotional photo
                # and genuine story artwork. Remove only the proven unrelated
                # assets; blocking the entire story suppresses valid posts.
                repeated_urls = set(repeated)
                genuine_media = [
                    item for item in prepared
                    if str(getattr(item, "source_url", "") or "") not in repeated_urls
                ]
                if genuine_media:
                    event("media", "reused unrelated gallery images removed before send",
                          level=30, channel_id=channel_id, article_id=article_id,
                          repeated_count=len(prepared) - len(genuine_media),
                          verified_remaining=len(genuine_media), source_url=source_url)
                    prepared = genuine_media
                else:
                    self.store.publication_backoff(
                        article_id, blocked_by=BlockedBy.MEDIA,
                        error_code="WEB_MEDIA_REUSED_UNRELATED_2324",
                        detail="Те саме зображення вже було опубліковане з іншою статтею; потрібне власне медіа джерела",
                        retry_seconds=1800, count_attempt=False,
                    )
                    event("media", "reused media from unrelated published story blocked",
                          level=40, channel_id=channel_id, article_id=article_id,
                          repeated_count=len(repeated), source_url=source_url)
                    return "WEB_MEDIA_REUSED_UNRELATED_2324"

        if central_video_required_2387 and not any(x.kind == "video" for x in prepared):
            return self._central_video_backoff_2387(article, bundle, channel_id)
        if not partial and gallery_incomplete(bundle,prepared):
            return self._gallery_backoff_2422(article,bundle,channel_id,"MEDIA_GALLERY_RECURRENT_2422")
        delivery_count = len(prepared)
        delivery = self.store.telegram_delivery_state(article_id)
        media_ids = [str(x) for x in delivery.get("media_message_ids", []) if str(x).strip()] if delivery else []
        delivery_mode = str(delivery.get("delivery_mode") or "") if delivery else ""
        caption_attached = bool(delivery.get("caption_attached")) if delivery else False
        caption_message_id = str(delivery.get("caption_message_id") or "") if delivery else ""

        if media_ids and delivery_mode != "caption_media_v1":
            detail = "Незавершена публікація старого формату: медіа вже відправлено, caption не підтверджено."
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.MEDIA, error_code="LEGACY_MEDIA_PARTIAL", detail=detail, retry_seconds=None,
            )
            event("media", "legacy partial media delivery blocked", level=40, channel_id=channel_id, article_id=article_id, published_media_count=len(media_ids))
            return "LEGACY_MEDIA_PARTIAL"

        if caption_attached and len(media_ids) >= delivery_count and caption_message_id:
            self._mark_published(article_id, channel, message_id=caption_message_id, media_count=delivery_count, message_ids=media_ids[:delivery_count])
            if channel.mode == ChannelMode.EDITORIAL:
                try:
                    self.store.remember_published_web_media_2324(article_id, prepared)
                except Exception:
                    pass  # delivery is already committed; no replay
            event(
                "publish", "recovered completed captioned media publication", channel_id=channel_id, article_id=article_id,
                message_id=caption_message_id, published_media_count=delivery_count, upload_mode="multipart_local",
            )
            return "PUBLISHED"

        # Never start a second uncaptained group, including on resumed sends.
        if delivery_count > 10 or len(media_ids) > 10:
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.MEDIA, error_code='MEDIA_ALBUM_LIMIT_2340',
                detail='Одна публікація допускає максимум 10 медіа з текстом',
                retry_seconds=None, count_attempt=False,
            )
            return 'MEDIA_ALBUM_LIMIT_2340'

        already_sent = min(len(media_ids), delivery_count)
        pending = list(prepared[already_sent:])
        # Exact original-page/feed evidence and byte digest, not pixel semantics.
        # Telegram parity/receipt reconciliation remains the separate existing gate.
        if bundle.source_kind != "telegram" and pending:
            from ..media_provenance_2414 import verify_prepared
            verdict=verify_prepared(bundle,pending)
            event("media","2414 final media provenance",channel_id=channel_id,article_id=article_id,
                  state=verdict,prepared_media_count=len(pending),evidence_count=len(bundle.provenance),
                  proof_types=sorted({p for _,_,p in bundle.provenance}))
            if verdict!="PASS":
                self.store.publication_backoff(article_id,blocked_by=BlockedBy.MEDIA,error_code=verdict,
                    detail="Exact source or prepared bytes not verified",retry_seconds=600,count_attempt=False)
                return verdict
        sent_count = already_sent
        final_caption_message_id = ""
        while pending:
            chunk = pending[:10]
            is_final_chunk = sent_count + len(chunk) >= delivery_count
            self._delivery_sending(article_id, mode="media_final" if is_final_chunk else "media_chunk", expected_media_count=delivery_count)
            try:
                if len(chunk) == 1:
                    if is_final_chunk:
                        media_result = send_prepared_publication_attributed(
                            token,
                            channel.telegram_chat_id,
                            post_text,
                            chunk[0],
                            source_url=source_url,
                            source_urls=attribution_urls,
                            source_labels=attribution_labels,
                            timeout=75.0,
                        )
                    else:
                        media_result = send_prepared_media_only(token, channel.telegram_chat_id, chunk[0], timeout=75.0)
                else:
                    media_result = send_prepared_media_group_attributed(
                        token,
                        channel.telegram_chat_id,
                        chunk,
                        caption=post_text if is_final_chunk else "",
                        source_url=source_url if is_final_chunk else "",
                        source_urls=attribution_urls if is_final_chunk else None,
                        source_labels=attribution_labels if is_final_chunk else None,
                        timeout=90.0,
                    )
            except TelegramError as exc:
                self.store.fail_delivery(article_id, str(exc), outcome_unknown=bool(getattr(exc, "outcome_unknown", False)))
                published_media_count = len(media_ids)
                event(
                    "media", "local-upload media delivery failed", level=40, channel_id=channel_id, article_id=article_id,
                    media_policy=policy, source_media_count=source_media_count, bundle_media_count=bundle.count,
                    prepared_media_count=delivery_count, published_media_count=published_media_count,
                    media_outcome="REJECTED" if exc.media_rejected else "ERROR", detail=str(exc)[:800],
                )
                if (exc.media_rejected and policy in {"preferred", "optional"} and not media_ids
                        and not getattr(bundle,"gallery_required_2422",False)
                        and not (central_video_required_2387 and (not verified_videos or bool(getattr(exc, "outcome_unknown", False))))):
                    self._delivery_sending(article_id, mode="text_after_media_reject", expected_media_count=0)
                    try:
                        text_result = send_text_attributed(
                            token,
                            channel.telegram_chat_id,
                            post_text,
                            source_url=source_url,
                            source_urls=attribution_urls,
                            source_labels=attribution_labels,
                            timeout=45.0,
                        )
                    except TelegramError as text_exc:
                        self.store.fail_delivery(article_id, str(text_exc), outcome_unknown=bool(getattr(text_exc, "outcome_unknown", False)))
                        return self._telegram_failure(article_id, channel_id, text_exc)
                    self._delivery_ack(article_id, message_id=text_result.message_id, message_ids=list(text_result.message_ids), media_count=0, complete=True, mode="text_after_media_reject")
                    self._mark_published(article_id, channel, message_id=text_result.message_id, media_count=0, message_ids=text_result.message_ids)
                    event(
                        "publish", "published text after preferred/optional local media rejection", level=30,
                        channel_id=channel_id, article_id=article_id, message_id=text_result.message_id,
                        source_media_count=source_media_count, bundle_media_count=bundle.count,
                        prepared_media_count=delivery_count, published_media_count=0,
                        media_outcome=video_delivery_outcome(expected_video, 0, bool(verified_videos), "TEXT_FALLBACK"),
                    )
                    return "PUBLISHED"

                retry_at = self.store.publication_backoff(
                    article_id, blocked_by=BlockedBy.MEDIA,
                    error_code="MEDIA_UPLOAD_RETRY" if exc.retryable else ("MEDIA_PARTIAL" if media_ids else "MEDIA_UPLOAD_REJECTED"),
                    detail=(f"Опубліковано {len(media_ids)}/{delivery_count} медіа; " if media_ids else "") + str(exc),
                    retry_seconds=300 if exc.retryable else None,
                )
                event(
                    "media", "media publication backoff armed", level=40, channel_id=channel_id, article_id=article_id,
                    retryable=exc.retryable, next_retry_at=retry_at, published_media_count=len(media_ids),
                    expected_media_count=delivery_count,
                )
                return "MEDIA_UPLOAD_RETRY" if exc.retryable else ("MEDIA_PARTIAL" if media_ids else "MEDIA_UPLOAD_REJECTED")

            new_ids = [str(x) for x in media_result.message_ids if str(x).strip()]
            media_ids.extend(new_ids)
            sent_count += len(chunk)
            if is_final_chunk:
                final_caption_message_id = str(media_result.message_id)
            self._delivery_ack(
                article_id, message_id=str(media_result.message_id or ""), message_ids=media_ids,
                media_count=len(media_ids), complete=is_final_chunk,
                mode="media_final" if is_final_chunk else "media_chunk", expected_media_count=delivery_count,
            )
            self.store.record_telegram_media_delivery(
                article_id, media_ids,
                caption_attached=is_final_chunk,
                caption_message_id=final_caption_message_id if is_final_chunk else "",
            )
            event(
                "media", "captioned local media chunk published" if is_final_chunk else "local media chunk published",
                channel_id=channel_id, article_id=article_id, source_media_count=source_media_count,
                bundle_media_count=bundle.count, prepared_media_count=delivery_count,
                published_media_count=len(media_ids), media_outcome=(video_delivery_outcome(expected_video, sum(m.kind == "video" for m in prepared), bool(verified_videos), "COMPLETE") if not already_sent else "COMPLETE") if is_final_chunk else "PARTIAL",
                caption_attached=is_final_chunk, source_message_ids=list(bundle.source_message_ids), upload_mode="multipart_local",
            )
            pending = pending[len(chunk):]
            if heartbeat is not None:
                try:
                    heartbeat()
                except Exception:
                    pass

        if not final_caption_message_id:
            detail = f"Усі {len(media_ids)} media message IDs є, але caption message ID відсутній."
            self.store.publication_backoff(
                article_id, blocked_by=BlockedBy.MEDIA, error_code="CAPTION_STATE_MISSING", detail=detail, retry_seconds=None,
            )
            event("media", "caption state missing after media delivery", level=40, channel_id=channel_id, article_id=article_id, detail=detail)
            return "CAPTION_STATE_MISSING"

        self._mark_published(article_id, channel, message_id=final_caption_message_id, media_count=delivery_count, message_ids=media_ids[:delivery_count])
        if channel_id == 3 and not media_ids[:already_sent]:
            try:
                from .regional_photo_2373 import remember
                remember(self.store, article, prepared)
            except Exception as exc:
                event("media", "2373 committed photo ledger unavailable",level=30,
                      channel_id=channel_id,article_id=article_id,detail=str(exc)[:300])
        if channel.mode == ChannelMode.EDITORIAL:
            try:
                self.store.remember_published_web_media_2324(article_id, prepared)
            except Exception as exc:
                # A receipt is already COMMITTED. Never retry the Telegram send.
                event("media", "published media asset ledger unavailable", level=40,
                      channel_id=channel_id, article_id=article_id, detail=str(exc)[:200])
        event(
            "publish", "published local-upload media with caption", channel_id=channel_id, article_id=article_id,
            message_id=final_caption_message_id, message_ids=media_ids[:delivery_count],
            media_policy=policy, source_media_count=source_media_count, bundle_media_count=bundle.count,
            prepared_media_count=delivery_count, published_media_count=delivery_count,
            media_outcome=(video_delivery_outcome(expected_video, sum(m.kind == "video" for m in prepared), bool(verified_videos), "COMPLETE") if not already_sent else "COMPLETE"),
            video_expected_2381=expected_video, published_video_count_2381=(sum(m.kind == "video" for m in prepared) if not already_sent else None),
            video_link_count=len(verified_videos), upload_mode="multipart_local", source_url=source_url,
        )
        return "PUBLISHED"

    def publish_ready(self, channel_id: int, heartbeat: Callable[[], None] | None = None) -> int:
        channel = self.store.get_channel(channel_id)
        if channel is None:
            return 0
        try:
            self.publish_pending_facebook(channel_id, limit=4)
        except Exception as exc:
            event("facebook", "facebook retry loop isolated", level=30, channel_id=channel_id, detail=str(exc)[:800])
        count = 0
        for article in self.store.ready_articles(channel_id, limit=max(1, channel.max_posts_per_cycle * 4)):
            if count >= max(1, channel.max_posts_per_cycle):
                break
            article_id = int(article["id"])
            approved = bool(self.store.is_human_approved_unpublished(article_id))
            previous_catchup = bool(getattr(self, "_rc110_human_catchup", False))
            try:
                self._rc110_human_catchup = approved
                ok, reason = self.can_publish_now(channel_id)
                if not ok:
                    if approved:
                        event(
                            "editorial", "human-approved catch-up waiting",
                            channel_id=channel_id, article_id=article_id, reason=reason,
                        )
                    break
                try:
                    result = self.publish_one(article_id, heartbeat=heartbeat)
                except Exception as exc:
                    retry_at = self.store.publication_backoff(
                        article_id, blocked_by=BlockedBy.TELEGRAM, error_code="PUBLISH_EXCEPTION",
                        detail=str(exc), retry_seconds=300,
                    )
                    event(
                        "publish", "publication exception deferred", level=40, channel_id=channel_id,
                        article_id=article_id, next_retry_at=retry_at, detail=str(exc)[:1000],
                    )
                    continue
            finally:
                self._rc110_human_catchup = previous_catchup
            if result == "PUBLISHED":
                count += 1
            elif result in {"MIN_INTERVAL", "OUTSIDE_WINDOW"}:
                break
        return count
