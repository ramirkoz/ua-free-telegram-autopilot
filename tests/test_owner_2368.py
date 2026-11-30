import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.editorial_owner_2368 import source_reason,copy_issues,selector_guidance,copy_guidance
from telegram_autopilot.v2.numeric_schedule_2313 import schedule_row_issues_2368, exact_schedule_tail_2368,format_exact_schedule_2368
from telegram_autopilot.v2.editorial import EditorialEngine,hard_editorial_reject
from telegram_autopilot.v2.creative_reader_2358 import creative_portfolio_reason
from telegram_autopilot.v2.editorial_hard_floor import dispatch_sentence_reason_2367
from telegram_autopilot.v2.dedupe_eligible_winner_2353 import eligible_event_anchor_2353
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
posts=json.loads((Path(__file__).parent/'fixtures/owner_2368_public_post_controls.json').read_text(encoding='utf-8'))
postmap={p['primary_message_id']:p for p in posts}
def row(p):return {'title':p['title'],'raw_text':p['title']+'\n'+p['final_text']}
class Test(unittest.TestCase):
 def test_live_controls(self):
  rejected={'2243','5826','5827','5828','5829','5830','5835','5836','5842'}
  for id,p in postmap.items():
   with self.subTest(id=id):
    self.assertEqual(bool(source_reason(C[p['channel_id']],row(p))),id in rejected)
 def test_public_select_and_hard_guard(self):
  # Source rejects cannot call the gateway or need operator policy markers.
  for id in ['2243','5826','5827','5828','5829','5830','5835','5836']:
   p=postmap[id];c=C[p['channel_id']];r=row(p)
   with self.subTest(id=id):
    self.assertEqual(EditorialEngine.select(None,c,r).decision,Decision.REJECT)
    self.assertEqual(hard_editorial_reject(c,r),source_reason(c,r))
 def test_dedupe_eligibility(self):
  p=postmap['5829'];r=row(p)|{'stage':'EXTRACTED','decision':'PENDING'}
  self.assertFalse(eligible_event_anchor_2353(C[3],r,r))
  self.assertTrue(eligible_event_anchor_2353(C[3],r,r|{'stage':'PUBLISHED','decision':'PUBLISH'}))
 def test_product(self):
  r={'title':'Official Images of Nike Flea 1 Barley Sneakers','raw_text':'Colorway: Barley. SKU: IU5238-700. Price: $180 USD. Release Date: December 2026. The oversized quilted upper resembles a sleeping bag.'}
  self.assertEqual(creative_portfolio_reason(r),'')
  self.assertFalse(source_reason(C[2],r))
  self.assertFalse(copy_issues(C[2],r,'Вартість — $180.'))
  self.assertFalse(copy_issues(C[2],r,'Вартість — 180 доларів США.'))
  self.assertTrue(copy_issues(C[2],r,'Нова модель із цікавим дизайном.'))
  self.assertFalse(copy_issues(C[1],r,'Нова модель.'))
  self.assertFalse(copy_issues(C[2],r|{'raw_text':'Price: $180. Other model: $200.'},'Нова модель.'))
  self.assertIn('ціна',selector_guidance(C[2]).casefold())
  self.assertIn('ціну',copy_guidance(C[2]).casefold())
 def test_regions(self):
  for text in ['Відбій повітряної тривоги!','Повітряна тривога!','Чути вибухи у місті.','Затор на греблі ДніпроГЕС.','Підсумки дня: головні новини Запоріжжя.']:
   with self.subTest(text=text): self.assertTrue(source_reason(C[3],{'title':text,'raw_text':text}))
  for text in ['У місті через ремонт до 16:00 змінено рух трамваїв.','Затвердили програму підтримки ветеранів.','За підсумками атаки пошкоджено п’ять будинків.','Офіційний звіт про наслідки обстрілів за добу.','Фото: відкрили нове укриття.']:
   with self.subTest(text=text): self.assertFalse(source_reason(C[3],{'title':text,'raw_text':text}))
 def test_schedule(self):
  source='Графік відключень електроенергії на 27 листопада:\n1.1: 06:00–10:00, 15:00–19:00\n1.2: 10:00–14:00'
  out=format_exact_schedule_2368(source); self.assertTrue(out);self.assertTrue(exact_schedule_tail_2368(source,out)); self.assertFalse(schedule_row_issues_2368(source,out));self.assertFalse(dispatch_sentence_reason_2367({'raw_text':source},out,regional=True))
  self.assertTrue(schedule_row_issues_2368(source,'1.1: 10:00–14:00'));self.assertFalse(exact_schedule_tail_2368(source,'1.1: 10:00–14:00'))
  self.assertFalse(format_exact_schedule_2368(source.replace('27 листопада','сьогодні')))
  self.assertFalse(format_exact_schedule_2368(source+'\n1.1: 17:00–19:00'))
 def test_science(self):
  r={'title':'When Decoupling Capacitors Go Wrong','raw_text':'Voltage regulator on a breadboard.'};self.assertTrue(source_reason(C[1],r));self.assertFalse(source_reason(C[2],r));self.assertFalse(source_reason(C[1],{'title':'Researchers develop new capacitor technology','raw_text':'New material for smaller capacitors.'}))
if __name__=='__main__':unittest.main(verbosity=2)
