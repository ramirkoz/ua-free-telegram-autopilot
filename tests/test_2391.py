import json
from pathlib import Path
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, ChannelPolicy
from telegram_autopilot.v2.editorial_owner_2368 import source_reason, copy_issues
from telegram_autopilot.v2.editorial import hard_editorial_reject, prepublish_quality_issues, EditorialEngine
from telegram_autopilot.v2.editorial_policy_2391 import outage_facts, video_update, science_reason
from telegram_autopilot.v2.reader_gate_2359 import review
from telegram_autopilot.fact_guard import validate_fact_guard, FactGuardError
from telegram_autopilot.v2.virality_2369 import guidance
A={r['id']:r for r in json.loads((Path(__file__).parent/'fixtures/live_2391.json').read_text(encoding='utf8'))}
C={i:ChannelConfig(i,n,'@test',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i,monitoring_source_policy='connected_original')) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}

def test_restoration_veto_before_ai_and_ready():
    a=A[131399]
    assert hard_editorial_reject(C[1],a)=='SCIENCE_ROUTINE_HOUSE_LAYOUT_2391'
    assert 'SCIENCE_ROUTINE_HOUSE_LAYOUT_2391' in prepublish_quality_issues(C[1],a,a['final_text'])
    e=EditorialEngine.__new__(EditorialEngine);e.store=Mock();e.gateway=Mock();e.store.get_article.return_value=a;e.store.get_channel.return_value=C[1]
    assert e.process_article(a['id']).reason=='SCIENCE_ROUTINE_HOUSE_LAYOUT_2391';e.gateway.run.assert_not_called()
    from telegram_autopilot.v2.runtime import _reject_source_ineligible_ready_2330
    s=Mock();s.get_channel.return_value=C[1];s.ready_articles.return_value=[a,A[131441]];s.delivery_journal.return_value=None
    assert _reject_source_ineligible_ready_2330(s,1)==1;s.reject_editorial_article.assert_called_once_with(a['id'],'SCIENCE_ROUTINE_HOUSE_LAYOUT_2391')
    s.reset_mock();s.delivery_journal.return_value={'state':'UNKNOWN'};assert _reject_source_ineligible_ready_2330(s,1)==0;s.reject_editorial_article.assert_not_called()

def test_houses_not_blanket_banned():
    assert not science_reason({'title':'Tiny house living room with 3D-printed structure','raw_text':'Researchers tested a new material in the kitchen, living room and bedroom.'})
    assert not science_reason({'title':'Tiny house living room with net-zero system','raw_text':'A new net-zero system powers the kitchen, living room and bedroom.'})
    assert not source_reason(C[2],A[131399]) # creative policy remains independent, not automatic approval

@pytest.mark.parametrize('i,c',[(131305,2),(131386,2),(131376,2),(130804,2),(131441,1),(131380,1),(131429,1)])
def test_positive_topic_not_hard_rejected(i,c):
    assert not source_reason(C[c],A[i])

def test_curry_explicit_owner_calibration():
    assert 'Каррі' in guidance(C[2]);assert 'винятковий історичний рекорд' in guidance(C[2]);assert 'Буденні результати' in guidance(C[2])
    assert not hard_editorial_reject(C[2],A[131305],A[131305]['final_text'])
    g=Mock();raw=json.dumps(dict(lead=True,concise=True,clear=True,coherent=True,natural_ukrainian=True,complete=True,grounded=True,interesting=True,reason='Історично винятковий результат.'))
    def run(prompt,**kw):
        assert 'Тему вже відібрано' in prompt;assert 'Curry' in prompt;kw['validator'](raw);return type('R',(),{'text':raw})()
    g.run.side_effect=run
    assert review(g,C[2],A[131305],A[131305]['final_text'])[0]==()

@pytest.mark.parametrize('i,c',[(130266,1),(131105,2),(131144,2)])
def test_existing_negatives_retained(i,c):assert source_reason(C[c],A[i])

