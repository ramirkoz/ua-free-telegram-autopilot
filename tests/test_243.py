"""Offline regression controls for 2.4.3. No AI/network/production Data."""
import copy
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import pytest
from telegram_autopilot.v2 import editorial_pipeline_24 as pipeline
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2.supervisor import SupervisorConfig, SupervisorService

SOURCE='Researchers found that the new battery retained 90 percent of its capacity after 500 cycles. Tests were conducted at room temperature.'

def brief():
    return dict(decision='publish', reason_uk='Конкретний результат випробування',reject_code='',lead_fact_uk='Акумулятор зберіг 90% ємності після 500 циклів.',lead_evidence='retained 90 percent of its capacity after 500 cycles',supporting_facts=[],must_keep=[dict(fact_uk='Тести проводили за кімнатної температури.',evidence='Tests were conducted at room temperature.')],event_signature=dict(actor='Researchers',action='tested',object='battery',place='',date=''),uncertainty_uk='',media_intent='image_ok')

def review():
    return dict(verdict='publish',checks={k:True for k in pipeline.CHECKS},reason_uk='Текст точно передає результат випробування.',issues=[])

def test_exact_evidence():
    assert pipeline.parse_brief(json.dumps(brief()),SOURCE).decision=='publish'

@pytest.mark.parametrize('evidence',['retained 99 percent of its capacity','retained ... after 500 cycles','зберіг 90% ємності після 500 циклів','unrelated invented evidence'])
def test_bad_evidence_still_rejected(evidence):
    b=brief();b['lead_evidence']=evidence
    with pytest.raises(ValueError,match='UNVERIFIED_EVIDENCE'):pipeline.parse_brief(json.dumps(b),SOURCE)

def test_optional_fact_arrays_still_required():
    b=brief();del b['must_keep']
    with pytest.raises(ValueError,match='FACT_LIST'):pipeline.parse_brief(json.dumps(b),SOURCE)

def test_review_alias():
    r=review();r['decision']=r.pop('verdict')
    assert pipeline.parse_review(json.dumps(r),'Дослідження.')['verdict']=='publish'

def test_review_conflicting_alias_fails():
    r=review();r['decision']='reject'
    with pytest.raises(ValueError,match='CONFLICTING_VERDICT'):pipeline.parse_review(json.dumps(r),'Дослідження.')

@pytest.mark.parametrize('mutation',['missing','false','string','issues'])
def test_review_not_approved_without_all_checks(mutation):
    r=review();r['decision']=r.pop('verdict')
    if mutation=='missing':del r['checks']['grounded']
    elif mutation=='false':r['checks']['grounded']=False
    elif mutation=='string':r['checks']['grounded']='true'
    else:r['issues']=[{'type':'ungrounded','quote':'Дослідження.'}]
    with pytest.raises(ValueError):pipeline.parse_review(json.dumps(r),'Дослідження.')

@pytest.mark.parametrize('reason',['BRIEF24_UNVERIFIED_EVIDENCE','BRIEF24_FIELD_event_type','BRIEF24_FIELD_verdict','Unterminated string starting at: line 1','REVIEW24_CHECKS'])
def test_corrective_hint(reason):assert retry_instruction_2370(ValueError(reason)).startswith('\nПОВТОРНА СПРОБА: ')

def test_science_prompt_keeps_operator_policy():
    policy=SimpleNamespace(rejection_rules='OWNER_REJECTION',selection_rules='OWNER_SELECTION',selector_extra_prompt='OWNER_EXTRA')
    with patch.object(pipeline,'lane',return_value='science'):
        p=pipeline.select_prompt(SimpleNamespace(policy=policy),{'title':'Battery','source_published_at':'2026-12-10'},SOURCE)
    assert all(x in p for x in ['OWNER_REJECTION','OWNER_SELECTION','OWNER_EXTRA','CTRL+UA','ID уривка E0001','точна цитата source','Не перекладай.','Не вимагай сенсації'])
    assert SOURCE in p

# Sanitized reproduction of the observed CTRL+UA metrics. The actual source
# status has 26 jobs/60m, no READY, 0 posts/60m and last delivery 11:49:36.
def snapshot():
    return {'runtime_started_at':'2026-12-10T13:41:28+02:00','channels':{'1':{'alive':True,'collector_alive':True,'heartbeat_at':'2026-12-10T14:21:07+02:00','phase':'idle','jobs_deferred':1}},'channel_stats':{'1':{'name':'CTRL+UA','published_60m':0,'jobs_done_60m':26,'last_publish':'2026-12-10T11:49:36+02:00','min_publish_interval_minutes':30,'publish_24h':True,'output_starvation_enabled':True,'output_starvation_window_hours':4,'output_starvation_min_processed':20,'output_starvation_min_published':1,'jobs_done_starvation_window':297,'published_starvation_window':3,'ready_buffer_usable':0,'published_today':8}}}

def state(s):
    supervisor=object.__new__(SupervisorService);supervisor.store=SimpleNamespace(get_channel=lambda _:None)
    from datetime import datetime
    with patch('telegram_autopilot.v2.supervisor.time.time',return_value=datetime.fromisoformat('2026-12-10T14:21:11+02:00').timestamp()):
        return supervisor._operational_states(s,SupervisorConfig())['1']

def test_live_ctrl_starvation_reproduction():
    r=state(snapshot());assert r['state']=='DEGRADED' and r['cadence_output_starved_243'] and not r['output_starved']

@pytest.mark.parametrize('field,value',[('ready_buffer_usable',2),('published_60m',1),('jobs_done_60m',0),('last_publish','2026-12-10T14:00:00+02:00'),('output_starvation_enabled',False)])
def test_no_false_cadence_alarm(field,value):
    s=snapshot();s['channel_stats']['1'][field]=value;assert not state(s)['cadence_output_starved_243']

def test_startup_grace():
    s=snapshot();s['runtime_started_at']='2026-12-10T14:20:00+02:00';assert not state(s)['cadence_output_starved_243']
