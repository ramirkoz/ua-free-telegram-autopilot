"""Owner regression #1821 and broader value contract; no live calls."""
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import pytest
from telegram_autopilot.v2 import editorial_policy_2415 as policy
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2.writing_quality_2416 import copy_issues
from telegram_autopilot.v2.editorial import EditorialEngine
from telegram_autopilot.v2.ai_gateway import AIResult
from test_pipeline_24_stage2 import case, brief, verdict

C=NS(id=2,mode='editorial',pipeline_v3='on',editorial_runtime_profile='commercial_editorial',policy=NS(rejection_rules='',selection_rules='',selector_extra_prompt=''))
def article(title, raw='', url='https://example.org/story'):
    return dict(id=136839, source_id=237, title=title, raw_text=raw or title, canonical_source_url=url, source_url=url,source_published_at='2026-12-14')
BAD=article('Conveyor belt sushi restaurant in Japan is hiring more foreign workers, so it opened its own language school', 'The restaurant opened a language school to help foreign employees integrate into the local community.', 'https://soranews24.com/2026/12/14/'+policy.SCHOOL_SLUG+'/')

@pytest.mark.parametrize('a', [BAD, article('Rewritten headline',url=BAD['source_url']+'?utm_source=rss'), article(BAD['title']), article('Restaurant opens language school for its foreign workers','The restaurant trains its foreign employees in Japanese.'), article('Company starts language classes for new employees')])
def test_routine_hr_no_writer_or_reader_even_with_stale_approval(a):
    g=Mock(); eng=NS(gateway=g)
    assert policy.source_reason('creative',a).startswith('CREATIVE_')
    assert not policy.source_reason('science',a) and not policy.source_reason('regional',a)
    with patch.object(p,'lane',return_value='creative'),patch.object(p,'get_receipt',return_value={'policy_244':True,'creative_revision':policy.REVISION}):
        assert str(p.choose(eng,C,a).decision)=='REJECT'
        assert str(p.write(eng,C,a,NS(),900).decision)=='REJECT'
        assert p.revalidate_ready_244(None,g,C,a,'Текст.').startswith('CREATIVE_')
    g.run.assert_not_called()

@pytest.mark.parametrize('title,raw',[
    ('GTA 6 leak points to scrapped finale','A report about development problems in the globally popular game.'),
    ('Sushi restaurant turns conveyor into an interactive art installation','An artist created a new installation.'),
    ('Restaurant opens language school for its foreign workers','The program is open to the public and uses an original design.'),
    ('Company opens language classes for employees','A study measured the effects of a new teaching experiment.'),
    ('Designer creates a folding origami lamp','The lamp folds flat for transport.'),
    ('World-first restaurant with a robot chef','New cooking technology.'),
    ('Study finds a connection between touching grass and anxiety','The research reported a measurable effect.'),
    ('Lady Gaga appears in The Witcher IV trailer','A new trailer was released.'),
])
def test_positive_topics_not_locally_vetoed(title,raw):
    assert not policy.source_reason('creative',article(title,raw))

@pytest.mark.parametrize('text', ['Точну дату відкриття школи джерело не вказує.', 'Подію описали. Точну дату проведення заходу стаття не зазначає.', 'Точної дати створення компанії матеріал не уточнює.'])
def test_internal_date_caveat(text):
    assert 'COPY2417_INTERNAL_DATE_CAVEAT' in copy_issues(text)

@pytest.mark.parametrize('text',['Дату запуску ще не оголосили.', 'Термін подання заявок поки невідомий.', 'Вчені не довели причинного зв’язку.', 'За даними Reuters, дату відкриття ще не погоджено.', 'Автор сказав: «Точну дату відкриття школи джерело не вказує».'])
def test_meaningful_uncertainty_and_quotes_preserved(text):
    assert 'COPY2417_INTERNAL_DATE_CAVEAT' not in copy_issues(text)

def test_old_positive_brief_refresh_once_old_reject_kept(tmp_path):
    store,ch,a,text=case(tmp_path)
    token=p.key(ch,a,'brief')
    old={'raw':json.dumps(brief(p._source(a))),'provider':'old','model':'old','creative_revision':'creative-value-2415-v1'}
    p.put_receipt(store,a['id'],'brief',token,old)
    g=Mock();g.run.return_value=AIResult(old['raw'],'openrouter','mistralai/mistral-nemo','fixture');eng=EditorialEngine(store,g)
    assert str(p.choose(eng,ch,a).decision)=='PUBLISH'
    assert str(p.choose(eng,ch,a).decision)=='PUBLISH'
    assert g.run.call_count==1
    assert policy.RULE in g.run.call_args.args[0]
    assert p.get_receipt(store,a['id'],'brief',token)['creative_revision']==policy.REVISION
    old['raw']=json.dumps(dict(decision='reject',reason_uk='Routine HR',reject_code='routine_pr'))
    p.put_receipt(store,a['id'],'brief',token,old)
    assert str(p.choose(eng,ch,a).decision)=='REJECT'
    assert g.run.call_count==1

def test_independent_no_story_terminal_no_rewrite(tmp_path,monkeypatch):
    store,ch,a,text=case(tmp_path)
    calls=[]
    def run(prompt,**kw):
        purpose=kw['purpose'];calls.append(purpose)
        if purpose=='reader_gate':
            assert policy.REVIEW_RULE in prompt
            v=verdict();v['checks']['lead']=False;v.update(verdict='reject',reason_uk='NO_STORY: відсутня самостійна цінність',issues=[dict(type='other',quote=text,replacement='')]);raw=json.dumps(v)
        else: raw={'editorial_selector':json.dumps(brief(p._source(a))),'writer':text}[purpose]
        if kw.get('validator'):kw['validator'](raw)
        return AIResult(raw,'openrouter','openai/gpt-6-luna' if purpose=='writer' else 'mistralai/mistral-nemo','fixture')
    g=Mock();g.run.side_effect=run;eng=EditorialEngine(store,g)
    monkeypatch.setattr(p,'qa',lambda *a:())
    monkeypatch.setattr('telegram_autopilot.v2.editorial._rc111_prepare_candidate',lambda c,a,t,**kw:t)
    monkeypatch.setattr(p,'proofread_draft',lambda t,*a:(t,{}))
    selection=p.choose(eng,ch,a)
    out=p.write(eng,ch,a,selection,900)
    assert str(out.decision)=='REJECT' and out.reason.startswith('CREATIVE_NO_STORY_2417:')
    assert calls==['editorial_selector','writer','reader_gate']
    assert not p.acceptance(store,ch,a,text)

def test_old_paid_repair_receipt_revalidated_without_rewrite(tmp_path, monkeypatch):
    # This offline receipt fixture does not exercise a local dictionary service.
    monkeypatch.setattr(p, 'inspect_spelling', lambda text: {'state':'UNAVAILABLE','words':[]})
    store,ch,a,text=case(tmp_path); token=p.key(ch,a,'accepted',text)
    p.put_receipt(store,a['id'],'accepted',token,dict(reason='old',policy_244=True,creative_revision='creative-value-2415-v1',copy_revision=p.COPY_REVISION,copy_provider='openrouter',copy_model='openai/gpt-6-luna'))
    g=Mock();g.run.return_value=NS(text=json.dumps(verdict()))
    assert not p.revalidate_ready_244(store,g,ch,a,text)
    assert not p.revalidate_ready_244(store,g,ch,a,text)
    assert g.run.call_count==1 and g.run.call_args.kwargs['purpose']=='reader_gate'
    assert p.get_receipt(store,a['id'],'accepted',token)['creative_revision']==policy.REVISION
