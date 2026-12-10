from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
from telegram_autopilot.v2.storage import V2Store,now_iso
from telegram_autopilot.v2.domain import BlockedBy
from telegram_autopilot.v2.retry_recovery_242 import recover,allowed
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2.monitoring_newsroom_2348 import _agenda_only_242
from telegram_autopilot.v2.supervisor import SupervisorService,SupervisorConfig
from test_pipeline_24_stage2 import case,brief,verdict


def seed(tmp_path):
    store=V2Store(tmp_path/'test.db'); stamp=now_iso()
    with store.connect() as con:
        con.execute("INSERT INTO channels(id,name,enabled,publish_24h,created_at,updated_at) VALUES(1,'science',1,1,?,?)",(stamp,stamp))
        sid=con.execute("INSERT INTO sources(channel_id,kind,name,url,enabled) VALUES(1,'rss','fixture','https://example.com/feed',1)").lastrowid
    return store,sid


def insert(store,sid,label,*,source,discovered,stage='DEDUPED',state='WAITING',code='QUALITY_RETRY'):
    aid=store.insert_collected(channel_id=1,source_id=sid,external_id=label,title=label,source_url='https://example.com/'+label,raw_text='Verified source facts in two sentences. A second sentence.',source_published_at=source)
    with store.connect() as con:
        con.execute("UPDATE articles SET discovered_at=?,stage=?,blocked_by='QUALITY',last_error_code=?,next_retry_at=?,retry_count=1 WHERE id=?",(discovered,stage,code,'2026-12-10T12:30:00+02:00',aid))
        con.execute("UPDATE jobs SET state=?,attempts=1,error_code=?,updated_at=?,available_at=? WHERE article_id=?",(state,code,'2026-12-10T12:27:00+02:00','2026-12-10T12:30:00+02:00',aid))
    return aid


def test_waiting_deduped_survives_reconciliation_and_is_claimed(tmp_path):
    store,sid=seed(tmp_path)
    aid=insert(store,sid,'retry',source=now_iso(),discovered=now_iso())
    with store.connect() as con:con.execute("UPDATE jobs SET available_at='2000-01-01T00:00:00+00:00' WHERE article_id=?",(aid,))
    assert store.reconcile_nonpending_jobs(1)==0
    j=store.claim_job(channel_id=1)
    assert j and j['article_id']==aid and j['attempts']==1


@pytest.mark.parametrize('guard',['journal','archive','human','published','old','wrong_code','ready','disabled'])
def test_recovery_does_not_reopen_protected_rows(tmp_path,guard):
    store,sid=seed(tmp_path); source='2026-12-10T12:10:00+02:00'
    aid=insert(store,sid,'protected',source=source if guard!='old' else '2026-12-09T12:00:00+02:00',discovered='2026-12-10T12:15:00+02:00',state='DONE',code='QUALITY_RETRY' if guard!='wrong_code' else 'OPERATOR_REJECT')
    with store.connect() as con:
        if guard=='journal':con.execute("INSERT INTO publication_delivery_journal(article_id,channel_id,state) VALUES(?,1,'UNKNOWN')",(aid,))
        if guard=='archive':con.execute("INSERT INTO delivery_receipt_archive(article_id,channel_id,state) VALUES(?,1,'COMMITTED')",(aid,))
        if guard=='human':
            # Required schema defaults are not guaranteed; use actual human action API or table columns.
            cols={r[1] for r in con.execute('pragma table_info(editorial_actions)')}
            names=['article_id','channel_id','action','created_at'];vals=[aid,1,'reject',now_iso()]
            pairs=[(n,v) for n,v in zip(names,vals) if n in cols]
            con.execute('INSERT INTO editorial_actions('+','.join(n for n,v in pairs)+') VALUES('+','.join('?' for _ in pairs)+')',[v for n,v in pairs])
        if guard=='published':con.execute("UPDATE articles SET telegram_message_id='1' WHERE id=?",(aid,))
        if guard=='ready':con.execute("UPDATE articles SET stage='READY',final_text='existing' WHERE id=?",(aid,))
        if guard=='disabled':con.execute('UPDATE sources SET enabled=0 WHERE id=?',(sid,))
    assert recover(store,'2026-12-10T12:04:49+02:00','2026-12-10T13:20:00+02:00')=={}


