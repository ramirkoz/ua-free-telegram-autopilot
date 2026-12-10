"""Preflight required source-owned media AFTER selection, BEFORE paid writer.

This is the existing publication media safety gate shifted earlier for eligible
editorial stories. It must never synthesize imagery or degrade to text-only.
"""
from __future__ import annotations

from typing import Any

from .domain import ChannelMode
from .loghub import event


class MediaPreflightPending(RuntimeError):
    pass


def ensure_media_for_editorial_writer(store: Any, channel: Any, article: Any) -> Any:
    if channel.mode != ChannelMode.EDITORIAL or channel.policy.normalized_media_policy() != 'required':
        return article
    from .media_pipeline import build_publication_media_bundle
    from .publisher import Publisher
    from .editorial_pipeline_24 import central_video_intent
    from ..video_recovery_2381 import central_video_signal
    from .editorial_core_24 import field
    source_url=str(article['canonical_source_url'] or article['source_url'] or '')
    # Same recurring-asset exclusions as delivery; no paid Writer on known
    # central-video miss. Only verified direct video or canonical scoped link.
    recurring = store.recurrent_web_media_urls(int(article['id'])) if hasattr(store,'recurrent_web_media_urls') else set()
    prepared=build_publication_media_bundle(channel,article,excluded_urls=recurring) if recurring else build_publication_media_bundle(channel,article)
    intent=central_video_intent(store,channel,article)
    title,raw=str(field(article,'title')),str(field(article,'raw_text'))
    central = central_video_signal(title,'') or (intent if intent is not None else central_video_signal(title,raw))
    def usable(b):
        return bool(not getattr(b,"media_validation_error", "") and b.count and (not central or any(x.kind=='video' for x in b.items) or b.video_link or b.video_links))
    if usable(prepared): return article
    publisher=Publisher(store)
    updated,bundle,outcome=article,prepared,'central_video_missing' if central else 'filtered_by_media_policy'
    if not bundle.count:
        updated,bundle,outcome=publisher._recover_missing_source_media(channel,article,source_url,excluded_urls=recurring)
    if central and not usable(bundle):
        bundle=publisher._recover_expected_video_2374(channel,updated,source_url,bundle,recurring)
        if not usable(bundle): outcome='central_video_missing'
    if not usable(bundle):
        event('media','2.3.27 editorial media preflight deferred before paid writer',
              channel_id=int(channel.id),article_id=int(article['id']),
              outcome=outcome, drop_reasons=dict(getattr(bundle,"drop_reasons",()) or ()), video_embed_count=int(getattr(bundle,"video_embed_count",0) or 0), paid_writer_skipped=True,
              no_media_policy_bypass=True)
        raise MediaPreflightPending(f'MEDIA_PREWRITE: {outcome}')
    event('media','2.3.27 editorial media validated before writer',
          channel_id=int(channel.id),article_id=int(article['id']),
          media_count=bundle.count,outcome=outcome)
    return updated
