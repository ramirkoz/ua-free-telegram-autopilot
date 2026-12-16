"""Preflight required source-owned media AFTER selection, BEFORE paid writer.

This is the existing publication media safety gate shifted earlier for eligible
editorial stories. It must never synthesize imagery or degrade to text-only.
"""
from __future__ import annotations

from typing import Any

from .domain import ChannelMode
from .loghub import event


class MediaPreflightPending(RuntimeError):
    @property
    def retry_seconds(self):
        detail=str(self)
        if any(code in detail for code in ('ACCESS_RESTRICTED','HTTP_403','RATE_LIMIT','VIDEO_UNAVAILABLE','NOT_INSTALLED')):
            return 3600
        if any(code in detail for code in ('BUSY','RETRY_COOLDOWN')):
            return 600
        return 1200


def ensure_media_for_editorial_writer(store: Any, channel: Any, article: Any) -> Any:
    if channel.mode != ChannelMode.EDITORIAL or channel.policy.normalized_media_policy() != 'required':
        return article
    from .media_pipeline import build_publication_media_bundle
    from .publisher import Publisher
    from .editorial_pipeline_24 import central_video_intent
    from ..video_recovery_2381 import central_video_signal
    from .editorial_core_24 import field
    source_url=str(field(article,'canonical_source_url') or field(article,'source_url') or '')
    # Same recurring-asset exclusions as delivery; no paid Writer on known
    # central-video miss. Only verified direct video or canonical scoped link.
    recurring = store.recurrent_web_media_urls(int(article['id'])) if hasattr(store,'recurrent_web_media_urls') else set()
    prepared=build_publication_media_bundle(channel,article,excluded_urls=recurring) if recurring else build_publication_media_bundle(channel,article)
    from ..media_provenance_2414 import filter_bundle
    prepared=filter_bundle(prepared,recurring)
    intent=central_video_intent(store,channel,article)
    title,raw=str(field(article,'title')),str(field(article,'raw_text'))
    central = central_video_signal(title,raw) or intent is True or getattr(prepared,"central_source_video",False)
    from ..visual_story_2422 import gallery_incomplete
    attempted_players = {}
    player_errors = {}
    def usable(b):
        if getattr(b,"media_validation_error", "") or not b.count or (not central and gallery_incomplete(b)): return False
        if not central: return True
        from ..video_links import canonical_video_url
        from ..media_engine_246 import download_player, MediaEngineError
        for x in b.items:
            if x.kind!='video': continue
            player=canonical_video_url(x.url)
            if not player: return True  # existing direct-file validation still required at publish
            if player not in attempted_players:
                try:
                    from ..player_integrity_2412 import check_player
                    _, verdict = check_player(player, title)
                    event('media','2412 prewriter player semantic gate',article_id=int(article['id']),state=verdict)
                    if verdict != 'PASS': raise MediaEngineError(verdict)
                    download_player(player); attempted_players[player]=True
                except MediaEngineError as exc:
                    attempted_players[player]=False
                    import re
                    code=str(exc).split(':',1)[0]
                    player_errors[player]=code if re.fullmatch(r'MEDIA_ENGINE_[A-Z0-9_]{1,60}',code) else 'MEDIA_ENGINE_PROCESS_FAILED'
                    event('media','246 player prewriter unavailable',article_id=int(article['id']),reason=player_errors[player])
            if attempted_players[player]: return True
        return False
    if usable(prepared): return article
    publisher=Publisher(store)
    updated,bundle,outcome=article,prepared,'central_video_missing' if central else 'filtered_by_media_policy'
    if not bundle.count or (not central and gallery_incomplete(bundle)):
        updated,bundle,outcome=publisher._recover_missing_source_media(channel,article,source_url,excluded_urls=recurring,force_provenance=True)
        bundle=filter_bundle(bundle,recurring)
    if central and not usable(bundle):
        bundle=publisher._recover_expected_video_2374(channel,updated,source_url,bundle,recurring)
        if not usable(bundle): outcome='central_video_missing' if not player_errors else 'central_video_download_failed:'+','.join(sorted(set(player_errors.values())))
    if not usable(bundle):
        if not central and gallery_incomplete(bundle): outcome="gallery_incomplete_2422"
        event('media','2.3.27 editorial media preflight deferred before paid writer',
              channel_id=int(channel.id),article_id=int(article['id']),
              outcome=outcome, drop_reasons=dict(getattr(bundle,"drop_reasons",()) or ()), video_embed_count=int(getattr(bundle,"video_embed_count",0) or 0), paid_writer_skipped=True,
              no_media_policy_bypass=True)
        raise MediaPreflightPending(f'MEDIA_PREWRITE: {outcome}')
    event('media','2.3.27 editorial media validated before writer',
          channel_id=int(channel.id),article_id=int(article['id']),
          media_count=bundle.count,outcome=outcome)
    return updated
