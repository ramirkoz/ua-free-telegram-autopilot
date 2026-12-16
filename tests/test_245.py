"""Offline regressions for release 2.4.5. All network/media probes mocked."""
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from telegram_autopilot.v2 import editorial_policy_245 as policy
from telegram_autopilot.v2 import editorial_pipeline_24 as pipeline
from telegram_autopilot.v2 import editorial_policy_244 as previous
from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer, MediaPreflightPending
from telegram_autopilot.v2.media_pipeline import MediaBundle, MediaItem
from telegram_autopilot.v2.domain import ChannelMode
from telegram_autopilot.media import canonical_asset_key, media_identity
from telegram_autopilot.media_pipeline import prepare_article_media
from telegram_autopilot.video_links import canonical_video_url
from telegram_autopilot.video_recovery_2381 import central_video_signal
from test_243 import brief, SOURCE

TITLE = '1936 Fleischer Studios Cartoon ‘Christmas Comes But Once a Year’ Restored From Original Camera Negative'
RAW = 'The restoration was scanned from Paramount’s original camera negative, with image restoration by Komorowski and Theakston, and premiered in December 2022. The cartoon marked its 90th anniversary on December 4, 2026.'
ARTICLE = dict(id=132922,title=TITLE,raw_text=RAW,source_published_at='2026-12-10T16:30:22+02:00',source_url='https://example.org/story',canonical_source_url='https://example.org/story')

@pytest.mark.parametrize('text,code',[
 ('Відновили короткометражний мультфільм 1936 року. Відреставрована версія прем’єрувалася у грудні 2022 року.','EDITORIAL_CURRENT_ANNIVERSARY_MISSING_245'),
 ('Відновили мультфільм. Він відзначає 90-річчя.','EDITORIAL_HISTORICAL_LEAD_245'),
 ('4 грудня мультфільм відзначив 90-річчя. Відреставровану версію представили у грудні 2022 року.',''),
 ('4 грудня мультфільму виповнилося 90 років. Відновлення завершили 2022 року.',''),
])
def test_actual_anniversary(text,code): assert policy.copy_issue(ARTICLE,text)==code

@pytest.mark.parametrize('text', ['Незвичне тут — це оригінал.','Існує новий зразок. Цікаве тут: його ціна.','Головне тут — новий факт.','Особливість тут: камера.'])
def test_artificial_hook(text): assert policy.copy_issue({},text)=='EDITORIAL_ARTIFICIAL_HOOK_245'

def test_attributed_quote_not_removed(): assert not policy.copy_issue({},'Він сказав: «Незвичне тут — нове рішення».')

def test_historic_material_retained(): assert not policy.copy_issue({**ARTICLE,'raw_text':'The restored version premiered in December 2022.'},'У 2022 році відновили мультфільм.')

@pytest.mark.parametrize('date', ['2026-02-30','2026-13-01','2026-12','December 2026'])
def test_invalid_event_date(date):
    b=brief();b['event_signature']['date']=date
    with pytest.raises(ValueError, match='BRIEF24_DATE'): pipeline.parse_brief(json.dumps(b),SOURCE)

@pytest.mark.parametrize('date',['','2024-02-29','2026-12-10'])
def test_valid_event_date(date):
    b=brief();b['event_signature']['date']=date
    assert pipeline.parse_brief(json.dumps(b),SOURCE).event_signature['date']==date

@pytest.mark.parametrize('role,title,term',[
 ('science','Financial problems building AI data centers','AI-датацентрів'),
 ('creative','Possible remake of The Simpsons: Hit & Run','The Simpsons: Hit & Run'),
 ('creative','Study of mind blanking while awake','порожнечі думок'),
 ('creative','Cannabis and stress study','канабісу на стрес')])
def test_owner_positive_examples(role,title,term):
    a=dict(ARTICLE,title=title,raw_text=title)
    assert not previous.source_reason(role,a)
    with patch.object(pipeline,'lane',return_value=role):
        prompt=pipeline.select_prompt(SimpleNamespace(policy=SimpleNamespace(rejection_rules='',selection_rules='',selector_extra_prompt='')),a,title)
    assert term in prompt and 'не автоматичний дозвіл' in prompt if role=='creative' else term in prompt

