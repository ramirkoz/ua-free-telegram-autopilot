"""Exact-page recovery, no arbitrary search, no external network/Telegram writes."""
import json
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import pytest
from telegram_autopilot.browser_media_249 import discover_in_html, _launch, _context, discover
from telegram_autopilot.article_extractor import extract_article_content
from telegram_autopilot.v2.domain import ChannelConfig, ChannelPolicy, EditorialRuntimeProfile
from telegram_autopilot.v2.publisher import Publisher
from telegram_autopilot.v2.media_pipeline import MediaBundle, MediaItem
from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer,MediaPreflightPending
from telegram_autopilot.media_engine_246 import MediaEngineError
TITLE='Director Nez Takes Us Inside Steve Buscemi’s ‘World of Tanks’ Xmas Extravaganza'
URL='https://musebyclios.com/gaming/director-nez-takes-us-inside-steve-buscemis-world-of-tanks-xmas-extravaganza/'
PLAYER='https://www.youtube.com/watch?v=0XRUHWj8f5M'
OTHER='https://www.youtube.com/embed/ABCDEFGHIJK'
EMBED='https://www.youtube.com/embed/0XRUHWj8f5M'
BODY='The wild World of Tanks film with Steve Buscemi has stormed into the Christmas ad season. The 11-minute spectacle follows Coldstone, a reporter investigating a conspiracy.'

def html(inside, title=TITLE, extra='',canonical=URL):
 return f'<html><head><title>{title}</title><link rel="canonical" href="{canonical}"></head><body><main><article><h1>{title}</h1><p>{BODY}</p>{inside}</article>{extra}</main></body></html>'

@pytest.mark.parametrize('widget',[f'<iframe data-iframe-src="{EMBED}"></iframe>',f'<div class="video-player" data-player-url="{EMBED}"></div>', '<div class="lazy-youtube" data-youtube-id="0XRUHWj8f5M"></div>',f'<div class="video-player" data-embed-code="&lt;iframe src=&quot;{EMBED}&quot;&gt;&lt;/iframe&gt;"></div>'])
def test_widgets(widget):
 assert discover_in_html(html(widget+f'<div class="related-posts"><iframe src="{OTHER}"></iframe></div>'),URL,TITLE)==(PLAYER,'FOUND')

@pytest.mark.parametrize('inner,extra,reason',[(f'<iframe src="{EMBED}"></iframe><iframe src="{OTHER}"></iframe>','','AMBIGUOUS_PLAYERS'),(f'<a href="{EMBED}">other film</a>','','NO_SCOPED_PLAYER'),('',f'<article><iframe src="{EMBED}"></iframe></article>','NO_SCOPED_PLAYER'),(f'<div class="sidebar"><iframe src="{EMBED}"></iframe></div>','','NO_SCOPED_PLAYER'),('<iframe src="https://evil.example/watch?v=0XRUHWj8f5M"></iframe>','','NO_SCOPED_PLAYER')])
def test_reject_foreign(inner,extra,reason):assert discover_in_html(html(inner,extra=extra),URL,TITLE)==('',reason)

def test_identity():
 assert discover_in_html(html(f'<iframe src="{EMBED}"></iframe>',title='Unrelated other article'),URL,TITLE)[1]=='HEADLINE_UNVERIFIED'
 assert discover_in_html(html('',canonical='https://example.org/other'),URL,TITLE)[1]=='IDENTITY_MISMATCH'
 assert discover_in_html(html(''),URL,TITLE,final_url='https://musebyclios.com/other/')[1]=='IDENTITY_MISMATCH'

def test_missing_engine():
 with patch('telegram_autopilot.browser_media_249._installed',return_value=None):assert discover(URL,TITLE)==('','BROWSER_ENGINE_NOT_INSTALLED')

def test_real_browser_dynamic():
 # Local fixture rendered in real Chromium. No publisher site or YouTube request.
 chromium=Path('/usr/bin/chromium')
 if not chromium.exists(): pytest.skip('Linux Chromium fixture not available')
 sync_playwright=pytest.importorskip("playwright.sync_api").sync_playwright
 with sync_playwright() as pw:
  with _launch(pw,executable_path=chromium) as browser:
   ctx=_context(browser);ctx.route('**/*',lambda route:route.abort())
   p=ctx.new_page();p.set_content(html('<div id="dynamic"></div>'))
   assert discover_in_html(p.content(),URL,TITLE)[0]==''
   p.evaluate('(src) => {const x=document.createElement("iframe");x.setAttribute("data-src",src);document.querySelector("#dynamic").append(x)}',EMBED)
   assert discover_in_html(p.content(),URL,TITLE)==(PLAYER,'FOUND')
   ctx.close()

