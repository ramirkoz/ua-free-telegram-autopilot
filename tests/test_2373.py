import unittest,json,sqlite3,tempfile,io,random
from datetime import datetime,timezone,timedelta
from pathlib import Path
from sqlite_fixture_2374 import connect as fixture_connect
from types import SimpleNamespace as NS
from PIL import Image
from telegram_autopilot.v2.regional_incident_2373 import cumulative,same_group,facts
from telegram_autopilot.v2.source_gap_2373 import issue,clean_tail,missing_local_context
from telegram_autopilot.v2.residual_2373 import expired_outage_schedule,incompatible_unit_issue
from telegram_autopilot.v2.event_memory import find_published_event
from telegram_autopilot.v2.regional_photo_2373 import remember,remove_repeated
from telegram_autopilot.v2.editorial import EditorialEngine
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
FIX=json.loads((Path(__file__).parent/'fixtures/live_2372_source_controls.json').read_text(encoding="utf-8"))
def row(i): return dict(FIX[str(i)])
ORDER=[119054,119072,119084,119083,119101,119124,119151,119150]
class Tests(unittest.TestCase):
 def test_actual_morning_sequence(self):
  prior=[]
  expected=['','','','UPDATE','DUPLICATE','UPDATE','UPDATE','DUPLICATE']
  for i,want in zip(ORDER,expected):
   with self.subTest(i=i): self.assertEqual(cumulative(row(i),prior)[0],want)
   prior.append(row(i))
 def test_distinct_and_material_updates(self):
  a=row(119150);prior=[row(i) for i in ORDER[:-1]]
  self.assertNotEqual(cumulative(dict(a,raw_text=a['raw_text'].replace('до 10','до 11')),prior)[0],'DUPLICATE')
  self.assertFalse(same_group(dict(a,raw_text='Новий удар по Запоріжжю. 10 поранених.'),row(119083)))
  self.assertNotEqual(cumulative(row(119072),[row(119054)])[0],'DUPLICATE')
  self.assertNotEqual(cumulative(dict(a,source_published_at='2026-12-01T07:00:00+02:00'),prior)[0],'DUPLICATE')
  self.assertNotEqual(cumulative(dict(a,raw_text=a['raw_text']+' Госпіталізовано трьох людей.'),prior)[0],'DUPLICATE')
 def test_no_unpublished_claims_count_as_delivered(self):
  old=row(119124);old['final_text']='У Запоріжжі постраждали шестеро людей.'
  self.assertNotEqual(cumulative(row(119150),[old,row(119054),row(119072)])[0],'DUPLICATE')
 def test_source_gap_controls(self):
  self.assertTrue(issue(row(119010)['final_text']))
  self.assertTrue(issue(row(118705)['final_text']))
  self.assertTrue(missing_local_context(row(118705)))
  self.assertFalse(issue('Поліція розслідує подію. Причини ще не встановлено.'))
  self.assertFalse(issue('Дослідження показує зв’язок, але не доводить причинності.'))
  self.assertFalse(missing_local_context(dict(row(118705),raw_text='У Запоріжжі хтось порізав один зі стендів пам’яті захисникам.')))
  self.assertTrue(retry_instruction_2370(ValueError('SOURCE_GAP_2373')))
 def test_source_gap_writer_floor(self):
  text=row(119010)['final_text']
  self.assertFalse(issue(clean_tail(text,1)))
  self.assertEqual(clean_tail(text,len(text)),text)
  self.assertEqual(clean_tail('Підтверджено факт. У повідомленні не вказано 5 подробиць.',1),'Підтверджено факт. У повідомленні не вказано 5 подробиць.')
 def test_actual_source_gate(self):
  c=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING,policy=ChannelPolicy(channel_id=3))
  self.assertEqual(EditorialEngine.select(None,c,row(118705)).decision,Decision.REJECT)
 def test_expiring_schedule(self):
  a=row(118946)
  self.assertTrue(expired_outage_schedule(a,datetime.fromisoformat('2026-11-29T23:25:00+02:00')))
  self.assertFalse(expired_outage_schedule(a,datetime.fromisoformat('2026-11-29T22:52:00+02:00')))
  self.assertFalse(expired_outage_schedule(dict(a,raw_text='Оновлено графіки на завтра.'),datetime.fromisoformat('2026-11-29T23:25:00+02:00')))
 def test_unit_conflict(self):
  self.assertTrue(incompatible_unit_issue(row(118715)['final_text']))
  self.assertFalse(incompatible_unit_issue('Маса вантажу 1200 g — приблизно 2,5 фунта.'))
  self.assertFalse(incompatible_unit_issue('Птахи витримують значні прискорення.'))
 def test_committed_memory_and_photo_ledger(self):
  with tempfile.TemporaryDirectory() as td:
   path=Path(td)/'data.db'
   def connect():
    con=fixture_connect(path);con.row_factory=sqlite3.Row;return con
   store=NS(connect=connect)
   with connect() as c:
    c.executescript("""create table articles(id integer primary key,channel_id integer,title text,raw_text text,source_published_at text,published_at text,stage text,event_key text,final_text text);
      create table publication_delivery_journal(article_id integer,channel_id integer,state text);
      create table delivery_receipt_archive(article_id integer,channel_id integer,state text);""")
    for i in ORDER[:-1]:
     a=row(i);a['published_at']=datetime.now(timezone.utc).isoformat()
     c.execute('insert into articles values(?,?,?,?,?,?,?,?,?)',tuple(a[k] for k in ('id','channel_id','title','raw_text','source_published_at','published_at','stage','event_key','final_text')))
     c.execute("insert into publication_delivery_journal values(?,3,'COMMITTED')",(i,))
   self.assertEqual(find_published_event(store,row(119150)).relation,'DUPLICATE')
   with connect() as c: c.execute("update publication_delivery_journal set state='UNKNOWN' where article_id=119124")
   self.assertNotEqual(find_published_event(store,row(119150)).relation,'DUPLICATE')
   random.seed(73)
   image=Image.new('RGB',(160,160))
   image.putdata([(random.randrange(256),random.randrange(256),random.randrange(256)) for _ in range(160*160)])
   b=io.BytesIO();image.save(b,format='PNG')
   item=NS(kind='image',data=b.getvalue())
   # Same real incident, confirmed photo. Different incident and video never filtered.
   remember(store,row(119083),[item])
   kept,removed=remove_repeated(store,row(119150),[item,NS(kind='video',data=b'video')])
   self.assertEqual(removed,1);self.assertEqual(len(kept),1)
   self.assertEqual(remove_repeated(store,dict(row(119150),source_published_at='2026-12-01T07:00:00+02:00'),[item])[1],0)
   with connect() as c: c.execute("update publication_delivery_journal set state='UNKNOWN' where article_id=119083")
   self.assertEqual(remove_repeated(store,row(119150),[item])[1],0)
