from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

from ..media import encode_media, media_identity, valid_public_media
from .domain import ChannelConfig, ChannelMode, EditorialRuntimeProfile


def _v(row: Mapping[str, Any] | Any, key: str, default: Any = "") -> Any:
    try:
        value = row[key]
    except Exception:
        value = getattr(row, key, default)
    return default if value is None else value


@dataclass(frozen=True, slots=True)
class MediaItem:
    kind: str
    url: str

    @property
    def encoded(self) -> str:
        return encode_media(self.kind, self.url)


@dataclass(frozen=True, slots=True)
class MediaBundle:
    items: tuple[MediaItem, ...]
    source_kind: str = ""
    source_message_ids: tuple[str, ...] = ()
    stitched: bool = False
    declared_media_count: int = 0
    source_media_count: int = 0
    video_link: str = ""
    video_links: tuple[str, ...] = ()
    gallery_detected: bool = False
    gallery_items_found: int = 0
    gallery_items_kept: int = 0
    video_embed_count: int = 0
    web_media_source: str = ""
    extracted_media_count: int = 0
    filtered_media_count: int = 0
    media_validation_error: str = ""
    # 2.2.3: typed reasons for discarded source candidates, e.g. (("http_403", 11),).
    drop_reasons: tuple[tuple[str, int], ...] = ()
    video_fallback_items: tuple[MediaItem, ...] = ()
    provenance: tuple[tuple[str,str,str], ...] = ()
    central_source_video: bool = False
    gallery_required_2422: bool = False

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def is_group(self) -> bool:
        return len(self.items) >= 2

    @property
    def encoded_items(self) -> list[str]:
        return [item.encoded for item in self.items]


def single_captioned_album_2340(bundle: MediaBundle) -> MediaBundle:
    """At most 10 ordered source-owned assets in one Telegram album.

    Call after the source-media parity check, before download or SENDING.
    A diagnostic event records omitted candidates separately.
    """
    if bundle.count <= 10:
        return bundle
    from dataclasses import replace
    omitted = bundle.count - 10
    reasons = dict(bundle.drop_reasons or ())
    reasons['single_captioned_album_limit_2340'] = reasons.get('single_captioned_album_limit_2340', 0) + omitted
    return replace(
        bundle, items=bundle.items[:10],
        declared_media_count=min(bundle.declared_media_count or 10, 10),
        source_media_count=min(bundle.source_media_count or 10, 10),
        gallery_items_kept=min(bundle.gallery_items_kept, 10),
        filtered_media_count=bundle.filtered_media_count + omitted,
        drop_reasons=tuple(sorted(reasons.items())),
    )


