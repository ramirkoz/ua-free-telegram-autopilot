import json
from pathlib import Path
from unittest.mock import Mock
from dataclasses import replace
import pytest
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2.domain import ChannelConfig,ChannelPolicy,EditorialRuntimeProfile,Decision
from telegram_autopilot.v2.storage import V2Store
from telegram_autopilot.v2.editorial import EditorialEngine
from telegram_autopilot.v2.ai_gateway import AIResult
from telegram_autopilot.v2.editorial_core_24 import clean_source

F={x['id']:x for x in json.loads((Path(__file__).parent/'fixtures/live_24_stage1.json').read_text(encoding='utf8'))}

def case(tmp_path):
    store=V2Store(tmp_path/'state.db')
    with store.connect() as con:
        con.execute("INSERT OR IGNORE INTO channels(id,name,created_at,updated_at) VALUES(2,'ПРОДАНО!','2026-12-10','2026-12-10')")
    ch=store.get_channel(2)
    ch.editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL
    ch.policy.media_policy='optional'
    store.save_channel(ch)
    with store.connect() as con:
        con.execute("INSERT INTO editorial_pipeline_24 VALUES(2,'on')")
        # sources schema has defaults for mandatory fields
        con.execute("INSERT INTO sources(channel_id,kind,name,url) VALUES(2,'rss','Fixture','https://example.com/feed')")
        sid=con.execute('SELECT id FROM sources WHERE channel_id=2').fetchone()[0]
    f=F[132205]; aid=store.insert_collected(channel_id=2,source_id=sid,external_id='fixture-sonic',title=f['title'],source_url=f['source_url'],raw_text=f['raw_text'],source_published_at=f['source_published_at'])
    return store,store.get_channel(2),store.get_article(aid),f['final_text']

def brief(source):
    # Actual source quote chosen from the article, not the heading or navigation.
    quote='The Sonic the Hedgehog film franchise has unveiled the official trailer for Sonic the Hedgehog 4'
    assert quote in source
    return dict(decision='publish',reason_uk='Офіційний трейлер відомої серії.',reject_code='',lead_fact_uk='Вийшов офіційний трейлер «Соніка 4».',lead_evidence=quote,supporting_facts=[],must_keep=[],event_signature=dict(actor='Paramount',action='трейлер',object='Sonic 4',place='',date='2026-12-10'),uncertainty_uk='',media_intent='video_central')

def verdict(): return dict(verdict='publish',checks={k:True for k in p.CHECKS},reason_uk='Текст передає головний факт.',issues=[])

def test_opt_in_path_receipts_and_no_repeat(tmp_path,monkeypatch):
    # Keep the mocked AI receipt test independent of installed LanguageTool.
    monkeypatch.setattr(p, 'inspect_spelling', lambda text: {'state':'UNAVAILABLE','words':[]})
    store,ch,a,text=case(tmp_path); assert p.enabled(ch)
    assert not p.enabled(replace(ch,pipeline_v3='off'))
    calls=[]
    def run(prompt,**kw):
        purpose=kw['purpose'];calls.append(purpose)
        raw={'editorial_selector':json.dumps(brief(p._source(a))), 'writer':text,'reader_gate':json.dumps(verdict())}[purpose]
        if kw.get('validator'):kw['validator'](raw)
        if purpose!='writer': assert kw['json_mode'] is True
        return AIResult(raw,'openrouter','openai/gpt-6-luna','fixture')
    g=Mock();g.run.side_effect=run;eng=EditorialEngine(store,g)
    # Test the actual process_article entry point, not just detached helpers.
    out=eng.process_article(a['id'])
    assert store.get_article(a['id'])['stage']=='READY'
    selection=eng.select(ch,a)
    assert out.decision==Decision.PUBLISH and out.final_text
    assert calls==['editorial_selector','writer','reader_gate']
    assert p.acceptance(store,ch,a,out.final_text)
    assert not p.acceptance(store,ch,a,out.final_text+'!')
    assert p.requires_central_video(store,ch,a)
    assert 'SpotlightsWhat to Read Next' not in p._source(a)
    store.update_article(a['id'],status_detail='changed human status')
    a=store.get_article(a['id'])
    eng.select(ch,a);eng.write(ch,a,selection)
    assert calls==['editorial_selector','writer','reader_gate']
    with store.connect() as con: assert con.execute('SELECT COUNT(*) FROM editorial_receipts_24').fetchone()[0]==4
    ch.policy.style_rules+='new rule'
    assert not p.acceptance(store,ch,a,out.final_text)

def test_brief_quote_must_be_source_owned():
    source=p._source(F[132205]); b=brief(source)
    p.parse_brief(json.dumps(b),source)
    b['lead_evidence']='The film makes a billion per day.'
    with pytest.raises(ValueError,match='UNVERIFIED'):p.parse_brief(json.dumps(b),source)

