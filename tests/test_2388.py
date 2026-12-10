"""Owner feedback regression, short source snippets of live cases and synthetic controls."""
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy
from telegram_autopilot.v2.editorial_owner_2368 import source_reason,copy_issues
from telegram_autopilot.v2.editorial import hard_editorial_reject,restore_practical_literals,_rc111_prepare_candidate
from telegram_autopilot.v2.editorial_policy_2388 import clean_popular_copy,price_issue
from telegram_autopilot.v2.economy_2371 import copy_prompt
from telegram_autopilot.v2.virality_2369 import guidance
from telegram_autopilot.v2.reader_gate_2359 import review
from telegram_autopilot.fact_guard import article_actionable_source_urls,strip_monitoring_nonform_urls,validate_fact_guard
from test_2216_priority_age_and_entity_qa import _seed_backlog,_picked_source

C={i:ChannelConfig(i,str(i),'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i in (1,2,3)}

def test_actual_slutwalk_topic_reject_but_not_science():
 a={'title':"'We Fought to Be There:' SlutWalk Miami Canceled After Police Hostility",'raw_text':'Organizers decided to call off the march after police arrived.'}
 assert source_reason(C[1],a)=='SCIENCE_NONSCIENCE_ACTIVISM_2388'
 assert hard_editorial_reject(C[1],a)=='SCIENCE_NONSCIENCE_ACTIVISM_2388'
 assert not source_reason(C[1],a|{'title':'Study measures social effects of SlutWalk protests'})
 assert not source_reason(C[2],a)

def test_positive_science_and_porsche():
 a={'title':'Mathematician reports eight career-defining AI-assisted solutions','raw_text':'Mathematician claims eight new results using Claude. Work has not yet been verified.'}
 b={'title':"Most Owners Won't Drive Their Boxster EV In The Winter, But Porsche Still Tests For It",'raw_text':'The prototype charged from 44% to 97% in just over 31 minutes. The peak was 146 kW.'}
 assert not source_reason(C[1],a);assert not source_reason(C[2],b)
 assert 'Porsche Boxster' in guidance(C[2]);assert 'SlutWalk Miami' in guidance(C[1]);assert 'Тематичність є обов’язковою' in guidance(C[1])

@pytest.mark.parametrize('cid',[1,2])
def test_all_copy_and_reader_prompts_owner_policy(cid):
 a={'title':'New study','raw_text':'The researchers reported a new result.'}
 args=dict(source_name='Test',title=a['title'],source=a['raw_text'],minimum=700,maximum=850,hard=900)
 for draft in [None,'Draft.']:
  p=copy_prompt(C[cid],**args,draft=draft)
  assert 'шаблонних дисклеймерів' in p and 'реальну невизначеність' in p and 'ПРІОРИТЕТ ВЛАСНИКА 2.3.88' not in p
  assert a['raw_text'] in p and '<<<END SOURCE' in p
 g=Mock()
 def run(prompt,**kwargs):
  assert 'Не вимагай шаблонних дисклеймерів' in prompt and 'реальну невизначеність' in prompt
  raw=json.dumps(dict(lead=True,concise=True,clear=True,coherent=True,natural_ukrainian=True,complete=True,grounded=True,interesting=True,reason='Факт передано.'))
  kwargs['validator'](raw);return SimpleNamespace(text=raw)
 g.run.side_effect=run
 assert review(g,C[cid],a,'Дослідники повідомили про новий результат.')[0]==()

def test_cleanup_preserves_actual_qualifiers_and_quotes():
 lead='Дослідники припускають, що новий матеріал здатний накопичувати енергію. Під час експерименту зразки витримали кілька циклів заряджання.'
 assert clean_popular_copy(lead+' Потрібні подальші дослідження.')==lead
 assert clean_popular_copy(lead+' Це лише гіпотеза, а не відкриття.')==lead
 important='Дослідники припускають, що результат може залежати від температури. У досліді брали участь лише миші, а не люди.'
 assert clean_popular_copy(important)==important
 quoted=lead+' Автор сказав: «Потрібні подальші дослідження.»'
 assert clean_popular_copy(quoted)==quoted
 assert clean_popular_copy('Результати потребують додаткової перевірки.')=='Результати потребують додаткової перевірки.'

def test_exact_price_not_rounded_or_footer_card():
 a={'title':'Jeff Koons’ $1.2 Million Hublot Started With a Magic Trick','raw_text':'The watch was reimagined as a one-of-a-kind high-jewelry piece priced at $1.205 million USD. Read Full Article Other watches cost $9 million.'}
 for t in ['Годинник прикрашено діамантами.','Ціна 1,2 млн доларів США.','Ціна 1,205 млн євро.']:
  assert price_issue(a,t).startswith('CREATIVE_HEADLINE_PRICE_MISSING_2388')
 assert not price_issue(a,'Ціна становить 1,205 млн доларів США.')
 assert not price_issue(a,'Ціна становить 1 205 000 доларів США.')
 assert not price_issue(a|{'raw_text':'A new watch. Read Full Article Other watches cost $9 million.'},'Годинник.')
 assert any('CREATIVE_HEADLINE_PRICE_MISSING_2388' in x for x in copy_issues(C[2],a,'Годинник.'))

def test_actionable_instagram_not_publisher_cta():
 link='https://www.instagram.com/tatohubzaporizhzhia/'
 a={'title':'ТатоХаб Запоріжжя','raw_text':'Дізнатися про майбутні заходи ТатоХаб Запоріжжя можна на '+link+' Instagram-сторінці проєкту. Додаткову інформацію можна отримати за телефоном: 067 367 88 97.','source_url':'https://t.me/onenews_zp/157016'}
 assert article_actionable_source_urls(a)==[link]
 text='Інформація про майбутні заходи — на Instagram-сторінці проєкту: Додаткові відомості можна отримати за телефоном 067 367 88 97.'
 out=restore_practical_literals(a,text,hard_max_chars=750)
 assert link in out and 'проєкту: Додаткові' not in out and out.count(link)==1
 assert link in strip_monitoring_nonform_urls(a,out)
 assert not article_actionable_source_urls(a|{'raw_text':'Ми в Instagram '+link+' Підписуйтеся.'})

def test_unlocated_damage_no_blanket_short_news_veto():
 a={'raw_text':'🚧🤬😱Відомо, що в одному з районів Запоріжжя є пошкодженні житлові будинки'}
 assert source_reason(C[3],a)=='MONITORING_UNLOCATED_DAMAGE_2388'
 assert not source_reason(C[3],{'raw_text':'У Дніпровському районі Запоріжжя пошкоджено три будинки.'})

def test_science_elevated_queue_freshness(tmp_path):
 store=_seed_backlog(tmp_path,old_priority=2,fresh_priority=95,old_hours=4,fresh_hours=1,old_count=20,channel_id=1)
 assert _picked_source(store,channel_id=1)==2
 with store.connect() as con:
  assert con.execute("SELECT COUNT(*) FROM jobs WHERE state='QUEUED'").fetchone()[0]==20
