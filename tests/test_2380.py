"""2.3.80: actual 4 Dec LIVE controls and narrowly scoped contrast tests."""
import json
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import MagicMock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.editorial_integrity_2380 import (placeholder_issue,remove_empty_attribute_tail,same_delivered_fact,recent_delivered_duplicate)
from telegram_autopilot.v2.source_gap_2373 import issue,clean_tail
from telegram_autopilot.v2.editorial import validate_writer_output,prepublish_quality_issues
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2.ai_gateway import _rc111_qa_signature
from telegram_autopilot.v2.runtime import _rc111_quality_retry_limit
from telegram_autopilot.v2.storage import V2Store
F=json.loads((Path(__file__).parent/'fixtures/live_2379_controls.json').read_text(encoding="utf-8"))
def row(i,**kw):return dict(F[str(i)],**kw)
def channel(i):return ChannelConfig(i,'test','',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i))

def test_real_placeholder_tail():
 a=row(124849);t=a['final_text'];clean=remove_empty_attribute_tail(t)
 assert placeholder_issue(t) and issue(t)
 assert clean==t.rsplit(' Загиблому було',1)[0]
 assert not issue(clean) and clean_tail(t,1)==clean
 assert clean_tail(t,len(t))==t
 assert any('EDITORIAL_PLACEHOLDER_LEAK_2380' in x for x in prepublish_quality_issues(channel(3),a,t))
 with pytest.raises(ValueError,match='EDITORIAL_PLACEHOLDER_LEAK_2380'):
  validate_writer_output(a,t,min_chars=1,max_chars=2000,regional_dispatch=True)
@pytest.mark.parametrize('text',['Вік [вставити дату].','Постраждалі: [факт відсутній у джерелі].','Загиблому було — [факт відсутній у джерелі].','У повідомленні [уточнити вік] зазначено інше.'])
def test_unrepairable_placeholder_blocks(text):
 assert placeholder_issue(text);assert remove_empty_attribute_tail(text)==text
@pytest.mark.parametrize('text',['Вік постраждалого уточнюють.','Дослідники не підтвердили причину збою.','Це масив [1, 2, 3].','Розслідування триває.'])
def test_real_uncertainty_not_placeholder(text):assert not placeholder_issue(text)

def test_live_duplicate_final_fact():
 assert same_delivered_fact(row(124926),row(124883))
 assert not same_delivered_fact(row(124926),row(124849))
 assert not same_delivered_fact(row(124926,channel_id=2),row(124883))
@pytest.mark.parametrize('change',[
 {'final_text':'У Біленькому внаслідок удару БпЛА загинув 69-річний чоловік.'},
 {'final_text':'У Біленькому внаслідок удару БпЛА загинув 68-річний чоловік. Поранено жінку.'},
 {'final_text':'У Біленькому внаслідок удару БпЛА загинув 68-річний чоловік. Пошкоджено будинок.'},
 {'final_text':'У Біленькому загинув 68-річний чоловік. Удар стався на вулиці Миру.'},
 {'source_published_at':'2026-12-05T10:14:13+02:00'},
 {'raw_text':'Вчора у Біленькому загинув 68-річний чоловік. Окремий удар по місту 2 грудня.'},
 {'final_text':'У Біленькому внаслідок удару БпЛА загинув 68-річний чоловік. Його звали Юрій.'},
])
def test_not_duplicate_when_new_or_uncertain(change):
 assert not same_delivered_fact(row(124926,**change),row(124883))

def test_committed_only(tmp_path):
 store=V2Store(tmp_path/'dup.sqlite3');stamp=datetime.now(timezone.utc).isoformat();prior=row(124883);current=row(124926)
 with store.connect() as con:
  con.execute("INSERT INTO channels(id,name,telegram_chat_id,enabled,channel_mode,created_at,updated_at) VALUES(3,'R','',1,'monitoring',?,?)",(stamp,stamp))
  sid=con.execute("INSERT INTO sources(channel_id,kind,name,url,enabled) VALUES(3,'telegram','R','https://example.org',1)").lastrowid
  aid=con.execute("INSERT INTO articles(channel_id,source_id,external_id,title,source_url,canonical_source_url,raw_text,final_text,source_published_at,discovered_at,published_at,stage,decision) VALUES(3,?,?,?,?,?,?,?,?,?,?,'PUBLISHED','PUBLISH')",(sid,'prior',prior['title'],'https://example.org/a','https://example.org/a',prior['raw_text'],prior['final_text'],prior['source_published_at'],stamp,stamp)).lastrowid
 assert recent_delivered_duplicate(store,3,9999,current,window_hours=36) is None
 with store.connect() as con:
  con.execute("INSERT INTO publication_delivery_journal(article_id,channel_id,state,updated_at) VALUES(?,3,'UNKNOWN',?)",(aid,stamp))
 assert recent_delivered_duplicate(store,3,9999,current,window_hours=36) is None
 with store.connect() as con:con.execute("UPDATE publication_delivery_journal SET state='COMMITTED' WHERE article_id=?",(aid,))
 assert recent_delivered_duplicate(store,3,9999,current,window_hours=36)==aid
 assert recent_delivered_duplicate(store,3,aid,current,window_hours=36) is None

@pytest.mark.parametrize('i,code',[(124536,'MONITORING_VIDEO_CAPTION_WITHOUT_EVENT_2380'),(124775,'MONITORING_GENERAL_ADVICE_NO_LOCAL_EVENT_2380')])
def test_real_source_controls(i,code):assert source_reason(channel(3),row(i))==code
@pytest.mark.parametrize('i',[124233,124291])
def test_owner_positive(i):assert not source_reason(channel(1),row(i))
def test_practical_local_guidance_kept():
 a=row(124775,raw_text='У Запоріжжі відкрили безоплатні консультації для батьків. '+row(124775)['raw_text']);assert '2380' not in source_reason(channel(3),a)

def test_targeted_retry():
 e=ValueError('AI додав назву/модель, якої немає у джерелі: swoosh')
 assert 'swoosh' in retry_instruction_2370(e) and _rc111_qa_signature(e)=='invented_name'
 assert _rc111_quality_retry_limit(str(e))==1
 e=ValueError('EDITORIAL_PLACEHOLDER_LEAK_2380');assert retry_instruction_2370(e) and _rc111_qa_signature(e)=='placeholder_leak'
