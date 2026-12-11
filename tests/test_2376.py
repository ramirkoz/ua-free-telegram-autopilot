import json
from pathlib import Path
from dataclasses import replace
from unittest.mock import Mock, patch
import threading
import time
import pytest
from telegram_autopilot.models import CollectedArticle
from telegram_autopilot.v2 import regional_integrity_2376 as r
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.editorial import EditorialEngine,EditorialOutcome,hard_editorial_reject,_source_body_policy_issues
from telegram_autopilot.v2.editorial_owner_2368 import source_reason,copy_issues
from telegram_autopilot.v2.storage import _refresh_layout
from telegram_autopilot.v2.linked_teaser_hydration_253 import teaser_page_target,hydrate_linked_teaser
from telegram_autopilot.v2.outbound_telemetry_233 import BoundedTelemetryPump
from telegram_autopilot.v2.event_dedupe_guard import SemanticGuardedPublisher
from telegram_autopilot.v2.freshness_fence_241 import strict_runtime_source_rejection_2367
from datetime import datetime

F=json.loads((Path(__file__).parent/'fixtures/live_2375_regional_controls.json').read_text(encoding='utf-8'))
C=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING,policy=ChannelPolicy(channel_id=3))
CTRL=ChannelConfig(1,'CTRL+UA','',mode=ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=1))

def item(i):
    x=F[str(i)]
    return CollectedArticle(x['external_id'],x['title'],x['source_url'],x['raw_text'],x['source_published_at'],[f'image:https://example.org/{i}.jpg'],'{"source_kind":"telegram","telegram":{"message_ids":["1"]}}')

@pytest.mark.parametrize('i',[120594,120595])
def test_actual_history_title_no_new_event(i):
    row=F[str(i)]
    assert r.source_reason(row)=='MONITORING_HISTORICAL_FRAGMENT_2376'
    assert source_reason(C,row)=='MONITORING_HISTORICAL_FRAGMENT_2376'
    assert not source_reason(CTRL,row)
    assert EditorialEngine.select(None,C,row).reason=='MONITORING_HISTORICAL_FRAGMENT_2376'
    assert EditorialEngine.write(None,C,row,EditorialOutcome(Decision.PUBLISH)).reason=='MONITORING_HISTORICAL_FRAGMENT_2376'
    assert hard_editorial_reject(C,row)=='MONITORING_HISTORICAL_FRAGMENT_2376'

def test_current_anniversary_event_not_blocked_by_new_gate():
    assert not r.source_reason({'raw_text':'У громаді відкрили виставку до 35-річчя референдуму 1991 року. 90,32% підтримали незалежність.'})

@pytest.mark.parametrize('i',[119855,120557,119858])
def test_actual_positive_controls(i):
    assert not r.source_reason(F[str(i)])
    assert not r.copy_issues(F[str(i)],F[str(i)]['final_text'])

def test_actual_vague_outage():
    row=F['120210'];assert source_reason(C,row)=='MONITORING_VAGUE_OUTAGE_2376'
    assert not r.source_reason({'raw_text':'У Запоріжжі — перебої з електропостачанням через пошкодження мережі. Енергетики відновлюють подачу.'})


def test_actual_adjacent_study_fresh_only_and_media_ownership():
    a,b=item(119839),item(119840)
    result=r.stitch_fresh([a,b],eligible=lambda _:True,known=lambda _:False)
    primary,secondary=result
    assert primary.external_id==b.external_id and secondary.external_id==a.external_id
    assert a.raw_text in primary.raw_text and b.raw_text in primary.raw_text
    assert primary.media_urls==b.media_urls and secondary.media_urls==a.media_urls
    assert primary.url==b.url and secondary.url==a.url
    assert r.fragment_meta(primary)['records'][0]['text']==a.raw_text
    assert r.source_reason(secondary)=='MONITORING_FRAGMENT_CONSUMED_2376'
    assert not r.source_reason(primary)
    assert r.stitch_fresh([a,b],eligible=lambda x:x is b,known=lambda _:False)==[a,b]
    assert r.stitch_fresh([a,b],eligible=lambda _:True,known=lambda x:x is a)==[a,b]
    assert r.stitch_fresh([a,b],eligible=lambda _:True,known=lambda x:x is b)==[a,b]
    assert r.stitch_fresh([a,replace(b,external_id='othersource/31753')],eligible=lambda _:True,known=lambda _:False)[0]==a
    assert r.stitch_fresh([a,item(119858)],eligible=lambda _:True,known=lambda _:False)[0]==a
    retained=_refresh_layout(secondary.article_layout_json,a.article_layout_json)
    assert r.source_reason(replace(a,article_layout_json=retained))=='MONITORING_FRAGMENT_CONSUMED_2376'
    recovered=r.recover_component(a,lambda ids:[{'external_id':primary.external_id,'article_layout_json':primary.article_layout_json}])
    assert r.source_reason(recovered)=='MONITORING_FRAGMENT_CONSUMED_2376'
    assert not r.source_reason(r.recover_component(replace(a,raw_text=a.raw_text+' Новий результат.'),lambda ids:[{'external_id':primary.external_id,'article_layout_json':primary.article_layout_json}]))


