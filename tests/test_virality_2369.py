import json, unittest, tempfile, sqlite3, contextlib
from pathlib import Path
from sqlite_fixture_2374 import connect as fixture_connect
from types import SimpleNamespace as NS
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, ChannelPolicy, Decision
from telegram_autopilot.v2.virality_2369 import applies, guidance, validate_hook
from telegram_autopilot.v2.editorial_owner_2368 import source_reason, copy_issues
from telegram_autopilot.v2.editorial import EditorialEngine
from telegram_autopilot.v2.reader_gate_2359 import review
from telegram_autopilot.v2.ai_cost_2360 import review_key
from telegram_autopilot.v2.runtime_contracts import _install_ai_efficiency_contract
from telegram_autopilot.v2.support_routes_2364 import reserve_support
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
class Gateway:
 def __init__(self,data): self.data=data;self.calls=[]
 def run(self,prompt,**kw):
  self.calls.append((prompt,kw));raw=json.dumps(self.data,ensure_ascii=False);kw['validator'](raw);return NS(text=raw,provider='openrouter',model='mock')
def story(title,body):return {'id':123,'title':title,'raw_text':body,'source_url':'https://example.org/story','canonical_source_url':'https://example.org/story'}
class Tests(unittest.TestCase):
 def test_actual_controls(self):
  path=Path(__file__).parent/'fixtures/live_2368.json'
  for x in json.loads(path.read_text(encoding="utf-8")):
   with self.subTest(post=x['primary_message_id']):
    r=story(x['title'],x['title']+'\n'+x['final_text']);code=source_reason(C[x['channel_id']],r)
    self.assertEqual(bool(code),x['primary_message_id'] in {'2247','2250','1492','5861','5853','5854'})
 def test_scope(self):
  self.assertTrue(applies(C[1]));self.assertTrue(applies(C[2]));self.assertFalse(applies(C[3]));self.assertEqual(guidance(C[3]),'')
 def test_wire(self):
  good={'decision':'publish','retellable':True,'broad':True,'hook_type':'research','angle':'A specific surprising finding about how people remember events.'}
  self.assertEqual(validate_hook(good),good)
  for x in [good|{'retellable':False},good|{'hook_type':'other'},good|{'angle':'цікава новина'},good|{'retellable':'true'}]:
   with self.assertRaises(ValueError): validate_hook(x)
 def test_actual_selector_with_runtime_wrapper(self):
  _install_ai_efficiency_contract()
  for cid,hook,title in [(1,'research','Study finds surprising memory pattern'),(2,'human_story','An unexpected real-life encounter'),(2,'design','A triangle tells time')]:
   r=story(title,'People remembered an unfamiliar pattern after a brief experiment. A documented result gave participants an unexpected insight.')
   data={'decision':'publish','retellable':True,'broad':True,'hook_type':hook,'angle':'Учасники запам’ятали незнайомий візерунок після короткого експерименту.','reason':'Підтверджений неочікуваний результат.','source_quote':'People remembered an unfamiliar pattern after a brief experiment.'}
   e=EditorialEngine.__new__(EditorialEngine);e.gateway=Gateway(data);e.store=None;e.learning=NS(topic_assessment=lambda *args:NS(hard_suppress=False,fit_adjustment=0),topic_memory_block=lambda *args:'')
   out=e._select_editorial(C[cid],r);self.assertEqual(out.decision,Decision.PUBLISH);self.assertIn('VIRALITY_2369_PASS',out.reason);self.assertEqual(len(e.gateway.calls),1);self.assertIn(guidance(C[cid]),e.gateway.calls[0][0]);self.assertNotIn('ГОЛОВНИЙ КРИТЕРІЙ 2.3.70',e.gateway.calls[0][0]);self.assertNotIn('Не вимагай вірусності',e.gateway.calls[0][0]);self.assertLess(len(e.gateway.calls[0][0].encode()),32000)
   e.gateway=Gateway(data|{'broad':False});self.assertEqual(e._select_editorial(C[cid],r).decision,Decision.REJECT);self.assertEqual(len(e.gateway.calls),1)
   e.gateway=Gateway(data|{'source_quote':'Made up quote not actually in the source.'})
   with self.assertRaises(ValueError):e._select_editorial(C[cid],r)
   e.gateway=Gateway({'decision':'reject','reason':'Немає факту, який хочеться переказати.','angle':'','source_quote':'','retellable':False,'hook_type':''});self.assertEqual(e._select_editorial(C[cid],r).decision,Decision.REJECT);self.assertEqual(len(e.gateway.calls),1)
 def test_reader(self):
  r=story('Interesting research','A new research result.'); verdict={k:True for k in ['clear','coherent','natural_ukrainian','complete','grounded','interesting','lead','concise']};verdict['reason']='Підтверджено.'
  for cid in [1,2]:
   g=Gateway(verdict|{'interesting':False,'reason':'NO_STORY: лише дрібна функція.'});issues,reason=review(g,C[cid],r,'Текст.');self.assertIn('interesting',issues);self.assertIn('Тему вже відібрано',g.calls[0][0]);self.assertTrue(g.calls[0][1]['json_mode']);self.assertEqual(g.calls[0][1]['max_output_tokens'],1024);self.assertTrue(reason.startswith('NO_STORY:'))
   with self.assertRaises(ValueError):review(Gateway({k:v for k,v in verdict.items() if k!='interesting'}),C[cid],r,'Текст.')
  self.assertEqual(review(Gateway(verdict|{'interesting':False}),C[3],r,'Текст.')[0],())
  self.assertNotEqual(review_key(C[1],r,'Text'),review_key(C[1],r,'Other'))
 def test_prices(self):
  r=story('Unusual sneaker design','Price: $180. A distinctive oversized form.');self.assertFalse(copy_issues(C[2],r,'Ціна $180.'));self.assertTrue(copy_issues(C[2],r,'Ціна не вказана.'))
 def test_quota(self):
  with tempfile.TemporaryDirectory() as tmp:
   db=str(Path(tmp)/'test.db');store=NS(connect=lambda:fixture_connect(db))
   self.assertTrue(reserve_support(store,'groq','test',now=100000));self.assertFalse(reserve_support(store,'groq','test',now=100001));self.assertTrue(reserve_support(store,'groq','test',now=100061))
if __name__=='__main__':unittest.main(verbosity=2)
