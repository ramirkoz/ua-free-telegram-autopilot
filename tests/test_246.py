"""MediaEngine regression fixtures. No live network or Telegram writes."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from telegram_autopilot.article_extractor import extract_article_content
from telegram_autopilot.article_scope_246 import isolate
from telegram_autopilot.video_recovery_2381 import central_video_signal
from telegram_autopilot.v2.media_pipeline import build_publication_media_bundle, MediaItem, MediaBundle
from telegram_autopilot.v2.domain import ChannelConfig,ChannelPolicy,EditorialRuntimeProfile,ChannelMode
from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer, MediaPreflightPending
from telegram_autopilot.media_engine_246 import validate_file,download_player,MediaEngineError
from telegram_autopilot.v2.editorial_policy_244 import regional_reason
from telegram_autopilot.v2.editorial_policy_245 import copy_issue
PLAYER='https://www.youtube.com/watch?v=abcdefghijk'
TITLE='Apple’s Latest Accessibility Film Reigns as the Week’s Best Work'
URL='https://musebyclios.com/advertising/apple-film/'
HTML=f'''<html><head><title>{TITLE}</title></head><body><main><article><h1>{TITLE}</h1><p>Apple released a two-minute advertising film about parents with disabilities.</p><iframe src="https://www.youtube.com/embed/abcdefghijk"></iframe><div class="related-posts"><article><h2>Arsenal Cannon Scarf</h2><img src="https://cdn.example.com/Arsenal-Cannon-Scarf.jpg" alt="Arsenal Cannon Scarf"></article></div></article></main></body></html>'''

def article():
    e=extract_article_content(HTML,URL)
    return dict(id=133033,title=TITLE,raw_text=e.text,source_url=URL,canonical_source_url=URL,article_layout_json=e.layout_json,media_json=json.dumps(e.media_urls))

def test_isolated_dom():
    clean,ok=isolate(HTML,URL);assert ok and 'Arsenal' not in clean
    a=article(); layout=json.loads(a['article_layout_json']);assert layout['dom_scope_246']
    assert PLAYER in layout['video_links'];assert 'Arsenal' not in a['raw_text'];assert 'Arsenal' not in a['media_json']

@pytest.mark.parametrize('title',['Apple’s Latest Accessibility Film Reigns as the Week’s Best Work','Charming Pixar Artist Short ‘Puzzling’ Reveals Where All the Missing Puzzle Pieces Go','New animated short','Short film about a family'])
def test_central_title(title):assert central_video_signal(title,'')

@pytest.mark.parametrize('title',['Film camera restored after a century','New video game engine','Video card launch'])
def test_non_video_title(title):assert not central_video_signal(title,'')

def test_bundle_real_accepted_player():
    c=ChannelConfig(2,'ПРОДАНО!','',editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL,policy=ChannelPolicy(media_policy='required'))
    with patch('telegram_autopilot.media_pipeline._youtube_preview',return_value=None):
        b=build_publication_media_bundle(c,article())
    assert not b.media_validation_error,b.media_validation_error
    assert b.items==(MediaItem('video',PLAYER),)

def test_actual_telegram_adapter_uses_bytes():
    from telegram_autopilot.telegram import prepare_telegram_media
    data=b'fixture actual bytes from mocked verified downloader'
    with patch('telegram_autopilot.media_engine_246.download_player',return_value=data) as mock,patch('telegram_autopilot.telegram.fetch_url',side_effect=AssertionError('no HTML as MP4')):
        m=prepare_telegram_media('video|'+PLAYER)
    mock.assert_called_once_with(PLAYER)
    assert m.kind=='video' and m.data==data and m.digest==hashlib.sha256(data).hexdigest()

@pytest.mark.parametrize('available',[True,False])
def test_player_prewriter(available):
    a=article();c=SimpleNamespace(id=2,mode=ChannelMode.EDITORIAL,policy=SimpleNamespace(normalized_media_policy=lambda:'required'))
    b=MediaBundle((MediaItem('video',PLAYER),),video_link=PLAYER,provenance=(('video',PLAYER,'ARTICLE_PLAYER'),))
    with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=b),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=True),patch('telegram_autopilot.v2.publisher.Publisher') as pub,patch('telegram_autopilot.player_integrity_2412.check_player',return_value=('Apple Accessibility Film','PASS')),patch('telegram_autopilot.media_engine_246.download_player',side_effect=None if available else MediaEngineError('missing tools'),return_value=b'mp4') as dl:
        pub.return_value._recover_expected_video_2374.return_value=b
        if available: assert ensure_media_for_editorial_writer(object(),c,a)==a
        else:
            with pytest.raises(MediaPreflightPending):ensure_media_for_editorial_writer(object(),c,a)
        assert dl.call_count==1

@pytest.mark.parametrize('url',['https://evil.example/watch?v=abcdefghijk','https://www.youtube.com/playlist?list=1','https://youtu.be/abcdefghijk','https://127.0.0.1/video'])
def test_reject_unverified_player(url):
    with pytest.raises(MediaEngineError,match='UNVERIFIED_PLAYER'):download_player(url)

def test_ffprobe_real_local_file(tmp_path):
    ffmpeg,ffprobe=shutil.which('ffmpeg'),shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:pytest.skip('system FFmpeg/FFprobe not installed')
    dst=tmp_path/'clip.mp4'
    subprocess.run([ffmpeg,'-v','error','-f','lavfi','-i','color=c=blue:s=64x64:d=1','-f','lavfi','-i','sine=frequency=440:duration=1','-c:v','libx264','-c:a','aac','-shortest',str(dst)],check=True,timeout=20)
    validate_file(dst,Path(ffprobe))
    dst.write_bytes(b'not a real video file')
    with pytest.raises(MediaEngineError):validate_file(dst,Path(ffprobe))

def test_dangling_link():
    assert copy_issue({},'На ялинці має бути бирка або етикетка: код можна перевірити на Попросіть у продавця чек.')=='EDITORIAL_DANGLING_URL_246'
    assert not copy_issue({},'Код можна перевірити на сайті. Попросіть чек.')

def test_iaea_not_operational():
    p=dict(title='МАГАТЕ після нового блекауту домовляється про локальне перемир’я біля Запорізької АЕС',raw_text='МАГАТЕ співпрацює з Росією та Україною для організації перемир’я після відключення зовнішнього електропостачання. ЗАЕС використовує аварійні генератори.')
    assert not regional_reason(p,p['raw_text'])
    assert regional_reason(dict(title='Аварійне відключення води до 17:00',raw_text='Води немає до 17:00'))
