import json
from datetime import datetime
from unittest.mock import patch,Mock
from types import SimpleNamespace
import pytest
from telegram_autopilot.v2.freshness_fence_241 import strict_runtime_source_rejection_2367 as fence
from telegram_autopilot.v2.output_recovery_2419 import scope_media, recover_science, prewrite_retry
from telegram_autopilot.v2.domain import ChannelConfig,ChannelPolicy
from telegram_autopilot.v2.media_pipeline import build_publication_media_bundle,MediaBundle,MediaItem
from telegram_autopilot.media_provenance_2414 import receipt,KEY,filter_bundle
from telegram_autopilot.media_pipeline import PreparedMedia
from telegram_autopilot.v2.storage import V2Store
from telegram_autopilot.v2.start_fence_2367 import retire_prestart_unattempted_2367
NOW='2026-12-14T12:30:00+02:00'; NOW_DT=datetime.fromisoformat(NOW)
PAGE='https://example.org/research'; TITLE='Scientists create an indoor river to measure waterways'; GOOD='https://cdn.example.org/river-1200x800.jpg'; SMALL='https://cdn.example.org/river-100x60.jpg'; BAD='https://cdn.example.org/unrelated.jpg'

def test_fence_same_day_only():
    def check(stamp,**kw):return fence(stamp,NOW,now=NOW_DT,rolling_window_hours=24,**kw)
    assert not check('2026-12-14T09:00:00+02:00',allow_prestart=True,current_day_only=True)
    assert check('2026-12-13T23:50:00+02:00',allow_prestart=True,current_day_only=True)=='SOURCE_NOT_CURRENT_DAY'
    assert check('2026-12-14T09:00:00+02:00')=='SOURCE_PREDATES_RUNTIME_START'
    assert not check('2026-12-13T23:50:00+02:00',allow_prestart=True)
    assert check('2026-12-14T13:00:00+02:00',allow_prestart=True,current_day_only=True)=='SOURCE_DATE_IN_FUTURE'
    assert check('',allow_prestart=True,current_day_only=True)=='SOURCE_DATE_UNVERIFIED'
    assert check('2026-12-14T08:00:00+02:00',allow_prestart=True,current_day_only=True,discovered_at='')=='SOURCE_DISCOVERY_UNVERIFIED_2321'

def block(url,**kw):return dict(type='media',kind='image',url=url,position=.15,index=1,**kw)
def test_exact_before_rendition_dedupe():
    layout=json.dumps({'featured':SMALL,'blocks':[block(SMALL),block(GOOD),block(BAD)]})
    scoped,fallback=scope_media(layout,[SMALL,GOOD,BAD],[('image',GOOD,'ARTICLE_SCHEMA_IMAGE')],source_url=PAGE)
    data=json.loads(scoped)
    assert 'featured' not in data and fallback==[GOOD]
    assert [b['url'] for b in data['blocks']]==[GOOD]
    assert data['blocks'][0]['schema_verified'] is True

def test_missing_metadata_candidate_and_no_dom_only_invention():
    layout,fallback=scope_media(json.dumps({'blocks':[block(BAD)]}),[BAD],[('image',GOOD,'RSS_ITEM_IMAGE'),('image',SMALL,'ARTICLE_DOM')],source_url=PAGE)
    assert [b['url'] for b in json.loads(layout)['blocks']]==[GOOD]
    assert fallback==[]

def test_no_resurrection_of_related_widget_or_link():
    for kw in ({'context':'related-posts'},{'linked_page_url':'https://example.org/another-story'}):
        l,f=scope_media(json.dumps({'featured':GOOD,'blocks':[block(GOOD,**kw)]}),[GOOD],[('image',GOOD,'ARTICLE_SCHEMA_IMAGE')],source_url=PAGE)
        assert not json.loads(l).get('featured') and not json.loads(l)['blocks'] and not f

def test_telegram_untouched():
    l='{"source_kind":"telegram","blocks":[]}'
    assert scope_media(l,[BAD],[('image',GOOD,'RSS_ITEM_IMAGE')])==(l,[BAD])