def test_explicit_parts_and_no_generic_adjacency():
    a=item(119839);b=item(119840)
    a=replace(a,raw_text='Ремонт центрального водогону — частина 1/2\nБригада завершила заміну труб.')
    b=replace(b,raw_text='Ремонт центрального водогону — частина 2/2\nВідновлено подачу води.')
    p,q=r.stitch_fresh([a,b],eligible=lambda _:True,known=lambda _:False)
    assert r.fragment_meta(p)['role']=='anchor' and r.fragment_meta(q)['role']=='component'
    x=replace(a,raw_text='Новини громади сьогодні — частина 1/2\nЗавершено ремонт.')
    y=replace(b,raw_text='Новини громади сьогодні — частина 2/2\nПроведено змагання.')
    assert r.stitch_fresh([x,y],eligible=lambda _:True,known=lambda _:False)==[x,y]


def test_dangling_recruitment_actual_final():
    row=F['120580']; assert 'MONITORING_DANGLING_LIST_2376' in r.copy_issues(row,row['final_text'])[0]
    assert not r.copy_issues(row,'Долучитися до бригади можна за телефонами, зазначеними у повідомленні.')
    assert not r.copy_issues(row,'Доступні посади: водій, механік. Телефони для зв’язку: 000.')


def test_transport_actual_incomplete_and_route_pair_scope():
    row=F['120568']; x=item(120568)
    assert r.transport_target(row).startswith('https://www.inform.zp.ua/')
    assert r.source_reason(row)=='MONITORING_TRANSPORT_DETAILS_MISSING_2376'
    assert source_reason(C,row)=='MONITORING_OPERATIONAL_TRAFFIC_244'
    assert not source_reason(CTRL,row)
    assert teaser_page_target(x)==''
    assert teaser_page_target(x,regional_transport=True)==r.transport_target(row)
    assert r._route_actions(row['raw_text'])=={('trolley','1','suspended'),('trolley','11','suspended')}
    assert not r.copy_issues(row,row['final_text'])  # no invention from a short teaser
    raw='Тролейбуси № 1 та № 11 не курсуватимуть. Автобус № 17 їде через вул. Шкільну.'
    assert r.copy_issues({'raw_text':raw},'Тролейбуси № 1 та № 11 не курсуватимуть. Автобус № 17 змінить маршрут.')
    assert not r.copy_issues({'raw_text':raw},raw)
    assert not r.copy_issues({'raw_text':'Автобус № 17, трамвай № 14 працюють за розкладом.'},'Транспорт працює за розкладом.')


def test_exact_link_hydration_without_media_or_identity_change():
    x=item(120568); old=replace(x); url=r.transport_target(x)
    response=Mock(status=200,final_url=url,body=b'<html/>')
    title='Рух транспорту у Запоріжжі 1 грудня: які маршрути змінені'
    body=('Тролейбуси № 1 та № 11 не курсуватимуть. Автобус № 17 їде через вул. Шкільну. '
          'Автобус № 18 працюватиме за скороченим маршрутом до зупинки Центральна. '
          'Додаткову інформацію надає транспортне підприємство міста.')
    with patch('telegram_autopilot.v2.linked_teaser_hydration_253.extract_article_content',return_value=Mock(title=title,text=body)):
        _,status=hydrate_linked_teaser(x,regional_transport=True,fetcher=lambda *a,**k:response)
    assert status=='hydrated'
    assert x.url==old.url and x.external_id==old.external_id and x.published_at==old.published_at and x.media_urls==old.media_urls
    assert body in x.raw_text and not r.source_reason(x)
    assert r.copy_issues(x,old.raw_text)
    stale=item(120568)
    with patch('telegram_autopilot.v2.linked_teaser_hydration_253.extract_article_content',return_value=Mock(title=title.replace('1 грудня','30 листопада'),text=body)):
        _,status=hydrate_linked_teaser(stale,regional_transport=True,fetcher=lambda *a,**k:response)
    assert status=='transport_detail_unverified_2376' and stale.raw_text==old.raw_text