def build_media_bundle(article: Mapping[str, Any] | Any, *, max_items: int = 24) -> MediaBundle:
    """Build the raw source-owned media bundle without mode decisions."""
    try:
        raw = json.loads(str(_v(article, "media_json", "[]") or "[]"))
    except Exception:
        raw = []
    raw_values: list[str] = [str(x) for x in raw] if isinstance(raw, list) else []

    source_kind = ""
    source_message_ids: tuple[str, ...] = ()
    stitched = False
    declared = 0
    gallery_detected = False
    gallery_items_found = 0
    video_embed_count = 0
    web_media_source = ""
    try:
        layout = json.loads(str(_v(article, "article_layout_json", "{}") or "{}"))
    except Exception:
        layout = {}
    canonical_links: list[str] = []
    if isinstance(layout, dict):
        from ..video_links import canonical_video_url, scoped_video_links
        for candidate in list(layout.get("video_links") or []) + scoped_video_links(layout):
            url = canonical_video_url(str(candidate))
            if url and url not in canonical_links:
                canonical_links.append(url)
        video_embed_count = len(canonical_links)
        source_kind = str(layout.get("source_kind") or "")
        blocks = layout.get("blocks")
        if isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict) or str(block.get("type") or "") != "media":
                    continue
                kind = str(block.get("kind") or "image").casefold()
                url = str(block.get("url") or "").strip()
                if bool(block.get("gallery")):
                    gallery_detected = True
                    gallery_items_found += 1
                if kind == "iframe" and not canonical_links:
                    video_embed_count += 1
                if kind in {"image", "video"} and url:
                    raw_values.append(encode_media(kind, url))
        tg = layout.get("telegram")
        if isinstance(tg, dict):
            mids = tg.get("message_ids")
            if isinstance(mids, list):
                source_message_ids = tuple(str(x) for x in mids if str(x).strip())
            stitched = bool(tg.get("stitched"))
            try:
                declared = int(tg.get("media_count") or 0)
            except Exception:
                declared = 0

    items: list[MediaItem] = []
    seen: set[str] = set()
    valid_source_items = 0
    for value in raw_values:
        parsed = valid_public_media(str(value or ""))
        if not parsed:
            continue
        kind, url = parsed
        if kind not in {"image", "video"}:
            continue
        key = media_identity(kind, url)
        if key in seen:
            continue
        seen.add(key)
        valid_source_items += 1
        if len(items) < max(1, min(24, int(max_items))):
            items.append(MediaItem(kind, url))

    identity_version = 0
    if isinstance(layout, dict):
        tg_meta = layout.get("telegram")
        if isinstance(tg_meta, dict):
            try:
                identity_version = int(tg_meta.get("media_identity_version") or 0)
            except Exception:
                identity_version = 0
    if source_kind == "telegram" and identity_version < 1 and valid_source_items:
        source_count = valid_source_items
    else:
        source_count = max(int(declared or 0), valid_source_items)
        meta = layout.get("featured_meta")
        if isinstance(meta, dict):
            web_media_source = str(meta.get("provenance") or "")
    from ..media_provenance_2414 import evidence_for, central_source_video
    proof=evidence_for(article) if source_kind!="telegram" else ()
    return MediaBundle(
        tuple(items), source_kind, source_message_ids, stitched, declared, source_count,
        provenance=proof,central_source_video=central_source_video(article,proof) if source_kind!="telegram" else False,
        gallery_detected=gallery_detected, gallery_items_found=gallery_items_found,
        gallery_items_kept=min(gallery_items_found, len(items)), video_embed_count=video_embed_count,
        web_media_source=web_media_source,
        video_links=tuple(canonical_links[:10]),
    )


