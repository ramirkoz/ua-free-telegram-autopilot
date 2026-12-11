import json,os,re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import pytest
from telegram_autopilot.v2 import editorial_engine_248 as e
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot import language_tool_local as lt


def brief(evidence):
    return dict(decision='publish',reason_uk='Конкретний результат.',reject_code='',lead_fact_uk='Офіційно представили новий пристрій.',lead_evidence=evidence,supporting_facts=[{'fact_uk':'Є технічні деталі.','evidence':evidence}],must_keep=[],event_signature=dict(actor='Company',action='introduced',object='device',place='',date=''),uncertainty_uk='',media_intent='image_ok')


def test_numbered_evidence_lossless_and_bounded():
    source='First meaningful sentence. '+('Second fact about a technical device and its use. '*20)+' Last sentence, with the actual result.'
    spans=e.evidence_spans(source)
    assert len(spans)>2 and all(len(v)<=280 for v in spans.values())
    assert ' '.join(' '.join(spans.values()).split())==' '.join(source.split())
    assert all(v in source for v in spans.values())
    for k,v in spans.items():assert e.resolve_evidence(k,source,spans)==v
    result=p.parse_brief(json.dumps(brief('E0001')),source)
    assert result.lead_evidence==spans['E0001'] and result.supporting_facts[0]['evidence']==spans['E0001']
    assert p.parse_brief(json.dumps(brief('First meaningful sentence.')),source).lead_evidence=='First meaningful sentence.'

@pytest.mark.parametrize('value',['E0000','E9999','E0001 invented','A fake quote from another article.','tiny',None])
def test_invalid_evidence_is_not_repaired(value):
    with pytest.raises(ValueError,match='UNVERIFIED'):p.parse_brief(json.dumps(brief(value)),'The company announced a new device today.')


def test_evidence_does_not_authorize_a_false_quote():
    source='An embedded E0001 reference is just source text. The actual result is preliminary.'
    spans=e.evidence_spans(source)
    assert e.resolve_evidence('E0001',source,spans)==source
    with pytest.raises(ValueError):e.resolve_evidence('E0002',source,spans)


def model_fixture():
    base={'intercept':0.,'body_weight':.5,'title':{'idf':{'new':1.,'device':1.,'new device':2.},'coef':{'new':1.,'device':1.,'new device':.5}},'body':{'idf':{'fact':1.},'coef':{'fact':1.}},'examples':[{'title':'New device invention','label':1},{'title':'New device catalogue','label':0}]}
    return {'schema':1,'mode':'advisory_only','channels':{str(ch):base for ch in (1,2,3)}}


def test_private_model_only_advisory(tmp_path,monkeypatch):
    path=tmp_path/'EditorialEngine';path.mkdir();(path/'owner_model_248.json').write_text(json.dumps(model_fixture()));monkeypatch.setattr(e,'tools_dir',lambda:tmp_path)
    ctx,diag=e.owner_context('creative',{'title':'New device'},'fact')
    assert diag['decision']=='NO_DECISION' and diag['state']=='ADVISORY_ONLY' and 0<diag['score']<1
    assert len(ctx['examples'])==2 and 'не факти' in ctx['meaning']
    ctx,diag=e.owner_context('regional',{'title':'New device'},'fact');assert ctx=={} and diag['decision']=='NO_DECISION'
    (path/'owner_model_248.json').write_text('broken');assert e.owner_context('science',{'title':'New device'},'fact')[1]['state']=='UNAVAILABLE'


def test_unknown_model_is_safe(tmp_path,monkeypatch):
    monkeypatch.setattr(e,'tools_dir',lambda:tmp_path)
    assert e.owner_context('creative',{'title':'x'},'y')==({}, {'state':'UNAVAILABLE','decision':'NO_DECISION'})


def test_proofreader_cannot_change_claims(monkeypatch):
    monkeypatch.setattr(lt,'_endpoint',lambda:'http://127.0.0.1:8081/v2/check')
    original='Компанія представила пристрій за 500 гривень.'
    run=Mock(return_value=lt.LanguageToolEditResult(original.replace('500','900'),1,(),True));monkeypatch.setattr(lt,'apply_local_languagetool_detailed',run)
    assert e.proofread_draft(original,'source',900)==(original,{'state':'DISCARDED','changes':0})
    assert run.call_args.kwargs['allow_install'] is False
    run.return_value=lt.LanguageToolEditResult(original,0,(),True);assert e.proofread_draft(original,'source',900)[1]['state']=='CHECKED'
    run.return_value=lt.LanguageToolEditResult(original,0);assert e.proofread_draft(original,'source',900)[1]['state']=='NOT_READY'

@pytest.mark.parametrize('url',['https://api.languagetool.org/v2/check','http://127.0.0.1.example.com/v2/check','http://localhost@external.example/v2/check'])
def test_never_send_post_to_external_grammar_service(url,monkeypatch):
    monkeypatch.setattr(lt,'_endpoint',lambda:url);run=Mock();monkeypatch.setattr(lt,'apply_local_languagetool_detailed',run)
    assert e.proofread_draft('Текст.','source',900)[1]['state']=='NONLOCAL_DISABLED';run.assert_not_called()


def test_no_silent_install(monkeypatch):
    monkeypatch.delenv('UA_FREE_DISABLE_LANGUAGETOOL',raising=False);monkeypatch.setattr(lt,'_probe_server',lambda **kw:False);monkeypatch.setattr(lt,'_find_server_jar',lambda:None);run=Mock();monkeypatch.setattr(lt,'ensure_languagetool_async',run)
    r=lt.apply_local_languagetool_detailed('Текст.',allow_install=False)
    assert not r.checked;run.assert_not_called()