def test_full_selection_prefers_real_metadata():
    layout={'featured':SMALL,'blocks':[block(SMALL),block(BAD)],KEY:[receipt(PAGE,TITLE,[('image',GOOD,'ARTICLE_SCHEMA_IMAGE')])]}
    a={'id':1,'title':TITLE,'source_url':PAGE,'canonical_source_url':PAGE,'raw_text':TITLE+'. Measurements show the water flow changed.','article_layout_json':json.dumps(layout),'media_json':json.dumps([SMALL,BAD])}
    channel=ChannelConfig(1,'CTRL+UA','',policy=ChannelPolicy(media_policy='required'))
    def probe(item,**kw):
        assert item.url==GOOD
        item.width=1200;item.height=800;item.digest='test';return item
    with patch('telegram_autopilot.media_pipeline._probe_article_image',side_effect=probe):
        b=filter_bundle(build_publication_media_bundle(channel,a))
    assert b.items==(MediaItem('image',GOOD),)
    assert not filter_bundle(b,{GOOD}).count

def test_unproven_and_wrong_video_stay_blocked():
    b=MediaBundle((MediaItem('image',BAD),),provenance=(('image',GOOD,'ARTICLE_SCHEMA_IMAGE'),))
    assert not filter_bundle(b).count
    video='https://www.youtube.com/watch?v=abcdefghijk'
    assert not filter_bundle(MediaBundle((MediaItem('video',video),),provenance=b.provenance)).count

def setup_store(tmp_path):
    s=V2Store(tmp_path/'test.db')
    with s.connect() as c:
        c.execute("INSERT INTO channels(id,name,channel_mode,enabled,created_at,updated_at) VALUES(1,'CTRL+UA','editorial',1,'2026-12-14','2026-12-14')")
        c.execute("INSERT INTO channels(id,name,channel_mode,enabled,created_at,updated_at) VALUES(3,'ГРОМАДИ','monitoring',1,'2026-12-14','2026-12-14')")
        c.execute("INSERT INTO sources(id,channel_id,name,kind,url,enabled) VALUES(1,1,'Science','rss','https://example.org/rss',1)")
        c.execute("INSERT INTO sources(id,channel_id,name,kind,url,enabled) VALUES(3,3,'Region','rss','https://region.example/rss',1)")
    return s

