"""Source-owned regressions for the final 2.4 architecture integration."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from dataclasses import replace
import pytest
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2.domain import ChannelMode,Decision,EditorialRuntimeProfile
from telegram_autopilot.v2.storage import V2Store,now_iso
from telegram_autopilot.v2.editorial import EditorialEngine,prepublish_quality_issues
from telegram_autopilot.v2.source_fact_integrity import non_overridable_quality_issues
from telegram_autopilot.v2.regional_service_24 import render_service
from telegram_autopilot.v2.regional_event_24 import same_recognition
from telegram_autopilot.v2.editorial_rank_24 import rank_batch
from telegram_autopilot.v2.support_routes_2364 import support_slots,validate_support_response
from telegram_autopilot.v2.ai_gateway import AIResult
from test_pipeline_24_stage2 import case,brief,verdict

F={x['id']:x for x in json.loads((Path(__file__).parent/'fixtures/live_241_roadmap.json').read_text(encoding='utf8'))}

def regional(tmp_path,aid):
    store=V2Store(tmp_path/'state.db')
    with store.connect() as con:
        con.execute("INSERT OR IGNORE INTO channels(id,name,channel_mode,created_at,updated_at) VALUES(3,'ГРОМАДИ','monitoring','2026-12-10','2026-12-10')")
    ch=store.get_channel(3);ch.mode=ChannelMode.MONITORING;ch.policy.monitoring_source_policy='connected_original';ch.policy.media_policy='optional';store.save_channel(ch)
    with store.connect() as con:
        con.execute("INSERT INTO editorial_pipeline_24 VALUES(3,'on')")
        con.execute("INSERT INTO sources(channel_id,kind,name,url) VALUES(3,'telegram','Fixture','https://t.me/fixture')")
        sid=con.execute('SELECT id FROM sources WHERE channel_id=3').fetchone()[0]
    f=F[aid];id_=store.insert_collected(channel_id=3,source_id=sid,external_id=str(aid),title=f['title'],source_url=f['source_url'],raw_text=f['raw_text'],source_published_at=f['source_published_at'])
    return store,store.get_channel(3),store.get_article(id_)

@pytest.mark.parametrize('aid,kind',[(132278,'utility_outage'),(132293,'transport_change'),(132224,'transport_change'),(131969,'utility_schedule'),(132223,'utility_schedule'),(132233,'utility_schedule'),(132275,'utility_schedule')])
def test_operational_service_real_source_rejected_without_ai(tmp_path,aid,kind):
    store,ch,a=regional(tmp_path,aid)
    assert render_service(ch,a) is None
    reason='MONITORING_OPERATIONAL_TRAFFIC_244' if kind=='transport_change' else 'MONITORING_OPERATIONAL_UTILITY_244'
    assert reason in prepublish_quality_issues(ch,a,F[aid]['final_text'] or a['raw_text'])
    gateway=Mock();gateway.run.side_effect=AssertionError('operational status must not call AI')
    out=EditorialEngine(store,gateway).process_article(a['id'])
    assert out.decision==Decision.REJECT and out.reason==reason
    assert store.get_article(a['id'])['stage']!='READY'
    gateway.run.assert_not_called()

def test_missing_service_facts_not_rendered(tmp_path):
    _,ch,a=regional(tmp_path,132244);assert render_service(ch,a) is None

def test_recognition_dedup_preserves_new_facts():
    assert same_recognition(F[131656],F[131643])
    assert not same_recognition(F[131643],F[131656])
    assert not same_recognition({**F[131656],'source_published_at':'2026-12-10T17:11:01+02:00'},F[131643])

def test_storybrief_wire_contract_keeps_direct_selector_eligible():
    slots=[SimpleNamespace(provider='groq',model='qwen/qwen3.8-27b')]
    validator=lambda x:x
    assert support_slots(slots,'editorial_selector',validator,'SOURCE',1800,wire_contract='story_brief_24')==slots
    assert not support_slots(slots,'writer',validator,'SOURCE',1800,wire_contract='story_brief_24')
    assert not support_slots(slots,'editorial_selector',validator,'SOURCE',1800)
    raw=json.dumps({'decision':'reject','reason_uk':'Немає нового факту.'})
    validate_support_response(raw,'editorial_selector',wire_contract='story_brief_24')
    with pytest.raises(ValueError):validate_support_response(raw,'editorial_selector')
    with pytest.raises(ValueError):validate_support_response(json.dumps({'decision':'publish','reason_uk':'Так'}),'monitoring_selector',wire_contract='story_brief_24')

def test_rank_batch_is_bounded_and_never_a_reject():
    rows=[{'id':i,'title':'Новина','raw_text':'Коротко'} for i in range(20)]
    rows[1]['raw_text']='Дослідники порівняли 24 зразки матеріалу та визначили результат випробувань міцності з урахуванням температури і вологості.'
    result=rank_batch(rows);assert result[0]['id']==1
    assert set(r['id'] for r in result)==set(range(20))
    assert len(rank_batch(rows+rows))==20

def test_repair_with_exact_evidence_is_confirmed_once(tmp_path,monkeypatch):
    store,ch,a,text=case(tmp_path);quote=text.split('.')[0]+'.';v=verdict();v['checks']['lead']=False
    v.update(verdict='fix',reason_uk='Уточнити лід.',issues=[dict(type='lost_lead',quote=quote,replacement='Вийшов офіційний трейлер «Соніка 4».',evidence=brief(p._source(a))['lead_evidence'])])
    # Deterministic dictionary fixture: the review must adjudicate the exact candidate.
    monkeypatch.setattr(p,'inspect_spelling',lambda _text: {'state':'CHECKED','words':['Соніка']})
    calls=[]
    revised='Вийшов офіційний трейлер «Соніка 4».'+text[len(quote):]
    def run(prompt,**kw):
        purpose=kw['purpose'];calls.append(purpose)
        if purpose=='final_editor':
            assert 'replacement' not in prompt.split('diagnostics',1)[-1].casefold()
        raw={'editorial_selector':json.dumps(brief(p._source(a))),'writer':text,'final_editor':revised,'reader_gate':json.dumps(v if calls.count('reader_gate')==1 else dict(verdict(),spelling_ok=['Соніка']))}[purpose]
        if kw.get('validator'):kw['validator'](raw)
        return AIResult(raw,'openrouter','openai/gpt-6-luna' if purpose in ('writer','final_editor') else 'mistralai/mistral-nemo','fixture')
    g=Mock();g.run.side_effect=run;engine=EditorialEngine(store,g)
    monkeypatch.setattr(p,'qa',lambda *a:())
    selection=engine.select(ch,a);out=engine.write(ch,a,selection)
    assert out.final_text==revised and out.final_text!=text and p.acceptance(store,ch,a,out.final_text)
    engine.write(ch,a,selection)
    assert calls==['editorial_selector','writer','reader_gate','final_editor','reader_gate']

@pytest.mark.parametrize('aid', [132279])
def test_regional_owner_approved_story_uses_new_pipeline(tmp_path,aid,monkeypatch):
    store,ch,a=regional(tmp_path,aid);source=p._source(a)
    q=('У Запоріжжі відкриють виставку, присвячену творчості композитора Платона Майбороди' if aid==131996 else 'У 2024 році залишила роботу на заводі, а власну справу зробила основним заняттям.')
    assert q in source
    # Fixed in-process diagnostic and explicit approval; no dependence on installed LanguageTool.
    word=F[aid]['final_text'].split()[0].strip('«».,:;!?')
    monkeypatch.setattr(p,'inspect_spelling',lambda _text: {'state':'CHECKED','words':[word]})
    text=F[aid]['final_text'];b=dict(decision='publish',reason_uk='Підтверджена місцева подія або історія.',reject_code='',lead_fact_uk=text.split('.')[0],lead_evidence=q,supporting_facts=[],must_keep=[],event_signature=dict(actor='Коледж' if aid==131996 else 'Софія Алініченко',action='подія',object='виставка' if aid==131996 else 'власна справа',place='Запоріжжя',date=''),uncertainty_uk='',media_intent='image_ok',event_type='local_news',settled=True)
    calls=[]
    def run(prompt,**kw):
        purpose=kw['purpose'];calls.append(purpose)
        raw={'monitoring_selector':json.dumps(b),'writer':text,'reader_gate':json.dumps(dict(verdict(),spelling_ok=[word]))}[purpose]
        if kw.get('validator'):kw['validator'](raw)
        return AIResult(raw,'openrouter','openai/gpt-6-luna' if purpose in ('writer','final_editor') else 'mistralai/mistral-nemo','fixture')
    g=Mock();g.run.side_effect=run
    out=EditorialEngine(store,g).process_article(a['id'])
    assert out.decision==Decision.PUBLISH,out.reason
    assert calls==['monitoring_selector','writer','reader_gate']
    assert p.acceptance(store,ch,a,out.final_text)

def test_2430_owner_no_announcements_supersedes_future_exhibition(tmp_path):
    # 131996 was approved under the previous explicit advance-cultural-notice
    # policy. The owner's 21 Dec final-facts rule supersedes that permission.
    store,ch,a=regional(tmp_path,131996)
    g=Mock();g.run.side_effect=AssertionError('no paid AI for a future announcement')
    result=EditorialEngine(store,g).process_article(a['id'])
    assert result.decision==Decision.REJECT
    assert result.reason=='MONITORING_ANNOUNCEMENT_2430'
    assert store.get_article(a['id'])['stage']!='READY'
    g.run.assert_not_called()


def test_actual_claim_job_uses_bounded_rank_without_deletion(tmp_path,monkeypatch):
    store,ch,a,_=case(tmp_path)
    with store.connect() as con:
        con.execute('UPDATE channels SET min_publish_interval_minutes=30,max_age_hours=24 WHERE id=2')
    ids=[]
    for i in range(55):
        aid=store.insert_collected(channel_id=2,source_id=a['source_id'],external_id='rank'+str(i),title='Новина '+str(i),source_url='https://example.com/'+str(i),raw_text='Підтверджений текст джерела '+str(i),source_published_at=now_iso());ids.append(aid);store.enqueue(aid)
    observed=[]
    def ranked(rows):
        observed.extend(rows);return list(reversed(rows))
    monkeypatch.setattr('telegram_autopilot.v2.editorial_rank_24.rank_batch',ranked)
    with store.connect() as con: before=con.execute('SELECT COUNT(*) FROM jobs WHERE channel_id=2').fetchone()[0]
    job=store.claim_job(channel_id=2,worker_id='test')
    assert len(observed)==20 and job['id']==observed[-1]['id']
    with store.connect() as con:assert con.execute('SELECT COUNT(*) FROM jobs WHERE channel_id=2').fetchone()[0]==before