@pytest.mark.parametrize('model',['inclusionai/ling-3.0-flash','thinkingmachines/inkling-2-mini:tee','nvidia/nemotron-3.5-lightning'])
def test_selector_budget_scoped(model):
    assert policy.selector_output_budget('story_brief_24','openrouter',model,1800)==3072
    assert policy.selector_output_budget('story_review_24','openrouter',model,1800)==1800
    assert policy.selector_output_budget('story_brief_24','nvidia',model,1800)==1800

def test_other_selector_unchanged(): assert policy.selector_output_budget('story_brief_24','openrouter','mistralai/mistral-nemo',1800)==1800

def test_exact_player_identity():
    a='https://www.youtube.com/watch?v=abcdefghijk';b='https://www.youtube.com/watch?v=ABCDEFGHIJK'
    assert canonical_asset_key(a)!=canonical_asset_key(b)
    assert canonical_asset_key(a)==canonical_asset_key('https://youtu.be/abcdefghijk?t=1')
    assert media_identity('iframe',a)==media_identity('iframe','https://www.youtube.com/embed/abcdefghijk')
    assert media_identity('iframe',a)!=media_identity('iframe',b)
    assert not canonical_video_url('https://vimeo.com/channels/test/123456')
    assert not canonical_video_url('https://www.youtube.com/watch?v=абвгдежзийк')

@pytest.mark.parametrize('count,expected',[(1,True),(2,False)])
def test_opaque_scoped_player_requires_unambiguous_proof(count,expected):
    blocks=[dict(type='media',kind='iframe',url='https://www.youtube.com/watch?v='+x,video_provenance='article_iframe',context='entry-content',position=.2) for x in ('abcdefghijk','ABCDEFGHIJK')[:count]]
    with patch('telegram_autopilot.media_pipeline._youtube_preview',return_value=None):
        result=prepare_article_media(json.dumps({'blocks':blocks}),[],title='A new trailer for a movie',article_text='A new trailer for a movie.',source_url='https://example.org/story')
    assert bool(result.video_link)==expected

@pytest.mark.parametrize('context,foreign',[('related-posts', ''),('entry-content','https://example.org/unrelated')])
def test_reject_foreign_embed(context,foreign):
    layout={'blocks':[dict(type='media',kind='iframe',url='https://www.youtube.com/watch?v=abcdefghijk',video_provenance='article_iframe',context=context,linked_page_url=foreign)]}
    with patch('telegram_autopilot.media_pipeline._youtube_preview',return_value=None):
        assert not prepare_article_media(json.dumps(layout),[],title='New trailer for a movie',article_text='A movie trailer.',source_url='https://example.org/story').video_link

def test_restored_film_is_central():
    assert central_video_signal(TITLE,'')
    assert not central_video_signal('Restored historic film camera','')

@pytest.mark.parametrize('kind,link,passes',[('image','',False),('video','',True),('image','https://www.youtube.com/watch?v=abcdefghijk',False)])
def test_prewrite_central_video(kind,link,passes):
    channel=SimpleNamespace(id=2,mode=ChannelMode.EDITORIAL,policy=SimpleNamespace(normalized_media_policy=lambda:'required'))
    url='https://example.org/media.mp4' if kind=='video' else 'https://example.org/photo.jpg'
    bundle=MediaBundle((MediaItem(kind,url),),video_link=link,provenance=((kind,url,'ARTICLE_HTML5' if kind=='video' else 'ARTICLE_SCHEMA_IMAGE'),))
    with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=bundle),patch.object(pipeline,'central_video_intent',return_value=True),patch('telegram_autopilot.v2.publisher.Publisher') as pub:
        pub.return_value._recover_expected_video_2374.return_value=bundle
        if passes: assert ensure_media_for_editorial_writer(object(),channel,ARTICLE)==ARTICLE
        else:
            with pytest.raises(MediaPreflightPending,match='central_video_missing'):ensure_media_for_editorial_writer(object(),channel,ARTICLE)


def test_ready_guard_runs_before_prior_acceptance():
    gateway=Mock()
    with patch.object(pipeline,'get_receipt',return_value={'policy_244':True}),patch.object(pipeline,'key',return_value='test'):
        assert pipeline.revalidate_ready_244(None,gateway,object(),ARTICLE,'Відновили мультфільм.')=='EDITORIAL_CURRENT_ANNIVERSARY_MISSING_245'
    gateway.run.assert_not_called()