def test_video_update_context_and_event_first():
    a=A[131409]; assert video_update(a)
    bad=a['final_text']; good='У центрі Запоріжжя троє людей зазнали поранень. З’явилося ще відео з місця, де горів «шахед».'
    issues=copy_issues(C[3],a,bad);assert any('EVENT_FIRST_2391' in x for x in issues);assert any('FOLLOWUP_CONTEXT_2391' in x for x in issues)
    assert not any('2391' in x for x in prepublish_quality_issues(C[3],a,good))
    assert not any('2391' in x for x in copy_issues(C[3],a,good))
    assert not video_update({'raw_text':'У Запоріжжі зіткнулися два автомобілі. Опублікували відео.'})
    g=Mock();assert review(g,C[3],a,bad)[0]==('complete',);g.run.assert_not_called()

def test_two_outage_episodes_and_restoration():
    a=A[131418];assert outage_facts(a)
    good='У Запоріжжі через обстріли знеструмлювалися 34,6 тисячі споживачів. 8 грудня пошкодили електрообладнання, яке живить 31,9 тисячі родин та юридичних осіб. За пів години електропостачання відновили. Після нічного обстрілу пошкоджено дві повітряні лінії та знеструмлено 2 761 споживача. Тривають ремонтні роботи.'
    assert any('OUTAGE_MAIN_FACTS_2391' in x for x in prepublish_quality_issues(C[3],a,a['final_text']))
    assert not any('2391' in x for x in prepublish_quality_issues(C[3],a,good))
    assert any('2391' in x for x in copy_issues(C[3],a,good.replace('За пів години','')))
    assert any('2391' in x for x in copy_issues(C[3],a,good.replace('31,9 тисячі','31,9')))
    assert not any('2391' in x for x in copy_issues(C[3],A[131417],A[131417]['final_text']))

def test_roman_century_not_model():
    validate_fact_guard(A[131380],'Історія сягає XVII століття.')
    with pytest.raises(FactGuardError):validate_fact_guard(A[131380],'Історія сягає XVIII століття.')
    with pytest.raises(FactGuardError):validate_fact_guard(A[131380],'Модель XVII вийшла на ринок.')
    with pytest.raises(FactGuardError):validate_fact_guard(A[131380],'XVII століття. Модель XVII вийшла на ринок.')

def test_source_owned_kv_not_unrelated_acronym():
    validate_fact_guard(A[131429],'MiniMax використовує KV-кеш.')
    with pytest.raises(FactGuardError):validate_fact_guard({'raw_text':'MiniMax uses SSDs with MFlashKV.'},'MiniMax використовує KV-кеш.')
    with pytest.raises(FactGuardError):validate_fact_guard(A[131429],'MiniMax використовує XY-кеш.')

def test_casualty_count_and_followup_cannot_disappear():
    a=A[131409]
    assert any('CASUALTY_COUNT_MISSING_2391' in x for x in copy_issues(C[3],a,'У центрі Запоріжжя поранені люди. З’явилося ще відео.'))
    assert any('FOLLOWUP_CONTEXT_2391' in x for x in copy_issues(C[3],a,'Троє людей зазнали поранень у центрі Запоріжжя.'))
    assert any('EVENT_FIRST_2391' in x for x in copy_issues(C[3],a,'Ще відео з місця горіння «шахеда» у центрі Запоріжжя. Тут поранено три людини.'))

def test_routine_sports_only_not_curry():
    a={'title':'NBA match preview and betting odds','canonical_source_url':'https://example.org/sports/preview','raw_text':'The teams meet tonight. Here are the betting odds and starting times.'}
    assert source_reason(C[2],a)=='CREATIVE_ROUTINE_SPORTS_SERVICE_2391'
    assert not source_reason(C[2],A[131305])
    assert not source_reason(C[2],a|{'raw_text':'The first player in history set a world record.'})
