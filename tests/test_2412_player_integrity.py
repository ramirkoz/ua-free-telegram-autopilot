"""Incident #2544 regression: scope is not proof; no live calls."""
import hashlib
import json
import time
from types import SimpleNamespace
from collections import OrderedDict
from unittest.mock import patch
from pathlib import Path
import pytest
from telegram_autopilot.player_integrity_2412 import metadata_verdict, check_player, check_prepared_player
from telegram_autopilot import player_integrity_2412 as gate, media_engine_246 as engine

SANDVIK = "Where no man has gone before: Sandvik underground drill has a robot captain"
LUCID = "Electrek Podcast: Lucid vehicle range"
BAD = "https://www.youtube.com/watch?v=4JZxIa_J3es"
GOOD = "https://www.youtube.com/watch?v=0XRUHWj8f5M"
MUSE = "Director Nez Takes Us Inside Steve Buscemi’s World of Tanks Xmas Extravaganza"

@pytest.mark.parametrize("article,media,expected", [
    (SANDVIK,LUCID,"MEDIA_ENGINE_SEMANTIC_UNVERIFIED"),
    (SANDVIK,"Sandvik autonomous underground drill robot","PASS"),
    (MUSE,"Steve Buscemi World of Tanks Christmas film","PASS"),
    ("Apple introduces a new iPhone","Arsenal Cannon Scarf","MEDIA_ENGINE_SEMANTIC_UNVERIFIED"),
    (SANDVIK,"Official video","MEDIA_ENGINE_SEMANTIC_UNKNOWN"),
])
def test_metadata(article,media,expected):
    assert metadata_verdict(article,media)==expected

def test_same_player_not_global_approval():
    with patch.object(gate,"_provider_title",return_value=(LUCID,"PASS")):
        assert check_player(BAD,SANDVIK)[1]=="MEDIA_ENGINE_SEMANTIC_UNVERIFIED"
        assert check_player(BAD,"Lucid vehicle range test")[1]=="PASS"

def test_provider_identity_mismatch():
    with patch.object(gate,"_META",OrderedDict()), patch.object(engine,"_installed",return_value=Path(".")), patch.object(engine,"_run",return_value=json.dumps({"id":"0XRUHWj8f5M","webpage_url":GOOD,"title":SANDVIK}).encode()):
        assert check_player(BAD,SANDVIK)[1]=="MEDIA_ENGINE_METADATA_IDENTITY_MISMATCH"

def test_prepared_digest_and_article_revalidation():
    data=b"example"; item=SimpleNamespace(source_url=GOOD,data=data,digest=hashlib.sha256(data).hexdigest())
    with patch.object(engine,"_CACHE",{GOOD:(time.monotonic(),data)}),patch.object(engine,"_PROOF",{GOOD:(item.digest,"Steve Buscemi World of Tanks Christmas film")}):
        assert check_prepared_player(item,MUSE)=="PASS"
        assert check_prepared_player(item,SANDVIK)=="MEDIA_ENGINE_SEMANTIC_UNVERIFIED"
        item.data=b"different"
        assert check_prepared_player(item,MUSE)=="MEDIA_ENGINE_PREPARED_DIGEST_MISMATCH"
    with patch.object(engine,"_CACHE",{}),patch.object(engine,"_PROOF",{GOOD:(item.digest,"Steve Buscemi World of Tanks Christmas film")}):
        item.data=data
        assert check_prepared_player(item,MUSE)=="MEDIA_ENGINE_PREPARED_RECEIPT_MISSING"

def test_browser_candidate_never_fabricates_article_title():
    from telegram_autopilot.v2.publisher import Publisher
    from telegram_autopilot.v2.media_pipeline import MediaBundle
    from telegram_autopilot.v2.domain import ChannelConfig, ChannelPolicy, EditorialRuntimeProfile
    url="https://electrek.co/2026/12/11/where-no-man-has-gone-before-sandvik-underground-drill-has-a-robot-captain/"
    article=dict(id=133992,title=SANDVIK,raw_text=SANDVIK,canonical_source_url=url,source_url=url,article_layout_json="{}",media_json="[]")
    channel=ChannelConfig(1,"CTRL+UA","",editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL,policy=ChannelPolicy(media_policy="required"))
    with patch("telegram_autopilot.collector.hydrate_article_page",return_value=SimpleNamespace(title=SANDVIK,article_layout_json="{}",media_urls=[])),patch("telegram_autopilot.v2.editorial_pipeline_24.requires_central_video",return_value=True),patch("telegram_autopilot.browser_media_249.discover",return_value=(BAD,"FOUND")),patch.object(gate,"_provider_title",return_value=(LUCID,"PASS")):
        assert not Publisher(object())._recover_expected_video_2374(channel,article,url,MediaBundle(()),set()).count

def test_unverified_player_never_downloaded_before_writer():
    from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer,MediaPreflightPending
    from telegram_autopilot.v2.media_pipeline import MediaBundle,MediaItem
    from telegram_autopilot.v2.domain import ChannelMode
    article=dict(id=133992,title=SANDVIK,raw_text=SANDVIK,source_url="https://electrek.co/story")
    channel=SimpleNamespace(id=1,mode=ChannelMode.EDITORIAL,policy=SimpleNamespace(normalized_media_policy=lambda:"required"))
    bundle=MediaBundle((MediaItem("video",BAD),),video_link=BAD,provenance=(("video",BAD,"ARTICLE_PLAYER"),))
    with patch("telegram_autopilot.v2.media_pipeline.build_publication_media_bundle",return_value=bundle),patch("telegram_autopilot.v2.editorial_pipeline_24.central_video_intent",return_value=True),patch("telegram_autopilot.v2.publisher.Publisher") as pub,patch.object(gate,"_provider_title",return_value=(LUCID,"PASS")),patch.object(engine,"download_player") as dl:
        pub.return_value._recover_expected_video_2374.return_value=bundle
        with pytest.raises(MediaPreflightPending,match="MEDIA_ENGINE_SEMANTIC_UNVERIFIED"):
            ensure_media_for_editorial_writer(object(),channel,article)
        dl.assert_not_called()
