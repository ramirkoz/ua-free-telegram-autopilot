import json,sqlite3,tempfile,unittest
from pathlib import Path
from sqlite_fixture_2374 import connect as fixture_connect
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.editorial import EditorialEngine,hard_editorial_reject
from telegram_autopilot.v2.event_memory import regional_relation_2372,_relation
from telegram_autopilot.v2.regional_daily_event_231 import regional_daily_relation
from telegram_autopilot.v2.openrouter_catalog import OpenRouterModel,candidate_models_for_task,_price
from telegram_autopilot.v2.cost_quality_232 import automatic_model_approved,estimated_request_usd,retry_instruction_2370
from telegram_autopilot.v2.ai_cost_2360 import reserve_paid_attempt
from telegram_autopilot.v2.ai_gateway import AIGateway,GatewayExhausted
from telegram_autopilot.v2 import ai_gateway as ag
from telegram_autopilot.v2.publisher import Publisher
FIX=json.loads((Path(__file__).parent/'fixtures/live_2371_source_controls.json').read_text(encoding="utf-8"))
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
class Tests(unittest.TestCase):
 def test_owner_negatives_actual_source(self):
  for mid in ['2262','2270','2275','1511','1518']:
   a=FIX[mid];c=C[a['channel_id']]
   with self.subTest(mid=mid):
    self.assertEqual(EditorialEngine.select(None,c,a).decision,Decision.REJECT)
    self.assertTrue(hard_editorial_reject(c,a))
 def test_owner_negative_rules_do_not_block_positive_controls(self):
  from telegram_autopilot.v2.editorial_source_topic_2319 import editorial_source_topic_reason_2319
  for mid in ['2265','2269','1496','1501','1506']:
   a=FIX[mid];self.assertNotEqual(editorial_source_topic_reason_2319(C[a['channel_id']],a),'OWNER_LOW_VALUE_2372')
 def test_live_cross_source_duplicates(self):
  for old,new in [('5905','5908'),('5905','5915'),('5907','5917'),('5929','5944'),('5940','5945'),('5941','5968'),('6042','6044')]:
   with self.subTest(old=old,new=new):self.assertEqual(_relation(FIX[new],FIX[old]),'DUPLICATE')
 def test_material_changes_and_distinct_events(self):
  for old,new in [('6020','6042'),('5902','6007'),('5940','5941')]:
   with self.subTest(old=old,new=new):self.assertNotEqual(_relation(FIX[new],FIX[old]),'DUPLICATE')
  a=FIX['5940'];b=dict(FIX['5945']);b['source_published_at']='2026-11-29T09:55:22+02:00';self.assertNotEqual(_relation(b,a),'DUPLICATE')
  b=dict(FIX['5945']);b['raw_text']=b['raw_text'].replace('однією смугою','двома смугами');self.assertNotEqual(_relation(b,a),'DUPLICATE')
 def test_forecast_numeric_identity_and_changes(self):
  a=FIX['6039'];b=dict(a,id=999999,source_id=999,raw_text='Попередження про ожеледицю. Вітер північно-східний 7-12 м/с. Температура вночі 4-6° морозу, вдень від 1° до 3° морозу.')
  self.assertEqual(regional_relation_2372(b,a),'DUPLICATE');b['raw_text']=b['raw_text'].replace('7-12','9-14');self.assertNotEqual(regional_relation_2372(b,a),'DUPLICATE')
 def test_discovery_does_not_promote_grok_or_unknown(self):
  def row(id,p=.0000001,q=.0000002):return OpenRouterModel(id,id,p,q,100000,4,False)
  rows=[row('x-ai/grok-4.3'),row('x-ai/grok-5'),row('openai/gpt-7-luna'),row('openai/gpt-5.6-luna'),row('openai/gpt-6-luna-pro',.0001,.0001)]
  for strategy in ['economy','balanced','quality']:
   with patch('telegram_autopilot.v2.openrouter_catalog.model_catalog',return_value=rows):
    for purpose in ['writer','final_editor','rewrite','complex_rewrite']:
     self.assertEqual([r.id for r in candidate_models_for_task(purpose=purpose,prompt_chars=12000,max_output_tokens=1100,strategy=strategy)],['openai/gpt-5.6-luna'])
  self.assertFalse(automatic_model_approved('x-ai/grok-4.3','reader_gate'));self.assertEqual(_price(None),float('inf'))
 def test_article_budget_preflight(self):
  with tempfile.TemporaryDirectory() as td:
   db=Path(td)/'test.db'
   with fixture_connect(db) as con:
    con.executescript('create table ai_article_budget_2360(article_id integer primary key,attempts integer,editorial_attempts integer);create table ai_usage_events(article_id integer,provider text,actual_openrouter_usd real);insert into ai_usage_events values(1,\'openrouter\',0.008);')
   store=NS(connect=lambda:fixture_connect(db));self.assertFalse(reserve_paid_attempt(store,1,purpose='writer',projected_usd=.003));self.assertTrue(reserve_paid_attempt(store,1,purpose='writer',projected_usd=.001))
 def test_gateway_unknown_route_denied_before_transport(self):
  store=Mock();g=AIGateway(store);cfg=NS(ai_mode='openrouter',openrouter_models=[])
  g._runtime_slots=Mock(return_value=[]);g._openrouter_task_slots=Mock(return_value=[ag.legacy_ai.Slot(20,'openrouter','x-ai/grok-4.3','Grok')]);g._call_slot=Mock()
  prices=[OpenRouterModel('x-ai/grok-4.3','Grok',0.0000001,0.0000001,100000,4,False)]
  with patch.object(ag,'load_secrets',return_value=cfg),patch.object(ag,'model_catalog',return_value=prices):
   with self.assertRaises(GatewayExhausted):g.run('Test',purpose='writer')
  g._call_slot.assert_not_called()
 def test_manual_config_unchanged(self):
  g=AIGateway(Mock());cfg=NS(openrouter_models=['x-ai/grok-4.3','openai/gpt-6-luna'])
  self.assertEqual([s.model for s in g._openrouter_task_slots(cfg,purpose='writer',prompt_chars=100,max_output_tokens=100)],cfg.openrouter_models)
 def test_media_layout_fallback_keeps_full_gate(self):
  a={'id':123,'title':'Article title about research','raw_text':'Source body','article_layout_json':json.dumps({'delivery_proof':'KEEP'}),'canonical_source_url':'https://example.org/article'}
  st=Mock();st.get_article.return_value=a;c=ChannelConfig(2,'ПРОДАНО!','',policy=ChannelPolicy(channel_id=2,media_policy='required'))
  layout={'featured':'image|https://example.org/article.jpg','featured_meta':{'provenance':'jsonld_article_image'}};page=NS(title=a['title'],media_urls=[],article_layout_json=json.dumps(layout))
  with patch('telegram_autopilot.collector.hydrate_article_page',return_value=page),patch('telegram_autopilot.v2.publisher.build_publication_media_bundle',side_effect=[NS(count=0),NS(count=1)]):
   _,_,outcome=Publisher(st)._recover_missing_source_media(c,a,a['canonical_source_url'],set())
  self.assertEqual(outcome,'recovered');self.assertIn('article.jpg',st.update_article.call_args.kwargs['media_json']);self.assertEqual(json.loads(st.update_article.call_args.kwargs['article_layout_json'])['delivery_proof'],'KEEP')
  st.reset_mock();layout['featured_meta']['provenance']='rejected_foreign';page.article_layout_json=json.dumps(layout)
  with patch('telegram_autopilot.collector.hydrate_article_page',return_value=page),patch('telegram_autopilot.v2.publisher.build_publication_media_bundle',return_value=NS(count=0)):
   _,_,outcome=Publisher(st)._recover_missing_source_media(c,a,a['canonical_source_url'],set())
  self.assertEqual(outcome,'no_source_media');st.update_article.assert_not_called()
 def test_language_retry_is_targeted(self):
  self.assertTrue(retry_instruction_2370(ValueError('AI не повернув природний український текст')))
