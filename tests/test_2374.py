import io,json,sqlite3,tempfile,unittest
from datetime import datetime,timezone
from pathlib import Path
from sqlite_fixture_2374 import connect as fixture_connect
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image,ImageDraw
from telegram_autopilot.v2.editorial_hard_floor import source_aerial_reason,settled_official_summary,fabricated_event_reason
from telegram_autopilot.v2.editorial import EditorialEngine,EditorialOutcome
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.regional_daily_event_231 import regional_daily_facts,regional_daily_relation
from telegram_autopilot.v2.regional_photo_2373 import remember,remove_repeated,_daily_group
from telegram_autopilot.v2.publisher import Publisher,_video_expected
from telegram_autopilot.v2.media_pipeline import MediaBundle,MediaItem
FIX=json.loads((Path(__file__).parent/'fixtures/live_2373_source_controls.json').read_text(encoding="utf-8"))
def row(i):return dict(FIX[str(i)])
class Tests2374(unittest.TestCase):
 def test_actual_false_rejection(self):
  a=row(119467)
  self.assertTrue(settled_official_summary(a));self.assertEqual(source_aerial_reason(a),'')
  self.assertEqual(fabricated_event_reason(a,'Генштаб повідомив про відбиті атаки за минулу добу.'),'')
  self.assertTrue(source_aerial_reason(dict(a,raw_text=a['raw_text']+' Зараз БпЛА летить курсом на місто.')))
 def test_unsettled_source_blocked_before_paid_ai(self):
  c=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING,policy=ChannelPolicy(channel_id=3))
  a=dict(row(119467),title='Поточне повідомлення',raw_text='БпЛА летить у напрямку міста.')
  self.assertEqual(EditorialEngine.select(None,c,a).reason,'MONITORING_UNSETTLED_AERIAL_SOURCE')
  self.assertEqual(EditorialEngine.write(None,c,a,EditorialOutcome(Decision.PUBLISH)).decision,Decision.REJECT)
 def test_existing_owner_positives_unaffected(self):
  for i in (119376,119403,119456):
   a=row(i);self.assertFalse(source_aerial_reason(a));self.assertFalse(_video_expected(a))
 def test_actual_daily_update_group(self):
  a,b=row(119147),row(119427)
  self.assertEqual((regional_daily_facts(a)['strikes'],regional_daily_facts(b)['strikes']),(605,605))
  self.assertEqual((regional_daily_facts(a)['injured'],regional_daily_facts(b)['injured']),(20,21))
  self.assertTrue(_daily_group(a,b));self.assertNotEqual(regional_daily_relation(b,a),'DUPLICATE')
  self.assertFalse(_daily_group(a,dict(b,raw_text=b['raw_text'].replace('29 листопада','28 листопада'))))
 def test_daily_photo_ledger(self):
  a,b=row(119147),row(119427)
  with tempfile.TemporaryDirectory() as td:
   def connect():
    con=fixture_connect(Path(td)/'db');con.row_factory=sqlite3.Row;return con
   store=NS(connect=connect)
   with connect() as c:
    c.executescript('create table articles(id integer primary key,channel_id integer,title text,raw_text text,source_published_at text,published_at text,stage text,event_key text,final_text text);create table publication_delivery_journal(article_id integer,channel_id integer,state text);create table delivery_receipt_archive(article_id integer,channel_id integer,state text);')
    c.execute('insert into articles values(?,?,?,?,?,?,?,?,?)',tuple(a[k] for k in ('id','channel_id','title','raw_text','source_published_at','published_at','stage','event_key','final_text')))
    c.execute("insert into publication_delivery_journal values(?,3,'COMMITTED')",(a['id'],))
   im=Image.new('RGB',(200,180),'white');d=ImageDraw.Draw(im);d.rectangle((20,30,90,155),fill='blue');d.ellipse((95,5,180,90),fill='red')
   def photo(img,fmt):
    buf=io.BytesIO();img.save(buf,format=fmt);return NS(kind='image',data=buf.getvalue())
   original=photo(im,'PNG');resized=photo(im.resize((400,360)),'JPEG');distinct=photo(Image.new('RGB',(200,180),'green'),'PNG');video=NS(kind='video',data=b'video')
   remember(store,a,[original]);kept,n=remove_repeated(store,b,[original,resized,distinct,video]);self.assertEqual(n,2);self.assertEqual(kept,[distinct,video])
   with connect() as c:c.execute("update publication_delivery_journal set state='UNKNOWN'")
   self.assertEqual(remove_repeated(store,b,[original])[1],0)
 def test_video_false_alarm_and_positive(self):
  self.assertFalse(_video_expected(row(119432)))
  self.assertTrue(_video_expected(dict(row(119432),title='New trailer released',raw_text='',final_text='')))
  self.assertTrue(_video_expected(dict(row(119432),title='New release',raw_text='Watch the video below',final_text='')))
  self.assertTrue(_video_expected(dict(row(119432),article_layout_json=json.dumps({'video_links':['https://www.youtube.com/watch?v=abcdefghijk']}))))
 def test_video_recovery_identity_and_original_media(self):
  a=dict(row(119432),title='New trailer released',raw_text='Watch the trailer below',final_text='Трейлер.')
  c=NS(mode=ChannelMode.EDITORIAL)
  img=MediaItem('image','https://example.com/hero.jpg');bundle=MediaBundle((img,),source_kind='web')
  link='https://www.youtube.com/watch?v=abcdefghijk';recovered=MediaBundle((img,),source_kind='web',video_link=link,video_links=(link,),provenance=(('image',img.url,'ARTICLE_DOM'),('video',link,'ARTICLE_PLAYER')))
  good=NS(title=a['title'],article_layout_json=json.dumps({'article_identity':{'status':'MATCH'}}),media_urls=[])
  with patch('telegram_autopilot.collector.hydrate_article_page',return_value=good) as fetch,patch('telegram_autopilot.v2.publisher.build_publication_media_bundle',return_value=recovered):
   out=Publisher(None)._recover_expected_video_2374(c,a,a['source_url'],bundle,set());self.assertEqual(out.items,bundle.items);self.assertEqual(out.video_link,link);fetch.assert_called_once()
   good.article_layout_json=json.dumps({'article_identity':{'status':'MISMATCH'}})
   self.assertIs(Publisher(None)._recover_expected_video_2374(c,a,a['source_url'],bundle,set()),bundle)
  with patch('telegram_autopilot.collector.hydrate_article_page') as fetch:
   self.assertIs(Publisher(None)._recover_expected_video_2374(c,row(119432),a['source_url'],bundle,set()),bundle);fetch.assert_not_called()
if __name__=='__main__':unittest.main()
