import unittest,json
from unittest.mock import patch,Mock
from types import SimpleNamespace as NS
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision,ProviderState
from telegram_autopilot.v2.editorial import EditorialEngine,hard_editorial_reject
from telegram_autopilot.v2.virality_2369 import validate_hook,guidance
from telegram_autopilot.v2.reader_gate_2359 import parse_verdict
from telegram_autopilot.v2.editorial_copyedit_237 import safe_copyedit_237
from telegram_autopilot.v2.post_quality_2316 import post_language_issues_2316
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2.provider_api import openai_compatible_chat,ProviderAPIError
from telegram_autopilot.v2.ai_gateway import AIGateway
from telegram_autopilot.v2 import ai_gateway as ag
from telegram_autopilot.v2.support_routes_2364 import support_slots
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
class Tests(unittest.TestCase):
 def test_owner_fish(self):
  r={'title':'How Nuclear Bomb Testing Led to the Discovery of a 100-Year-Old Fish','raw_text':'A US fish lived for 130 years. Its populations are vulnerable in 22 states.'}
  for i in [1,2]:
   self.assertEqual(EditorialEngine.select(None,C[i],r).decision,Decision.REJECT)
   self.assertEqual(hard_editorial_reject(C[i],r),'OWNER_AUDIENCE_REJECT_2370')
  self.assertIn('Не вимагай світового прориву',guidance(C[1]));self.assertEqual(guidance(C[3]),'')
 def test_broad_contract(self):
  o={'decision':'publish','hook_type':'research','retellable':True,'broad':True,'angle':'Нове дослідження пояснило механізм людської пам’яті.'}
  self.assertEqual(validate_hook(o),o)
  for bad in [False,'true',None]:
   with self.assertRaises(ValueError):validate_hook(o|{'broad':bad})
 def test_reader_no_story(self):
  o={k:True for k in ['clear','coherent','natural_ukrainian','complete','grounded']};o.update(interesting=False,reason='Лише вузьколокальна довідка.')
  issues,reason=parse_verdict(json.dumps(o),True);self.assertEqual(issues,('interesting',));self.assertTrue(reason.startswith('NO_STORY:'))
  o['reason']='LOST_HOOK: втрачено ключовий факт.';self.assertTrue(parse_verdict(json.dumps(o),True)[1].startswith('LOST_HOOK:'))
  with self.assertRaises(ValueError):parse_verdict('{"clear":true',True)
 def test_case(self):
  x='у Запоріжжі відновили послугу на вул. центральній.'
  self.assertEqual(safe_copyedit_237(x),'У Запоріжжі відновили послугу на вул. центральній.')
  self.assertFalse(post_language_issues_2316(safe_copyedit_237(x)))
  self.assertIn('UA_2316_LOWERCASE_SENTENCE_START',post_language_issues_2316('у Запоріжжі відкрили зал.'))
  self.assertIn('UA_2316_LOWERCASE_SENTENCE_START',post_language_issues_2316('Завершили ремонт. відкрили зал.'))
 def test_retry_hint(self):
  self.assertIn('дослівно',retry_instruction_2370(ValueError('AI додав число, якого немає у джерелі: 4')))
  self.assertNotIn('4',retry_instruction_2370(ValueError('AI додав число, якого немає у джерелі: 4')))
  self.assertEqual(retry_instruction_2370(ValueError('unknown')), '')
 def test_charge_receipt(self):
  response={'model':'mock','choices':[{'message':{'content':'','reasoning':'thought'}}],'usage':{'prompt_tokens':100,'completion_tokens':10,'cost':0.001}}
  with patch('telegram_autopilot.v2.provider_api._request_json',return_value=(200,{},response)) as req:
   with self.assertRaises(ProviderAPIError) as cm:openai_compatible_chat('openrouter',model='mock',api_key='fake',prompt='x',max_output_tokens=220,timeout_seconds=5,single_request=True)
   self.assertEqual(cm.exception.reported_usage,('mock',100,10,110,0.001));self.assertTrue(req.call_args.kwargs['single_request'])
 def test_gateway_reader_fallback(self):
  # actual gateway run, mocked transport, no DB or network/credentials.
  store=Mock();g=AIGateway(store);cfg=NS(ai_mode='openrouter',openrouter_models=[])
  slots=[ag.legacy_ai.Slot(i,'openrouter',m,m) for i,m in [(20,'mistralai/mistral-nemo'),(21,'cohere/command-r7b-12-2024')]]
  e=ProviderAPIError('Provider returned reasoning but no final content',kind='bad_response');e.reported_usage=('mistralai/mistral-nemo',100,10,110,0.001)
  g._runtime_slots=Mock(return_value=[]);g._openrouter_task_slots=Mock(return_value=slots);g._configured=Mock(return_value=True);g._provider_blocked=Mock(return_value=False);g._model_blocked=Mock(return_value=False);g._openrouter_budget_status=Mock(return_value=(True,''));g._mark_model_failure=Mock(return_value=(ProviderState.UNKNOWN,'task'));g._mark_success=Mock();g._refresh_provider_summary=Mock(return_value=NS(state=ProviderState.HEALTHY));g._call_slot=Mock(side_effect=[e,('{"ok":true}','cohere/command-r7b-12-2024','cohere/command-r7b-12-2024',110,20,130)]);g._consume_last_actual_cost=Mock(return_value=0.002)
  from telegram_autopilot.v2.openrouter_catalog import OpenRouterModel
  prices=[OpenRouterModel(m,m,0.0000001,0.0000002,32000,2,False) for m in ['mistralai/mistral-nemo','cohere/command-r7b-12-2024']]
  with patch.object(ag,'load_secrets',return_value=cfg),patch.object(ag,'model_catalog',return_value=prices):
   result=g.run('Test',validator=lambda raw:json.loads(raw),max_output_tokens=260,purpose='reader_gate')
  self.assertEqual(result.model,'cohere/command-r7b-12-2024');self.assertEqual(g._call_slot.call_count,2);self.assertEqual(store.record_ai_usage.call_count,2);self.assertEqual(g._openrouter_task_slots.call_args.kwargs['purpose'],'reader_gate');self.assertTrue(g._call_slot.call_args.kwargs['single_request']);self.assertEqual(support_slots(slots,'reader_gate',lambda x:x,'test',260),[])
if __name__=='__main__':unittest.main()