def build_publication_media_bundle(
    channel: ChannelConfig, article: Mapping[str, Any] | Any, *,
    excluded_urls: set[str] | None = None,
    prefer_provenance: bool = True,
) -> MediaBundle:
    """Build the validated publication media set.

    Editorial publication preserves source-owned galleries and relevant video in
    the same bounded captioned album. Otherwise retain the validated lead.
    Monitoring channels retain their existing source media behavior.
    """
    raw = build_media_bundle(article)
    if channel.mode != ChannelMode.EDITORIAL:
        return raw

    chosen: list[MediaItem] = []
    fallback_items: tuple[MediaItem, ...] = ()
    video_link = ""
    gallery_detected = bool(raw.gallery_detected)
    gallery_items_found = int(raw.gallery_items_found or 0)
    from ..visual_story_2422 import essential_gallery, gallery_selection, legacy_gallery_selection, selected_gallery
    masspop = bool(prefer_provenance and getattr(channel,"id",None) in (1,2) and raw.source_kind != "telegram")
    gallery_required = bool(prefer_provenance and raw.source_kind != "telegram" and essential_gallery(article) and not raw.central_source_video)
    gallery_mode = bool(prefer_provenance and raw.source_kind != "telegram" and (gallery_selection(article,raw) if masspop else (legacy_gallery_selection(article,raw) and not raw.central_source_video)))
    video_embed_count = int(raw.video_embed_count or 0)
    validation_error = ""
    drop_reasons: tuple[tuple[str, int], ...] = ()
    try:
        from ..media_pipeline import prepare_article_media
        try:
            marketing_context = EditorialRuntimeProfile(str(channel.editorial_runtime_profile)) == EditorialRuntimeProfile.COMMERCIAL_EDITORIAL
        except Exception:
            marketing_context = False
        from ..video_recovery_2381 import original_video_source_layout
        scoped_layout = original_video_source_layout(
            str(_v(article, "article_layout_json", "{}") or "{}"),
            str(_v(article, "canonical_source_url", "") or _v(article, "source_url", "") or ""),
            str(_v(article, "title", "") or ""))
        fallback = raw.encoded_items
        if prefer_provenance and raw.source_kind != "telegram" and raw.provenance:
            from .output_recovery_2419 import scope_media
            scoped_layout, fallback = scope_media(scoped_layout, fallback, raw.provenance, source_url=str(_v(article,"canonical_source_url","") or _v(article,"source_url","")))
        prepared = prepare_article_media(
            scoped_layout,
            fallback,
            title=str(_v(article, "title", "") or ""),
            # Relevance evidence must be source-owned. AI-written final text
            # cannot justify an unrelated source image by mentioning its subject.
            article_text=str(_v(article, "raw_text", "") or "")[:12000],
            source_url=str(_v(article, "canonical_source_url", "") or _v(article, "source_url", "") or ""),
            marketing_context=marketing_context,
            excluded_urls=excluded_urls,
        )
        video_link = str(getattr(prepared, "video_link", "") or "")
        from ..video_recovery_2381 import central_video_signal
        # Only a primary player accepted by the source classifier supplies a
        # footer. Never promote secondary links from raw layout.
        drop_reasons = tuple(sorted(dict(getattr(prepared, "drop_reasons", {}) or {}).items()))

        # Preserve source order for body/gallery media. Iframe embeds are links, not
        # uploadable Telegram media; their preview is appended separately.
        candidates = []
        featured = getattr(prepared, "featured", None)
        body = list(getattr(prepared, "body", []) or [])
        video_preview = getattr(prepared, "video_preview", None)
        if featured is not None:
            candidates.append(featured)
        candidates.extend(body)
        if video_preview is not None:
            candidates.append(video_preview)
        # Compatibility for older test/runtime adapters that expose only telegram_hero.
        if not candidates:
            hero = getattr(prepared, "telegram_hero", None)
            if hero is not None:
                candidates.append(hero)

        # 2.3.8: two different logo stories from Creative Bloq published the
        # same unrelated second visual. For single-brand identity news, keep
        # only the image independently bound to THIS source article; preserve
        # explicit schema-verified galleries and all ordinary story galleries.
        from .logo_media_provenance_238 import choose_identity_story_media_238
        candidates, logo_media_dropped = choose_identity_story_media_238(
            candidates,
            title=str(_v(article, "title", "") or ""),
            raw_text=str(_v(article, "raw_text", "") or ""),
            source_kind=raw.source_kind,
        )
        if logo_media_dropped:
            counts = dict(drop_reasons)
            counts["identity_story_unproven_extra_238"] = (
                counts.get("identity_story_unproven_extra_238", 0) + logo_media_dropped
            )
            drop_reasons = tuple(sorted(counts.items()))

        from ..source_media_2357 import choose_editorial_media
        # Do not discard the last independently proven candidate just because
        # an unproven image ranks higher. The final exact gate remains mandatory.
        # Legacy/partial delivery can retain the original ranking for reconciliation.
        proof_keys = {(k,u) for k,u,_ in raw.provenance}
        if prefer_provenance and raw.source_kind != "telegram" and proof_keys:
            from ..media_provenance_2414 import asset_key
            proven = [x for x in candidates if x is not None and asset_key(x.kind,x.url) in proof_keys]
            dropped = len(candidates)-len(proven)
            if dropped:
                counts = dict(drop_reasons)
                counts["unproven_before_lead_2418"] = dropped
                drop_reasons = tuple(sorted(counts.items()))
            candidates = proven
        original_candidate_count = len(candidates)
        validated_images = [x for x in candidates if x.kind == "image"]
        lead = choose_editorial_media(candidates,
            str(_v(article, "title", "") or ""),
            str(_v(article, "raw_text", "") or ""))
        if masspop and not gallery_mode:
            prepared_gallery = selected_gallery(
                [x for x in candidates if getattr(x, "gallery", False)],
                proof_keys, limit=24)
            if len(prepared_gallery) >= 2:
                gallery_mode = True
                gallery_detected = True
                gallery_items_found = max(gallery_items_found, len(prepared_gallery))
        if masspop and gallery_mode:
            images = selected_gallery(candidates, proof_keys, essential=gallery_required, limit=24)
            gallery_items_found = max(gallery_items_found, len(images))
            # Only independently proven, story-relevant prepared video can
            # accompany the gallery. No promotion of secondary recommendations.
            from ..source_media_2357 import video_has_story_proof
            title = str(_v(article, "title", "") or "")
            source = str(_v(article, "raw_text", "") or "")
            videos = [x for x in candidates if x.kind == "video" and
                      video_has_story_proof(x,title,source)]
            # Existing player integrity and downloader are still mandatory.
            # A primary scoped embed is added without dropping photographs.
            from ..video_links import canonical_video_url
            player = getattr(prepared, 'primary_video', None)
            if not videos and player is not None and player.kind == 'iframe':
                player_url = canonical_video_url(player.url)
                if player_url and player_url == canonical_video_url(video_link) and ("video",player_url) in proof_keys:
                    videos = [MediaItem('video', player_url)]
            # Preserve the existing single-album cap; reserve a central video
            # slot even if its exact source must be recovered later.
            reserved = max(int(raw.central_source_video), min(len(videos), 8 if len(images)>=2 else 9))
            slots = 10 - reserved
            gallery_required = gallery_required or len(images)>=2
            if gallery_required or videos:
                candidates = videos[:reserved] + images[:slots]
                gallery_detected = bool(images or gallery_required)
                omitted = max(0,len(images)-slots)+max(0,len(videos)-reserved)
                if omitted:
                    counts = dict(drop_reasons)
                    counts["single_captioned_album_limit_2430"] = omitted
                    drop_reasons = tuple(sorted(counts.items()))
            else:
                candidates = lead
        elif gallery_mode and (gallery_required or not any(x.kind == 'video' for x in lead)):
            images = selected_gallery(candidates, proof_keys, essential=gallery_required)
            gallery_items_found = max(gallery_items_found, len(images), sum(x.kind=="image" for x in raw.items) if gallery_required else 0)
            if gallery_required or len(images)>=2:
                candidates = images
                gallery_detected = True
            else:
                candidates = lead
        else:
            candidates = lead
            if any(x.kind=='video' for x in lead): gallery_required=False
        if any(x.kind == "video" for x in candidates) and validated_images and not gallery_required:
            photo = choose_editorial_media(validated_images, str(_v(article, "title", "")), str(_v(article, "raw_text", "")))
            fallback_items = tuple(MediaItem(x.kind, x.url) for x in photo[:1])
        if original_candidate_count > len(candidates):
            counts = dict(drop_reasons)
            counts["source_media_selection_2430" if masspop else "single_lead_selection_2357"] = original_candidate_count - len(candidates)
            drop_reasons = tuple(sorted(counts.items()))
        if gallery_required:
            video_link = ""
        # Direct video and secondary embed need not depict the same thing.
        # Do not attach a secondary player as if it were the selected video.
        if any(x.kind == "video" for x in candidates):
            video_link = ""
        elif candidates and not any(x.kind == "image" and getattr(x, "context", "") == "youtube video preview" for x in candidates):
            if not (getattr(prepared, "primary_video", None) is not None and
                    getattr(prepared.primary_video, "kind", "") == "iframe"):
                video_link = ""
        # A source-owned accepted player is a real upload candidate, not an image
        # or a fabricated direct URL. Downloader validates bytes separately.
        from ..video_links import canonical_video_url
        player = getattr(prepared, 'primary_video', None)
        if not gallery_required and not any(x.kind=='video' for x in candidates) and player is not None and player.kind=='iframe':
            player_url = canonical_video_url(player.url)
            if (player_url and player_url == canonical_video_url(video_link)
                    and (not prefer_provenance or not proof_keys or ("video",player_url) in proof_keys)):
                candidates = [MediaItem('video',player_url)]
                fallback_items = ()
        seen: set[str] = set()
        for item in candidates:
            if item is None or item.kind not in {"image", "video"} or not item.url:
                continue
            key = media_identity(item.kind, item.url)
            if key in seen:
                continue
            seen.add(key)
            chosen.append(MediaItem(item.kind, item.url))
            if len(chosen) >= 24:
                break
    except Exception as exc:
        # A classifier crash must not silently look like an article with no
        # source artwork. Fail closed on image selection but retain a reason.
        chosen = []
        validation_error = f"{type(exc).__name__}: {str(exc)[:300]}"
        from .loghub import event
        event("media", "web media validation failed", level=40,
              article_id=int(_v(article, "id", 0) or 0),
              raw_media_count=raw.count, error=validation_error)

    return MediaBundle(
        items=tuple(chosen),
        source_kind=raw.source_kind,
        source_message_ids=raw.source_message_ids,
        stitched=False,
        declared_media_count=len(chosen),
        source_media_count=len(chosen),
        video_link=video_link,
        video_links=(video_link,) if video_link else (),
        gallery_detected=gallery_detected,
        gallery_items_found=gallery_items_found,
        gallery_items_kept=sum(x.kind=="image" for x in chosen) if gallery_detected else 0,
        video_embed_count=video_embed_count,
        web_media_source=raw.web_media_source,
        extracted_media_count=raw.count,
        filtered_media_count=max(0, raw.count - len(chosen)),
        media_validation_error=validation_error,
        drop_reasons=drop_reasons,
        video_fallback_items=fallback_items,
        provenance=raw.provenance,central_source_video=raw.central_source_video,
        gallery_required_2422=gallery_required,
    )