def test_prepublish_before_dedupe_and_journal_guard():
    a=dict(F['120210'],stage='READY',decision='PUBLISH'); store=Mock();store.get_article.return_value=a;store.get_channel.return_value=C;store.delivery_journal.return_value={};store.publication_guard.return_value=(True,'OK')
    pub=object.__new__(SemanticGuardedPublisher);pub.store=store;pub.semantic_dedupe=Mock()
    assert pub.publish_one(a['id'])=='MONITORING_VAGUE_OUTAGE_2376'
    store.reject_editorial_article.assert_called_once_with(a['id'],'MONITORING_VAGUE_OUTAGE_2376')
    pub.semantic_dedupe.prepublish.assert_not_called()


def test_telemetry_inflight_and_ack_lag():
    entered=threading.Event();release=threading.Event()
    def sender(name,payload):
        entered.set();release.wait(3);return 'google_drive_api'
    pump=BoundedTelemetryPump(sender)
    try:
        pump.submit('status.json',b'{}');assert entered.wait(1)
        s=pump.status();assert s['inflight_file']=='status.json' and s['inflight_sequence']==1 and s['undelivered_sequence_delta']['status.json']==1
        release.set()
        until=time.monotonic()+2
        while time.monotonic()<until and pump.status()['undelivered_sequence_delta']['status.json']:
            time.sleep(.01)
        assert pump.status()['undelivered_sequence_delta']['status.json']==0
        assert not pump.status()['inflight_file']
    finally:
        release.set();pump.stop()


def test_storage_preserves_stitched_evidence_on_repoll(tmp_path,monkeypatch):
    import sqlite3
    from telegram_autopilot.v2.storage import V2Store,now_iso
    class ClosingConnection(sqlite3.Connection):
        def __exit__(self,*args):
            try:return super().__exit__(*args)
            finally:self.close()
    original=sqlite3.connect
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**k: original(*a,**{**k,'factory':ClosingConnection}))
    s=V2Store(tmp_path/'test.db');stamp=now_iso()
    with s.connect() as con:
        con.execute("INSERT INTO channels(id,name,channel_mode,created_at,updated_at) VALUES(3,'regional','monitoring',?,?)",(stamp,stamp))
        con.execute("INSERT INTO sources(id,channel_id,kind,name,url) VALUES(1,3,'telegram','community','https://t.me/novenskatg')")
    a,b=item(119839),item(119840)
    primary,component=r.stitch_fresh([a,b],eligible=lambda _:True,known=lambda _:False)
    def insert(x):
        return s.insert_collected(channel_id=3,source_id=1,external_id=x.external_id,title=x.title,source_url=x.url,raw_text=x.raw_text,source_published_at=x.published_at,media_json=json.dumps(x.media_urls),article_layout_json=x.article_layout_json)
    aid=insert(primary);bid=insert(component)
    assert insert(b)==aid and insert(a)==bid
    assert s.get_article(aid)['raw_text']==primary.raw_text
    assert r.source_reason(s.get_article(bid))=='MONITORING_FRAGMENT_CONSUMED_2376'


def test_ctrl_severe_pressure_preserves_jobs_and_cadence(tmp_path,monkeypatch):
    import sqlite3
    from datetime import timedelta,timezone
    from telegram_autopilot.v2.storage import V2Store,now_iso
    class ClosingConnection(sqlite3.Connection):
        def __exit__(self,*args):
            try:return super().__exit__(*args)
            finally:self.close()
    original=sqlite3.connect
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**k: original(*a,**{**k,'factory':ClosingConnection}))
    s=V2Store(tmp_path/'queue.db');stamp=now_iso();now=datetime.now(timezone.utc)
    with s.connect() as con:
        con.execute("INSERT INTO channels(id,name,min_publish_interval_minutes,publish_start,publish_end,dedupe_profile,created_at,updated_at) VALUES(1,'CTRL',30,'08:00','09:00','scientific_news',?,?)",(stamp,stamp))
        con.execute("INSERT INTO sources(id,channel_id,kind,name,url) VALUES(1,1,'rss','source','https://example.org/feed')")
        for i in range(14):
            age=1 if i==13 else 4
            title='Neutral headline' if i==13 else 'New scientific research discovery'
            cur=con.execute("INSERT INTO articles(channel_id,source_id,external_id,title,source_published_at,discovered_at) VALUES(1,1,?,?,?,?)",(str(i),title,(now-timedelta(hours=age)).isoformat(),stamp))
            con.execute("INSERT INTO jobs(article_id,channel_id,available_at,created_at,updated_at) VALUES(?,1,?,?,?)",(cur.lastrowid,stamp,stamp,stamp))
    claimed=s.claim_job(channel_id=1);assert s.get_article(claimed['article_id'])['external_id']=='13'
    with s.connect() as con:
        assert con.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==14
        assert con.execute('SELECT min_publish_interval_minutes FROM channels WHERE id=1').fetchone()[0]==30