def test_recovery_exact_identity_attempts_and_one_time(tmp_path):
    store,sid=seed(tmp_path); start='2026-12-10T13:20:00+02:00'
    aid=insert(store,sid,'lost',source='2026-12-10T12:10:00+02:00',discovered='2026-12-10T12:15:00+02:00',state='DONE')
    assert recover(store,'2026-12-10T12:04:49+02:00',start)=={1:1}
    a=store.get_article(aid);ch=store.get_channel(1)
    assert a['stage']=='EXTRACTED' and a['retry_count']==1
    with store.connect() as con:
        j=con.execute('SELECT * FROM jobs WHERE article_id=?',(aid,)).fetchone()
        assert (j['state'],j['attempts'],j['available_at'])==('WAITING',1,'2026-12-10T12:30:00+02:00')
    now=datetime.fromisoformat(start)
    assert allowed(store,ch,a,start,now=now)
    assert not allowed(store,ch,a,'2026-12-10T13:21:00+02:00',now=now)
    assert not allowed(store,ch,a,start,now=now+timedelta(days=1))
    assert not allowed(store,ch,{**dict(a),'raw_text':'changed'},start,now=now)
    assert recover(store,'2026-12-10T12:04:49+02:00',start)=={}
    with store.connect() as con:con.execute("INSERT INTO publication_delivery_journal(article_id,channel_id,state) VALUES(?,1,'UNKNOWN')",(aid,))
    assert not allowed(store,ch,a,start,now=now)


def test_json_diagnostic_alias_and_long_reason_preserve_content(tmp_path):
    _,ch,a,text=case(tmp_path);source=p._source(a);b=brief(source)
    b['reason']=b.pop('reason_uk')+' Деталі.'*35
    assert p.parse_brief(json.dumps(b),source).reason_uk==b['reason']
    v=verdict();v['reason']=v.pop('reason_uk')+' Підтверджено.'*25
    assert p.parse_review(json.dumps(v),text)['reason_uk']==v['reason']
    v['checks']['grounded']=False
    with pytest.raises(ValueError):p.parse_review(json.dumps(v),text)
    b['lead_evidence']='unverified replacement evidence'
    with pytest.raises(ValueError):p.parse_brief(json.dumps(b),source)


def test_agenda_and_positive_controls():
    raw='Відбулося засідання виконавчого комітету Вільнянської міської ради. Розглянули питання надання матеріальної допомоги сім’ям загиблих, компенсацій за знищене майно.'
    assert _agenda_only_242(raw)
    assert not _agenda_only_242(raw+' Ухвалили рішення про надання допомоги.')
    assert not _agenda_only_242('У місті відкриється виставка сучасного мистецтва.')


def test_starvation_with_deferred_jobs_not_false_healthy(tmp_path):
    store,sid=seed(tmp_path);sup=SupervisorService(store,Mock(),tmp_path)
    now=datetime.now(timezone.utc); stamp=(now-timedelta(minutes=75)).isoformat()
    snapshot={'runtime_started_at':stamp,'channels':{'1':{'alive':True,'collector_alive':True,'jobs_deferred':10,'heartbeat_at':now.isoformat()}},'channel_stats':{'1':{'publish_24h':True,'published_60m':0,'ready_buffer_usable':0,'min_publish_interval_minutes':30}}}
    assert sup._operational_states(snapshot,SupervisorConfig())['1']['state']=='DEGRADED'
    snapshot['channel_stats']['1']['published_60m']=1
    assert sup._operational_states(snapshot,SupervisorConfig())['1']['state']=='HEALTHY'
