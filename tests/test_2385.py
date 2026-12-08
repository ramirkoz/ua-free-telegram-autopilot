import json
from pathlib import Path
from types import SimpleNamespace as NS
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,Decision,ChannelPolicy
from telegram_autopilot.v2.editorial_integrity_2385 import creative_evidence,regional_copy_issues
from telegram_autopilot.v2.editorial_owner_2368 import source_reason,copy_issues
from telegram_autopilot.v2.freshness_fence_241 import strict_runtime_source_rejection_2367 as fence
from telegram_autopilot.v2.creative_restart_2385 import recover_creative_2385
from telegram_autopilot.v2.start_fence_2367 import retire_prestart_unattempted_2367
from telegram_autopilot.v2.editorial import EditorialEngine
from telegram_autopilot.article_extractor import extract_article_content
from test_2334_ready_buffer_preflight import _store
ROWS={r['id']:r for r in json.loads((Path(__file__).parent/'fixtures/live_2385.json').read_text(encoding="utf-8"))}
C=ChannelConfig(2,'ПРОДАНО!','@test',policy=ChannelPolicy(channel_id=2));R=ChannelConfig(3,'ГРОМАДИ','@test',mode=ChannelMode.MONITORING)
NOW=datetime.fromisoformat('2026-12-07T13:01:00+02:00');START=NOW.isoformat()
@pytest.mark.parametrize('i',[128310,128317,128334,128342,128348])
def test_creative_evidence(i):
 a=ROWS[i];assert creative_evidence(a) in a['raw_text'] and len(creative_evidence(a))>=20;assert not source_reason(C,a)
@pytest.mark.parametrize('i',[128352,128410,128335,128336,128407,128411,128420,128177,127670])
def test_no_recheck_unqualified(i):assert not creative_evidence(ROWS[i])
def test_owner_and_regional():
 assert source_reason(C,ROWS[128177]).startswith('CREATIVE_ROUTINE_EQUITY')
 assert source_reason(C,ROWS[127670]).startswith('CREATIVE_NICHE')
 for i in (128003,127629):assert not source_reason(C,ROWS[i])
 assert source_reason(R,ROWS[128314])=='MONITORING_SERVICE_SLOGAN_2385'
 assert not source_reason(R,ROWS[128372]);assert regional_copy_issues(ROWS[128338],ROWS[128338]['final_text'])
 assert not regional_copy_issues(ROWS[128338],'У клубі тренуються діти. Працюють вісім вікових груп.')
@pytest.mark.parametrize('i',[128277,128175,127783])
def test_rolling_actual(i):
 a=ROWS[i];assert not fence(a['source_published_at'],START,discovered_at=a['discovered_at'],now=NOW,rolling_window_hours=24,allow_prestart=True)
 assert fence(a['source_published_at'],START,discovered_at=a['discovered_at'],now=NOW,rolling_window_hours=24)=='SOURCE_PREDATES_RUNTIME_START'
def test_rolling_still_fail_closed():
 for stamp,reason in [('','SOURCE_DATE_UNVERIFIED'),('2026-12-06T12:59:00+02:00','SOURCE_TOO_OLD_2321'),('2026-12-07T13:10:00+02:00','SOURCE_DATE_IN_FUTURE')]:assert fence(stamp,START,now=NOW,rolling_window_hours=24,allow_prestart=True)==reason
 assert fence('2026-12-07T12:00:00+02:00',START,now=NOW,rolling_window_hours=24,allow_prestart=True,discovered_at='')=='SOURCE_DISCOVERY_UNVERIFIED_2321'

