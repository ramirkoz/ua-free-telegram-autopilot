import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.editorial_policy_2390 import thin_source,creative_reason,regional_reason,repair_copy,copy_issues
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.editorial import EditorialEngine,hard_editorial_reject,prepublish_quality_issues
from telegram_autopilot.v2.reader_gate_2359 import parse_verdict
from telegram_autopilot.v2.metric_2390 import normalize
from telegram_autopilot.v2.numeric_grounding import unsupported_numbers
from telegram_autopilot.v2.editorial_integrity_2385 import creative_evidence
A={r['id']:r for r in json.loads((Path(__file__).parent/'fixtures/live_2390.json').read_text(encoding='utf8'))}
C={i:ChannelConfig(i,n,'@test',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
def test_real_thin_source_and_pre_ai_recovery(monkeypatch):
 a=A[131195];assert thin_source(a);assert hard_editorial_reject(C[1],a)=='EDITORIAL_SOURCE_INTRO_ONLY_2390'
 assert not thin_source(A[131202]);assert not thin_source({'title':'Research on new materials','raw_text':'Researchers created a new material. It absorbs water.'})
 e=EditorialEngine.__new__(EditorialEngine);e.store=Mock();e.gateway=Mock();e.store.get_article.return_value=a;e.store.get_channel.return_value=C[1]
 fetch=Mock(side_effect=lambda item,url,**kw:(item,'fulltext_insufficient'))
 monkeypatch.setattr('telegram_autopilot.v2.commercial_fulltext_233.enrich_exact_commercial_article_233',fetch)
 assert e.process_article(a['id']).reason=='EDITORIAL_SOURCE_INTRO_ONLY_2390';assert fetch.call_args.kwargs['force'];e.gateway.run.assert_not_called()
@pytest.mark.parametrize('id,reason',[(131144,'CREATIVE_ROUTINE_REISSUE_2390'),(131259,'CREATIVE_ROUTINE_COLLAB_TEASER_2390')])
def test_commercial_veto(id,reason):
 a=A[id];assert source_reason(C[2],a)==reason;assert hard_editorial_reject(C[2],a)==reason;assert not creative_evidence(a)
 for i in (131147,131247):assert not source_reason(C[2],A[i])
 assert not creative_reason({'title':'Company reissues a classic car','raw_text':'Originally designed in 1970, the car is on sale with a new patented mechanism.'})
def test_reader_contradiction():
 o=dict(clear=True,coherent=True,natural_ukrainian=True,complete=True,grounded=True,reason='Указано лише подію та її місце, але не пояснено, що сталося та чому це цікаво.')
 with pytest.raises(ValueError,match='CONTRADICTORY'):parse_verdict(json.dumps(o))
 o['reason']='Коротке повідомлення містить подію і місце.';assert not parse_verdict(json.dumps(o))[0]
 o['reason']='NO_STORY: рутинний анонс';o['complete']=False;assert parse_verdict(json.dumps(o))[0]==('complete',)
def test_real_metric_and_fidelity():
 a=A[131147];t=normalize(a,a['final_text']);assert '97 км/год' in t and '666 км' in t and '1081 Н·м' in t;assert not unsupported_numbers(a['raw_text'],t)
 assert copy_issues('creative',a,'Розганяється до 100 км/год.')[0].startswith('METRIC_CONVERSION_2390')
 assert not copy_issues('creative',a,t)
 assert unsupported_numbers('The car travels 60 mph.','До 98 км/год.')==['98']
 assert unsupported_numbers('The car travels 60 mph.','97 кг.')==['97']
 assert not unsupported_numbers('The car travels 60 mph.','97 км/год.')
 assert normalize({'raw_text':'The room measures 2,150 square feet.'},'Площа — 2 150 квадратних футів.')=='Площа — 200 м².'
 assert normalize({'raw_text':'Temperature is 68°F.'},'Температура 68 °F.')=='Температура 20 °C.'
 assert normalize({'raw_text':'The item costs 50 pounds sterling.'},'Ціна — 50 фунтів стерлінгів.')=='Ціна — 50 фунтів стерлінгів.'
def test_real_unique_desk():
 a=A[131247];t=repair_copy(a,a['final_text']);assert 'Унікальний стіл' in t;assert not copy_issues('creative',a,t);assert copy_issues('creative',a,a['final_text']);assert repair_copy({'raw_text':'disposable table'},'Одноразовий стіл.')=='Одноразовий стіл.'
def test_regional_scope():
 assert regional_reason(A[131208])=='MONITORING_STALE_VOLUNTEER_CEREMONY_2390';assert not regional_reason(A[131253]);assert not source_reason(C[3],A[131204]);assert not source_reason(C[3],A[131264]);assert not source_reason(C[3],A[131039])

def test_ready_veto_and_delivery_receipt_preservation():
 from telegram_autopilot.v2.runtime import _reject_source_ineligible_ready_2330
 s=Mock();s.get_channel.return_value=C[2];s.ready_articles.return_value=[A[131144],A[131147],A[131247]];s.delivery_journal.return_value=None
 assert _reject_source_ineligible_ready_2330(s,2)==1;s.reject_editorial_article.assert_called_once_with(131144,'CREATIVE_ROUTINE_REISSUE_2390')
 s.reset_mock();s.delivery_journal.side_effect=lambda aid: {'state':'UNKNOWN'} if aid==131144 else None
 assert _reject_source_ineligible_ready_2330(s,2)==0;s.reject_editorial_article.assert_not_called()

def test_real_prepublication_metric_and_copy():
 a=A[131147];t=normalize(a,a['final_text']);assert not any('METRIC_CONVERSION_2390' in i or 'AI додав число' in i for i in prepublish_quality_issues(C[2],a,t))
 a=A[131247];t=repair_copy(a,a['final_text']);assert not any('ONE_OF_A_KIND_2390' in i for i in prepublish_quality_issues(C[2],a,t))

def test_numerical_same_value_not_dimension_proof():
 a={'raw_text':'The test involved 100 measurements. The car reached 60 mph.'}
 assert copy_issues('science',a,'Машина досягла 100 км/год.');assert not copy_issues('science',a,'Машина досягла 97 км/год.')
 assert not copy_issues('science',{'raw_text':'The car reached 60 mph. A different car reached 100 km/h.'},'Інше авто досягло 100 км/год.')

def test_preparation_cost_split(tmp_path):
 from datetime import datetime,timezone
 from telegram_autopilot.v2.storage import V2Store,now_iso
 from telegram_autopilot.v2.ai_economics_237 import runtime_economics_snapshot
 s=V2Store(tmp_path/'cost.db')
 with s.connect() as c:
  c.execute('INSERT INTO channels(id,name,created_at,updated_at) VALUES(1,?,?,?)',('CTRL+UA',now_iso(),now_iso()))
  c.execute("INSERT INTO sources(id,channel_id,kind,name,url) VALUES(1,1,'rss','Source','https://example.org/feed')")
  for i,ready in [(1,'2026-12-09T08:30:00Z'),(2,'2026-12-09T09:30:00Z')]:
   c.execute("INSERT INTO articles(id,channel_id,source_id,external_id,canonical_source_url,discovered_at,ready_at,stage,decision) VALUES(?,1,1,?,?,?,?,'PUBLISHED','PUBLISH')",(i,str(i),f'https://example.org/{i}',ready,ready))
   c.execute("INSERT INTO publication_delivery_journal(article_id,channel_id,state,committed_at) VALUES(?,1,'COMMITTED','2026-12-09T09:45:00Z')",(i,))
  for i,at,cost in [(1,'2026-12-09T08:10:00Z',.03),(1,'2026-12-09T09:15:00Z',.001),(2,'2026-12-09T09:20:00Z',.02)]:
   c.execute("INSERT INTO ai_usage_events(article_id,channel_id,created_at,provider,purpose,actual_openrouter_usd) VALUES(?,1,?,'openrouter','writer',?)",(i,at,cost))
 result=runtime_economics_snapshot(s,'2026-12-09T09:00:00Z',now=datetime(2026,12,9,10,tzinfo=timezone.utc));p=result['preparation_cost_2390']
 assert result['committed_posts']==2 and result['actual_openrouter_usd']==.021
 assert p['before_runtime']=={'posts':1,'runtime_openrouter_usd':.001,'before_runtime_recorded_usd':.03}
 assert p['ready_during_runtime']=={'posts':1,'runtime_openrouter_usd':.02,'before_runtime_recorded_usd':0.0}