def add(s,i,ch=1,stamp='2026-12-14T08:00:00+02:00',ready=False,reason='SOURCE_FRESHNESS:SOURCE_PREDATES_RUNTIME_START'):
    url=f'https://example.org/research-{i}'
    with s.connect() as c:
        c.execute("INSERT INTO articles(id,channel_id,source_id,external_id,title,source_url,canonical_source_url,raw_text,source_published_at,discovered_at,stage,decision,blocked_by,reject_reason,last_error_code,ready_at,final_text) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(i,ch,ch,str(i),TITLE,url,url,TITLE+'. The study measured the change in a river channel in a controlled experiment.',stamp,'2026-12-14T08:10:00+02:00','ARCHIVED','REJECT','QUALITY',reason,'EDITORIAL_HARD_REJECT','2026-12-14T08:11:00+02:00' if ready else '', 'Prepared article.' if ready else ''))
        c.execute("INSERT INTO jobs(id,article_id,channel_id,job_type,state,available_at,created_at,updated_at) VALUES(?,?,?,'process','DONE',?,?,?)",(i,i,ch,NOW,NOW,NOW))
    return i

def test_recovery_real_sqlite_no_editorial_replay(tmp_path):
    s=setup_store(tmp_path)
    add(s,1);add(s,2,ready=True);add(s,3,reason='OWNER_REJECT');add(s,4,ch=3);add(s,5,stamp='2026-12-13T23:55:00+02:00')
    with patch('telegram_autopilot.v2.editorial_owner_2368.source_reason',return_value=''):
        assert recover_science(s,NOW)==2
        assert recover_science(s,NOW)==0
    assert s.get_article(1)['stage']=='COLLECTED'
    assert s.get_article(2)['stage']=='READY'
    assert s.get_article(3)['stage']==s.get_article(4)['stage']==s.get_article(5)['stage']=='ARCHIVED'
    with s.connect() as c:assert c.execute('SELECT state FROM jobs WHERE id=1').fetchone()[0]=='QUEUED'

def test_startup_preserves_science_rolling_window(tmp_path):
    s=setup_store(tmp_path);add(s,1);add(s,2,ch=3);add(s,3,stamp='2026-12-13T23:55:00+02:00');add(s,4,stamp='2026-12-13T12:29:00+02:00')
    with s.connect() as c:c.execute("UPDATE articles SET stage='COLLECTED',decision='PENDING',blocked_by='NONE'")
    assert retire_prestart_unattempted_2367(s,NOW)==2
    assert s.get_article(1)['stage']=='COLLECTED' and s.get_article(2)['stage']=='ARCHIVED' and s.get_article(3)['stage']=='COLLECTED' and s.get_article(4)['stage']=='ARCHIVED'

def test_retry_bounded_separate_from_quality(tmp_path):
    s=setup_store(tmp_path);add(s,1)
    with s.connect() as c:
        c.execute("UPDATE articles SET stage='SELECTED',decision='PENDING',blocked_by='MEDIA' WHERE id=1")
        c.execute("UPDATE jobs SET state='LEASED',attempts=0 WHERE id=1")
    for expected in (1200,2400,4800,None):
        with s.connect() as c:j=c.execute('SELECT * FROM jobs WHERE id=1').fetchone()
        assert prewrite_retry(s,j,1,'MEDIA_PREWRITE: provenance_unverified',1200)==expected
    assert s.get_article(1)['last_error_code']=='MEDIA_PREWRITE_EXHAUSTED_2419'
    with s.connect() as c:
        j=c.execute('SELECT * FROM jobs WHERE id=1').fetchone();assert j['attempts']==0 and j['state']=='DONE'

def test_2425_cross_midnight_only_fresh_unattempted(tmp_path):
    s=setup_store(tmp_path)
    now='2026-12-17T09:05:00+02:00'
    reason='SOURCE_FRESHNESS:SOURCE_NOT_CURRENT_DAY'
    for i,t in [(139182,'20:00:00'),(139403,'21:11:48'),(6,'09:04:59'),(7,'19:21:10'),(8,'19:40:00')]:
        add(s,i,stamp='2026-12-16T'+t+'+02:00',ready=True,reason=reason)
    with s.connect() as c:
        c.execute("UPDATE articles SET discovered_at='2026-12-16T21:30:00+02:00',ready_at='2026-12-16T22:22:00+02:00'")
        c.execute("UPDATE articles SET telegram_message_id='123' WHERE id=7")
        c.execute("UPDATE articles SET article_layout_json=? WHERE id=8",('{"telegram_delivery":{"state":"UNKNOWN"}}',))
    with patch('telegram_autopilot.v2.editorial_owner_2368.source_reason',return_value=''):
        assert recover_science(s,now,midnight=True)==2
        assert recover_science(s,now,midnight=True)==0
    assert all(s.get_article(i)['stage']=='READY' for i in [139182,139403])
    assert all(s.get_article(i)['stage']=='ARCHIVED' for i in [6,7,8])


def test_2425_science_window_and_interval():
    from telegram_autopilot.v2.science_slots_2425 import next_slot, fits, capacity
    ch=ChannelConfig(1,'CTRL+UA','',publish_start='08:00',publish_end='20:00',min_publish_interval_minutes=30,publish_24h=False,max_age_hours=24)
    night=datetime.fromisoformat('2026-12-16T22:21:24+02:00')
    slot=next_slot(ch,now=night)
    assert slot==datetime.fromisoformat('2026-12-17T08:00:00+02:00')
    assert not fits(ch,'2026-12-16T07:59:59+02:00',slot)
    assert fits(ch,'2026-12-16T08:00:00+02:00',slot)
    assert next_slot(ch,'2026-12-16T19:45:00+02:00',now=datetime.fromisoformat('2026-12-16T19:46:00+02:00'))==slot
    store=Mock()
    store.last_published_at.return_value=''
    store.ready_articles.return_value=[dict(blocked_by='NONE',source_published_at='2026-12-16T'+t+'+02:00') for t in ('20:00:00','08:20:00','07:00:00')]
    assert capacity(store,ch,now=night)==1
    store.ready_articles.return_value[1]['source_published_at']='2026-12-16T21:11:48+02:00'
    assert capacity(store,ch,now=night)==2