def article():return dict(id=133200,title=TITLE,raw_text=BODY,canonical_source_url=URL,source_url=URL,article_layout_json='{}',media_json='[]')
def channel():return ChannelConfig(2,'ПРОДАНО!','',editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL,policy=ChannelPolicy(media_policy='required'))

def test_real_gate_browser_to_bundle():
 a=article(); c=channel(); b=MediaBundle(())
 with patch('telegram_autopilot.collector.hydrate_article_page',return_value=SimpleNamespace(title=TITLE,article_layout_json='{}',media_urls=[])),patch('telegram_autopilot.v2.editorial_pipeline_24.requires_central_video',return_value=True),patch('telegram_autopilot.browser_media_249.discover',return_value=(PLAYER,'FOUND')),patch('telegram_autopilot.player_integrity_2412.check_player',return_value=("Steve Buscemi World of Tanks Christmas film","PASS")),patch('telegram_autopilot.media_pipeline._youtube_preview',return_value=None):
  out=Publisher(object())._recover_expected_video_2374(c,a,URL,b,set());assert out.items==(MediaItem('video',PLAYER),),out
  # Recurrent asset exclusion is still active.
  assert not Publisher(object())._recover_expected_video_2374(c,a,URL,b,{PLAYER}).count

def test_no_identity_bypass():
 a=article();a['article_layout_json']='{"article_identity":{"status":"MISMATCH"}}'
 with patch('telegram_autopilot.collector.hydrate_article_page',return_value=SimpleNamespace(title=TITLE,article_layout_json=a['article_layout_json'],media_urls=[])),patch('telegram_autopilot.v2.editorial_pipeline_24.requires_central_video',return_value=True),patch('telegram_autopilot.browser_media_249.discover') as probe:
  assert not Publisher(object())._recover_expected_video_2374(channel(),a,URL,MediaBundle(()),set()).count
  probe.assert_not_called()

@pytest.mark.parametrize('ok',[True,False])
def test_prewriter_uses_real_recovery(ok):
 a=article();c=channel(); b=MediaBundle(())
 with patch('telegram_autopilot.collector.hydrate_article_page',return_value=SimpleNamespace(title=TITLE,article_layout_json='{}',media_urls=[])),patch('telegram_autopilot.v2.editorial_pipeline_24.requires_central_video',return_value=True),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=True),patch('telegram_autopilot.browser_media_249.discover',return_value=(PLAYER,'FOUND')),patch('telegram_autopilot.player_integrity_2412.check_player',return_value=("Steve Buscemi World of Tanks Christmas film","PASS")),patch('telegram_autopilot.media_pipeline._youtube_preview',return_value=None),patch.object(Publisher,'_recover_missing_source_media',return_value=(a,b,'no_source_media')),patch('telegram_autopilot.media_engine_246.download_player',return_value=b'video',side_effect=None if ok else MediaEngineError('DOWNLOAD_FAILED')) as dl:
  if ok:assert ensure_media_for_editorial_writer(object(),c,a)==a
  else:
   with pytest.raises(MediaPreflightPending):ensure_media_for_editorial_writer(object(),c,a)
  dl.assert_called_once_with(PLAYER)

def test_static_lazy_video():
 title='World of Tanks Christmas short film'
 e=extract_article_content(html(f'<div class="video-player" data-player-url="{EMBED}"></div>',title=title),URL)
 assert PLAYER in json.loads(e.layout_json)['video_links']

def test_static_recovery_never_copies_article_title_into_evidence():
    title='World of Tanks Christmas short film'
    e=extract_article_content(html(f'<div class="video-player" data-player-url="{EMBED}"></div>',title=title),URL)
    layout=json.loads(e.layout_json)
    players=[x for x in layout['blocks'] if x.get('kind')=='iframe' and x.get('url')==PLAYER]
    assert players
    assert all(x.get('alt')!=title and x.get('context')!=title for x in players)