def test_review_contract_and_exact_repair():
    v=verdict(); v['checks']['no_padding']=False
    with pytest.raises(ValueError):p.parse_review(json.dumps(v),'Перший факт. Зайва фраза.')
    v.update(verdict='fix',issues=[dict(type='padding',quote=' Зайва фраза.',replacement='')])
    parsed=p.parse_review(json.dumps(v),'Перший факт. Зайва фраза.')
    assert p.repair_exact('Перший факт. Зайва фраза.',parsed['issues'])=='Перший факт.'
    with pytest.raises(ValueError):p.parse_review(json.dumps(v),'Зайва фраза. Зайва фраза.')
    with pytest.raises(p.ManualReview24):p.repair_exact('abc def ghi',[dict(quote='abc def',replacement=''),dict(quote='def ghi',replacement='')])

def test_prompts_no_legacy_version_blocks_and_source_delimited(tmp_path):
    _,ch,a,_=case(tmp_path);source=p._source(a);b=p.parse_brief(json.dumps(brief(source)),source)
    for prompt,limit in [(p.select_prompt(ch,a,source),2500),(p.writer_prompt(ch,a,source,b,900),3000),(p.review_prompt(a,source,b,'POST'),2000)]:
        header,data=prompt.split('\nSOURCE:\n',1);assert len(header)<=limit;assert '<<<DATA' in data and '<<<END DATA' in data
        assert 'ПРІОРИТЕТ 2.3.' not in header


def test_publisher_holds_changed_ready_before_media(tmp_path,monkeypatch):
    from telegram_autopilot.v2.publisher import Publisher
    from telegram_autopilot.v2 import publisher as pm
    store,ch,a,text=case(tmp_path)
    store.update_article(a['id'],final_text=text)
    store.mark_ready(a['id'])
    monkeypatch.setattr('telegram_autopilot.v2.commercial_freshness.source_is_stale',lambda _:False)
    build=Mock(side_effect=AssertionError('No media on unreviewed READY'))
    monkeypatch.setattr(pm,'build_publication_media_bundle',build)
    result=Publisher(store).publish_one(a['id'])
    row=store.get_article(a['id'])
    assert result=='QUALITY_BLOCKED' and row['last_error_code']=='MANUAL_REVIEW_24'
    assert row['blocked_by']=='QUALITY'
    assert not store.delivery_journal(a['id'])
    build.assert_not_called()


def test_reviewer_replacement_retained_not_authorized(tmp_path,monkeypatch):
    # Keep the mocked AI receipt test independent of installed LanguageTool.
    monkeypatch.setattr(p, 'inspect_spelling', lambda text: {'state':'UNAVAILABLE','words':[]})
    store,ch,a,text=case(tmp_path)
    quote=text.split('.')[0]+'.'
    v=verdict();v['checks']['lead']=False
    v.update(verdict='fix',issues=[dict(type='lost_lead',quote=quote,replacement='NEVER_PUBLISH_THIS_REVIEWER_PROSE')],reason_uk='Потрібна правка першого речення.')
    calls=[]; revised=text+' Перевірений текст.'
    def run(prompt,**kw):
        purpose=kw['purpose'];calls.append(purpose)
        if purpose=='final_editor':
            assert 'NEVER_PUBLISH_THIS_REVIEWER_PROSE' not in prompt
            raw=revised
        elif purpose=='reader_gate': raw=json.dumps(v if calls.count('reader_gate')==1 else verdict())
        else: raw={'editorial_selector':json.dumps(brief(p._source(a))), 'writer':text}[purpose]
        if kw.get('validator'):kw['validator'](raw)
        return AIResult(raw,'openrouter','openai/gpt-6-luna','fixture')
    g=Mock();g.run.side_effect=run;eng=EditorialEngine(store,g)
    monkeypatch.setattr(p,'qa',lambda *a:())
    monkeypatch.setattr('telegram_autopilot.v2.editorial._rc111_prepare_candidate',lambda c,a,t,**kw:t)
    selection=eng.select(ch,a)
    for _ in range(2):
        result=eng.write(ch,a,selection)
        assert result.final_text==revised and result.model=='openai/gpt-6-luna'
    assert calls==['editorial_selector','writer','reader_gate','final_editor','reader_gate']
    assert not p.acceptance(store,ch,a,text)
    assert p.acceptance(store,ch,a,revised)
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM editorial_receipts_24 WHERE stage='paid_repair_2416'").fetchone()[0]==1
        assert con.execute("SELECT COUNT(*) FROM editorial_receipts_24 WHERE stage='accepted'").fetchone()[0]==1


def test_additive_schema_default_off_and_idempotent(tmp_path):
    store,ch,a,text=case(tmp_path)
    with store.connect() as con:con.execute('DELETE FROM editorial_pipeline_24')
    store.initialize();store.initialize()
    assert store.get_channel(2).pipeline_v3=='off'
    assert not p.enabled(store.get_channel(2))
    assert store.get_article(a['id'])['raw_text']==a['raw_text']