def test_transactional_recovery(tmp_path):
 s=_store(tmp_path)
 with s.connect() as con:
  con.execute("INSERT INTO channels(id,name,telegram_chat_id,enabled,channel_mode,max_age_hours,created_at,updated_at) VALUES(2,'ПРОДАНО!','',1,'editorial',24,?,?)",(START,START))
  con.execute("INSERT INTO sources(id,channel_id,kind,name,url,enabled,initialized,last_checked_at) VALUES(20,2,'rss','Test','https://example.org/feed',1,1,?)",(START,))
  def put(i,key,stage='SELECTED',decision='REJECT',journal=False,manual=False,stamp=None):
   a=ROWS[i];aid=con.execute("INSERT INTO articles(channel_id,source_id,external_id,title,source_url,canonical_source_url,raw_text,source_published_at,discovered_at,stage,decision,blocked_by,reject_reason,ready_at,final_text) VALUES(2,20,?,?,?,?,?,?,?,?,?,'QUALITY',?,?,?)",(key,a['title'],'https://example.org/'+key,'https://example.org/'+key,a['raw_text'],stamp or a['source_published_at'],a['discovered_at'],stage,decision,a['reject_reason'],a['ready_at'] if stage=='ARCHIVED' else '',a['final_text'] if stage=='ARCHIVED' else '')).lastrowid
   con.execute("INSERT INTO jobs(article_id,channel_id,job_type,state,priority,available_at,created_at,updated_at) VALUES(?,2,'process',?,10,?,?,?)",(aid,'DONE' if decision=='REJECT' else 'QUEUED',START,START,START))
   if journal:con.execute("INSERT INTO publication_delivery_journal(article_id,channel_id,state,updated_at) VALUES(?,2,'UNKNOWN',?)",(aid,START))
   if manual:con.execute("INSERT INTO editorial_actions(article_id,channel_id,action,created_at) VALUES(?,2,'approve',?)",(aid,START))
   return aid
  ok=put(128310,'good');ready=put(128277,'ready',stage='ARCHIVED');pending=put(128334,'pending',stage='COLLECTED',decision='PENDING');unknown=put(128317,'unknown',journal=True);manual=put(128342,'manual',manual=True);stale=put(128348,'stale',stamp='2026-12-05T12:00:00+02:00');bad=put(128335,'bad')
 assert retire_prestart_unattempted_2367(s,START)==0
 assert recover_creative_2385(s,START)==2
 assert recover_creative_2385(s,START)==0
 assert s.get_article(ok)['decision']=='PENDING';assert s.get_article(ready)['stage']=='READY';assert s.get_article(pending)['decision']=='PENDING'
 for i in (unknown,manual,stale,bad):assert s.get_article(i)['decision']=='REJECT'
 assert s.delivery_journal(unknown)['state']=='UNKNOWN'

def test_selector_recheck_uses_validated_quote():
 a=ROWS[128310]; e=EditorialEngine.__new__(EditorialEngine);e.store=None;e.learning=NS(topic_assessment=lambda *args:NS(hard_suppress=False,fit_adjustment=0),topic_memory_block=lambda *args:'');e._coverage_reviews_234={}
 no={'decision':'reject','reason':'Звичайний профіль художника.','angle':'','source_quote':'','retellable':False,'broad':False,'hook_type':''}
 yes={'decision':'publish','reason':'Цифрові світи реагують на музику.','angle':'Біомеханічні цифрові скульптури реагують на музику в реальному часі.','source_quote':'she creates biomechanical visuals that react to music and change in real time.','retellable':True,'broad':True,'hook_type':'design'}
 def run(prompt,**kw):
  calls.append(prompt);raw=json.dumps(no if len(calls)==1 else yes);kw['validator'](raw);return NS(text=raw,provider='openrouter',model='mock')
 calls=[];e.gateway=NS(run=run);out=e._select_editorial(C,a);assert out.decision==Decision.PUBLISH;assert len(calls)==2
 assert 'ПОВТОРНА ОЦІНКА' in calls[1]
 calls=[];yes['source_quote']='An invented quote not in the article.';assert e._select_editorial(C,a).decision==Decision.REJECT

def test_exact_schema_article_body():
 url='https://www.designboom.com/art/giant-face/';title='Giant face floats above Tokyo';body=('The artist built a large floating artwork from a photograph of an anonymous volunteer. The sculpture was raised over a public park as part of an installation. The public saw the object from the ground during the event. The work explores the anonymity of urban life. ')
 def html(u):return '<html><head><title>'+title+'</title><script type="application/ld+json">'+json.dumps({'@type':'NewsArticle','headline':title,'url':u,'articleBody':body})+'</script></head><main><div>Shop related stories</div><article><p>Other product cards</p></article></main></html>'
 assert extract_article_content(html(url),url).text==body.strip()
 assert body.strip() not in extract_article_content(html('https://www.designboom.com/art/other/'),url).text
