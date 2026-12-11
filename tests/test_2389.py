import json
from pathlib import Path
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,Decision,ChannelPolicy
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.editorial import EditorialEngine, EditorialOutcome,hard_editorial_reject,prepublish_quality_issues
from telegram_autopilot.v2.editorial_policy_2389 import creative_reason,correction,empty_credit,recent_correction,recent_correction_duplicate
from telegram_autopilot.v2.editorial_integrity_2385 import creative_evidence
from telegram_autopilot.v2.source_fact_integrity import non_overridable_quality_issues
from telegram_autopilot.v2.virality_2369 import guidance
from telegram_autopilot.v2.numeric_grounding import supported_numbers,unsupported_numbers
from telegram_autopilot.v2.science_reader_clarity_243 import science_plain_language_issue
from telegram_autopilot.v2.editorial_copyedit_237 import safe_copyedit_237
from telegram_autopilot.v2.reader_gate_2359 import review
from telegram_autopilot.v2.economy_2371 import selection_marker
from types import SimpleNamespace
ROWS={r['id']:r for r in json.loads((Path(__file__).parent/'fixtures/live_2389.json').read_text(encoding='utf-8'))}
C=ChannelConfig(2,'ПРОДАНО!','@test',policy=ChannelPolicy(channel_id=2));R=ChannelConfig(3,'ГРОМАДИ','@test',mode=ChannelMode.MONITORING,policy=ChannelPolicy(channel_id=3))
@pytest.mark.parametrize('i,ch,reason',[(131105,C,'CREATIVE_ROUTINE_RETAIL_ANNOUNCEMENT_2389'),(131096,R,'MONITORING_CONTEXTLESS_CAMPAIGN_CREDIT_2389')])
def test_veto_pre_ai_and_ready(i,ch,reason):
 a=ROWS[i]; assert source_reason(ch,a)==reason;assert hard_editorial_reject(ch,a,a['final_text'])==reason
 e=EditorialEngine.__new__(EditorialEngine);e.store=Mock();e.gateway=Mock();e.store.get_article.return_value=a;e.store.get_channel.return_value=ch
 assert e.process_article(i).reason==reason;e.gateway.run.assert_not_called()
def test_creative_positives_and_no_recovery():
 assert not creative_evidence(ROWS[131105]);assert 'BEAMS PLUS' in guidance(C)
 for i in (131044,130804):assert not source_reason(C,ROWS[i])
 assert not creative_reason({'title':'Brand opens first store with interactive installation','raw_text':'Visitors trigger an interactive installation that reacts to motion.'})
 assert creative_reason({'title':'Brand opens new store in Paris','raw_text':'The new store is open. Read Full Article Related Stories interactive installation reacts to music.'})
 assert creative_reason({'title':'Label unveils new collection','raw_text':'Clothing and sneakers are available now in three colorways.'})
 assert not creative_reason({'title':'Label unveils new collection','raw_text':'The shoes glow in the dark. They are available now.'})
 assert not empty_credit('ДСНС підготувала матеріали про безпеку в межах кампанії «Зимова підтримка».')
 assert any('CONTEXTLESS_CAMPAIGN_COPY' in x for x in non_overridable_quality_issues(R,ROWS[131096],ROWS[131096]['final_text']))
def test_exact_update_actual_and_guardrails():
 a,b=ROWS[131117],ROWS[130916];t=correction(a,b)
 assert 'Оновлення даних за 8 грудня' in t and '12 отримали поранення' in t and '554' not in t
 assert not prepublish_quality_issues(R,a,t);assert not non_overridable_quality_issues(R,a,t)
 for bad in (dict(a,channel_id=2),dict(a,raw_text=a['raw_text'].replace('8 грудня','7 грудня')),dict(a,raw_text=a['raw_text'].replace('19 авіаударів','20 авіаударів')),dict(a,raw_text=a['raw_text']+' Врятували двох дітей.'),dict(a,raw_text=a['raw_text'].replace('Комишувасі','Бердянську'))): assert not correction(bad,b)
 assert not correction(a,dict(b,final_text='Ще 11 людей отримали поранення.'))
 assert not correction(dict(a,raw_text=a['raw_text'].replace('ще 12','ще 11').replace('та 12','та 11')),b)
