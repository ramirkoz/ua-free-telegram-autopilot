"""Actual operator source and delivered copy, with offline model-response fixtures."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import pytest
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, ChannelPolicy, Decision
from telegram_autopilot.v2.editorial import EditorialEngine, EditorialOutcome, prepublish_quality_issues, _monitoring_limits
from telegram_autopilot.v2.ai_gateway import AIResult
from telegram_autopilot.v2.editorial_voice_2392 import copy_issues
from telegram_autopilot.v2.reader_gate_2359 import review, parse_verdict
from telegram_autopilot.v2.economy_2371 import copy_prompt
from telegram_autopilot.v2.full_story_2357 import final_story_loss_2357
from telegram_autopilot.v2.focused_rewrite import focused_rewrite_instructions
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2 import editorial as ed

A=json.loads((Path(__file__).parent/'fixtures/live_2392.json').read_text(encoding='utf8'))
C=ChannelConfig(2,'ПРОДАНО!','@test',mode=ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=2))
GOOD=('У Великій Британії родина заплатила 90 фунтів за чотири квитки на зустріч із Санта-Клаусом, але замість живої людини побачила комп’ютерного Санту, який не розмовляв.\n\n'
      'Відео родини в TikTok викликало хвилю критики. Організатори перепросили, пояснили проблеми технічним збоєм і запропонували відвідувачам, яких він зачепив, повністю повернути гроші.')

def verdict(**overrides):
    return json.dumps(dict(dict(clear=True,coherent=True,natural_ukrainian=True,complete=True,grounded=True,interesting=True,lead=True,concise=True,reason='Родина заплатила за зустріч, але побачила комп’ютерного Санту.'),**overrides))

def engine():
    e=EditorialEngine.__new__(EditorialEngine);e.store=Mock();e.learning=NS(style_memory_block=lambda *args:'');e.gateway=Mock();return e

def test_actual_delivered_santa_fails_both_writer_and_prepublish():
    issues=prepublish_quality_issues(C,A,A['final_text'])
    assert any('EDITORIAL_VOICE_2392' in i for i in issues)
    assert any('EDITORIAL_LOST_LEAD_2392' in i for i in issues)
    g=Mock();assert review(g,C,A,A['final_text'])[0];g.run.assert_not_called()
    e=engine()
    def run(prompt,**kw):
        assert kw['purpose']=='writer';assert 'Розкажи історію' in prompt
        with pytest.raises(ValueError,match='EDITORIAL_VOICE_2392'):kw['validator'](A['final_text'])
        kw['validator'](GOOD);return AIResult(GOOD,'openrouter','mock','offline control')
    e.gateway.run.side_effect=run
    with patch.object(ed,'apply_local_languagetool_detailed',return_value=NS(changes=[],text=GOOD)):
        out=e.write(C,A,EditorialOutcome(Decision.PUBLISH,reason='control',angle='Заплатили за зустріч, отримали цифрового персонажа.'))
    assert out.final_text==GOOD;assert e.gateway.run.call_count==1

def test_concise_santa_passes_full_local_checks():
    assert len(GOOD)<len(A['final_text'])*0.55
    assert not prepublish_quality_issues(C,A,GOOD)
    lo,hi,hard=_monitoring_limits(C,A,900)
    assert lo<=330 and hard==900
    assert not final_story_loss_2357(A['final_text'],GOOD,900,concise=True)
    assert final_story_loss_2357(A['final_text'],GOOD,900)
    assert final_story_loss_2357('Дослідники вважають, що це може бути важливо. Поки не доведено.', 'Дослідники довели.',900,concise=True)
    assert prepublish_quality_issues(C,A,GOOD.replace('90 фунтів','9000 фунтів'))

def test_reader_requires_explicit_lead_and_concise_and_blocks_contradiction():
    obj=json.loads(verdict());del obj['lead']
    with pytest.raises(ValueError,match='MISSING_BOOLEAN'):parse_verdict(json.dumps(obj),True,story_contract=True)
    assert parse_verdict(verdict(lead=False,reason='LOST_LEAD: факт захований'),True,story_contract=True)[0]==('lead',)
    assert parse_verdict(verdict(concise=False,reason='PADDED_COPY: зайві деталі'),True,story_contract=True)[0]==('concise',)
    with pytest.raises(ValueError,match='CONTRADICTORY'):parse_verdict(verdict(reason='VOICE: канцелярит'),True,story_contract=True)
    issues,reason=parse_verdict(verdict(interesting=False,lead=False,reason='LOST_LEAD: факт захований'),True,story_contract=True)
    assert 'lead' in issues and not reason.startswith('NO_STORY:')
    g=Mock()
    def run(prompt,**kw):
        assert 'lead, concise' in prompt and 'Не став true лише тому' in prompt
        r=verdict();kw['validator'](r);return NS(text=r)
    g.run.side_effect=run
    assert review(g,C,A,GOOD)[0]==()

def test_targeted_editor_can_shorten_old_ready_without_losing_source_checks():
    e=engine();lo,hi,hard=_monitoring_limits(C,A,900)
    def run(prompt,**kw):
        assert kw['purpose']=='final_editor';assert 'прибери воду, але не істотні факти' in prompt
        kw['validator'](GOOD);return AIResult(GOOD,'openrouter','mock','offline control')
    e.gateway.run.side_effect=run
    assert e._final_edit(C,A,A['final_text'],min_chars=lo,max_chars=hi,hard_max_chars=hard, trusted_only=True,fail_closed=True,repair_focus='EDITORIAL_LOST_LEAD_2392')==GOOD
    assert e.gateway.run.call_count==1
    assert 'Винеси підтверджену оплату' in focused_rewrite_instructions(dict(A,last_error_code='PREPUBLISH_QA',retry_count=1,last_error_detail='EDITORIAL_LOST_LEAD_2392'))
    assert 'Перебудуй початок' in retry_instruction_2370(ValueError('EDITORIAL_VOICE_2392'))

def test_other_topics_no_generic_ban_or_minimum_length_penalty():
    records=json.loads((Path(__file__).parent/'fixtures/live_2391.json').read_text(encoding='utf8'))
    for r in records:
        if r['id'] in (131305,130804,131386,131376,131441):
            assert not copy_issues('science' if r['id']==131441 else 'creative',r,r['final_text'])
    assert not copy_issues('regional',A,'У громаді відновили електропостачання.')
    no_reversal={'raw_text':'A family spent £90 on tickets to a festival. The event was held in May.'}
    assert not copy_issues('creative',no_reversal,'Відбувся фестиваль.')