def media_asset_keys(values: Any) -> set[str]:
    """Canonical asset keys (one per uploaded image/video) for media values.

    Accepts a media_json string or an iterable of encoded media values. Used to
    remember which source assets a READY article already tried, so a re-poll of
    the same assets cannot reset publication backoff (2.2.3).
    """
    from ..media import canonical_asset_key, decode_media
    if isinstance(values, str):
        try:
            values = json.loads(values or "[]")
        except Exception:
            values = []
    keys: set[str] = set()
    for value in values if isinstance(values, (list, tuple, set)) else []:
        parsed = valid_public_media(str(value or ""))
        if parsed:
            keys.add(canonical_asset_key(parsed[1]))
    return keys


def media_required(channel: ChannelConfig) -> bool:
    return channel.policy.normalized_media_policy() == "required"


def processing_media_gate(channel: ChannelConfig, article: Mapping[str, Any] | Any) -> tuple[bool, str]:
    raw = build_media_bundle(article)
    # RC108+ product rule: media integrity is diagnostic/enrichment only. Missing,
    # stale or not-yet-hydrated media must never prevent text processing/publication.
    if channel.policy.normalized_media_policy() == "optional":
        return True, "OK"
    if raw.source_kind == "telegram":
        video_recovery = ""
        video_seen = False
        try:
            layout = json.loads(str(_v(article, "article_layout_json", "{}") or "{}"))
            tg = layout.get("telegram") if isinstance(layout, dict) else None
            filter_version = int(tg.get("media_filter_version") or 0) if isinstance(tg, dict) else 0
            if isinstance(tg, dict):
                video_recovery = str(tg.get("video_recovery") or "").strip().casefold()
                video_seen = bool(tg.get("video_attachment_seen")) or video_recovery in {
                    "direct_video", "exact_post_video", "poster_fallback", "no_video"
                }
        except Exception:
            filter_version = 0
        if filter_version < 3:
            return False, "TELEGRAM_MEDIA_REFRESH_REQUIRED"
        has_video = any(item.kind == "video" for item in raw.items)
        if video_seen and not has_video and video_recovery in {"poster_fallback", "no_video"}:
            # RC69 media-integrity invariant: if Telegram says the source item is a
            # video, a poster screenshot is not equivalent media. Hold the item and
            # retry source hydration instead of publishing the screenshot or naked text.
            return False, "TELEGRAM_VIDEO_PENDING"
    if channel.mode != ChannelMode.MONITORING or not media_required(channel):
        return True, "OK"
    if raw.count:
        return True, "OK"
    return False, "MEDIA_REQUIRED"


def source_message_video_gate(article: Mapping[str, Any] | Any) -> tuple[bool, str]:
    """Check API-only source videos by size before any AI spending."""
    from ..telegram_source_video import MAX_BYTES, SourceVideoError, parse_source_video, source_video_size
    from .loghub import event
    for item in build_media_bundle(article).items:
        if item.kind != "video" or parse_source_video(item.url) is None:
            continue
        try:
            size = source_video_size(item.url)
        except SourceVideoError as exc:
            event("media", "source message video not readable", level=30, source_url=item.url, code=str(exc))
            return False, "TELEGRAM_VIDEO_PENDING"
        event("media", "source message video size checked", source_url=item.url,
              size_mb=round(size / 1_000_000, 1), accepted=size <= MAX_BYTES)
        if size > MAX_BYTES:
            return False, "TELEGRAM_SOURCE_VIDEO_TOO_LARGE"
    return True, "OK"


def media_bundle_complete(bundle: MediaBundle) -> bool:
    return bundle.source_media_count <= bundle.count