def test_receipt_required_and_writer_route(monkeypatch):
 a,b=ROWS[131117],ROWS[130916]; t=correction(a,b)
 import sqlite3
 class S:
  def __init__(self,state):self.state=state
  def connect(self):
   c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
   c.execute('CREATE TABLE articles ('+','.join(k+' TEXT' for k in b)+')');c.execute('INSERT INTO articles VALUES ('+','.join('?' for _ in b)+')',tuple(b.values()))
   for table in ('publication_delivery_journal','delivery_receipt_archive'):c.execute(f'CREATE TABLE {table}(article_id TEXT,channel_id TEXT,state TEXT)')
   c.execute('INSERT INTO publication_delivery_journal VALUES (?,?,?)',(b['id'],3,self.state));return c
 assert recent_correction(S('COMMITTED'),a)==t
 assert not recent_correction(S('UNKNOWN'),a)
 e=EditorialEngine.__new__(EditorialEngine);e.store=S('COMMITTED');e.gateway=Mock()
 monkeypatch.setattr('telegram_autopilot.v2.editorial.source_context_name',lambda *args:'')
 monkeypatch.setattr('telegram_autopilot.v2.editorial.source_body_context_name',lambda *args:'')
 out=e.write(R,a,EditorialOutcome(Decision.PUBLISH,reason='selected'));assert out.final_text==t;e.gateway.run.assert_not_called()
def test_numeric_actual_and_no_new_numbers():
 s=ROWS[131119]['raw_text']; assert '5' in supported_numbers(s);assert not unsupported_numbers(s,'Міська дитяча лікарня №5.');assert unsupported_numbers(s,'Лікарня №6.')==['6']
 s=ROWS[131113]['raw_text'];assert {'10','12','14','15','3','8','9','25'}<=supported_numbers(s);assert not unsupported_numbers(s,'Трамваї №№ 10, 12, 14, 15 до 15:00.');assert unsupported_numbers(s,'Трамвай №11.')==['11']
 assert unsupported_numbers('Ціна 2,5 млн.','Ціна 5 млн.')==['5']
 assert unsupported_numbers('До 14:30.','До 14:31.')==['14:31']
def test_reader_rules_and_clarity():
 assert not science_plain_language_issue('Уразливість у вебсервері Microsoft IIS дає доступ до системи.')
 assert science_plain_language_issue('Уразливість IIS дає доступ до системи.')
 assert 'Для експерименту дослідники' in safe_copyedit_237('Для досліду дослідники створили трубу.')
 a=ROWS[131105].copy();a['status_detail']='VIRALITY_2369_PASS: design'+selection_marker(C,a,'Store opening with garage concept')
 prompts=[]
 def run(prompt,**kw):
  prompts.append(prompt);raw=json.dumps(dict(lead=True,concise=True,clear=True,coherent=True,natural_ukrainian=True,complete=False,grounded=True,reason='NO_STORY: рутинний анонс'));kw['validator'](raw);return SimpleNamespace(text=raw)
 assert review(SimpleNamespace(run=run),C,a,a['final_text'])[0]==('complete',)
 from telegram_autopilot.v2.editorial_policy_2415 import LEGACY_REVIEW_RULE
 from telegram_autopilot.v2.editorial_core_24 import reader_prompt
 assert 'Тему вже відібрано' in prompts[0] and 'Не переоцінюй' in prompts[0]
 # Prior selection is not permission to publish owner-excluded topics.
 assert LEGACY_REVIEW_RULE in prompts[0]
 assert 'complete=false, reason=NO_STORY:' in prompts[0]
 for lane in ('science','regional'):
  assert LEGACY_REVIEW_RULE not in reader_prompt(lane,'Title','Source','Post',hook='Evidence')
