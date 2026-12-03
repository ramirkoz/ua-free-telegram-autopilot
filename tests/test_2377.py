"""2.3.77 source and delivery regressions; fixture is read-only audit evidence."""
import json
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch
import pytest
from telegram_autopilot.v2.editorial_integrity_2377 import source_reason as gate, copy_issues, duplicate_reason, find_committed_duplicate, transport_incomplete
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.editorial import EditorialEngine, EditorialOutcome, hard_editorial_reject
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, ChannelPolicy, Decision
from telegram_autopilot.v2.regional_integrity_2376 import transport_target
from telegram_autopilot.v2.linked_teaser_hydration_253 import hydrate_linked_teaser
from telegram_autopilot.models import CollectedArticle
F=json.loads((Path(__file__).parent/'fixtures/live_2376_editorial_controls.json').read_text(encoding='utf-8'))
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
@pytest.mark.parametrize('n,reason',[
 ('6275','MONITORING_INDEPENDENT_INCIDENTS_2377'),('6306','MONITORING_TARIFF_TEASER_2377'),('6399','MONITORING_POLL_WITHOUT_RESULT_2377'),('6477','MONITORING_VAGUE_LOCATION_2377'),('6301','MONITORING_PROTOCOL_NO_RESULT_2377'),('6484','MONITORING_PROTOCOL_NO_RESULT_2377'),('1571','CREATIVE_MULTI_PRODUCT_CATALOG_2377'),('1599','CREATIVE_ARCHIVAL_UNBUILT_CONCEPT_2377'),('1573','CREATIVE_ARCHIVAL_PRIZE_RECAP_2377'),('2354','EDITORIAL_RSS_TEASER_2377')])
def test_actual_source_gates(n,reason):
 a=F[n]; c=C[a['channel_id']]
 assert source_reason(c,a)==reason
 assert EditorialEngine.select(None,c,a).reason==reason
 assert EditorialEngine.write(None,c,a,EditorialOutcome(Decision.PUBLISH)).reason==reason
 assert hard_editorial_reject(c,a)==reason
@pytest.mark.parametrize('n',['6353','6390','6412','6365','6384','6464'])
def test_actual_positive_controls(n):
 a=F[n];assert not gate('regional',a)
 assert not copy_issues('regional',a,a['final_text'])

def test_transport_actual_link_or_fail_closed():
 a=F['6476']; url=transport_target(a);assert url.startswith('https://www.inform.zp.ua/');assert gate('regional',a)=='MONITORING_TRANSPORT_INCOMPLETE_2377'
 item=CollectedArticle('informzp1/90663',a['title'],'https://t.me/informzp1/90663',a['raw_text'],a['source_published_at'],['image:https://example.org/image.jpg'])
 page='Автобус № 17 їде через вул. Шкільну. Тролейбус № 3 не курсуватиме. Автобус № 18 курсуватиме за скороченим маршрутом до зупинки Центральна. Додаткову інформацію надає транспортне підприємство міста.'
 with patch('telegram_autopilot.v2.linked_teaser_hydration_253.extract_article_content',return_value=Mock(title='Рух транспорту в Запоріжжі 3 грудня',text=page)):
  _,result=hydrate_linked_teaser(item,regional_transport=True,fetcher=lambda *a,**k:Mock(status=200,final_url=url,body=b'<html/>'))
 assert result=='hydrated';assert not gate('regional',item);assert item.external_id=='informzp1/90663' and item.media_urls==['image:https://example.org/image.jpg']
 assert copy_issues('regional',item,a['final_text'])
 assert not transport_incomplete('Тролейбус № 3 не курсуватиме. Маршрут змінено.')

def test_copy_incomplete_and_short_allowed():
 a=F['1602'];assert copy_issues('creative',a,a['final_text'])
 assert not copy_issues('creative',a,'Отвори відводять тепле повітря з лабораторії.')
 assert gate('regional',{'raw_text':'Ворог ударив по будинку.'})=='MONITORING_UNLOCATED_INCIDENT_2377'
 assert not gate('regional',{'raw_text':'У Запоріжжі удар пошкодив житловий будинок.'})
 assert not gate('regional',{'raw_text':'У громаді відкрили амбулаторію.'})
 assert not gate('regional',{'raw_text':'Мер взяв участь у форумі. Підписали угоду про створення центру.'})
 assert not gate('creative',{'raw_text':'The concept was presented in 2014 and never built. A new prototype was unveiled today.','source_published_at':'2026-12-03T09:00:00+02:00'})

@pytest.mark.parametrize('new,old',[('6354','6320'),('6361','6283'),('6479','6386')])
def test_actual_repeated_event(new,old):
 a,b=F[new],F[old];assert duplicate_reason(a,b).startswith('2377')
 assert not duplicate_reason(a,dict(b,stage='READY'))
 assert not duplicate_reason(a,dict(b,final_text=''))

def test_new_material_facts_preserved():
 assert not duplicate_reason(dict(F['6479'],raw_text=F['6479']['raw_text']+' Суд виніс вирок.'),F['6386'])
 assert not duplicate_reason(dict(F['6354'],raw_text=F['6354']['raw_text']+' Інша кав’ярня презентувала новий дизайн.'),F['6320'])
 assert not duplicate_reason(dict(F['6361'],source_published_at='2026-12-04T23:00:00+02:00'),F['6283'])

def test_dated_report_and_city_summary_synthetic():
 def row(raw,stamp='2026-12-03T07:00:00+02:00',**kw):
  return dict(channel_id=3,stage='PUBLISHED',decision='PUBLISH',raw_text=raw,final_text=raw,source_published_at=stamp,**kw)
 a=row('За добу в Запорізькій області зафіксовано 123 ударів по 21 населеному пункту.')
 # Use plural count grammar accepted by source parser.
 a=row('За добу в Запорізькій області зафіксовано 123 удари по 21 населених пунктах.')
 b=row('Впродовж 2 грудня зафіксовано 123 удари по 21 населених пунктах Запорізької області.')
 assert duplicate_reason(b,a)
 assert not duplicate_reason(dict(b,raw_text=b['raw_text'].replace('123','124')),a)
 assert not duplicate_reason(dict(b,raw_text=b['raw_text']+' Евакуювали мешканців.'),a)
 assert not duplicate_reason(dict(b,source_published_at='2026-12-04T07:00:00+02:00',raw_text=b['raw_text'].replace('2 грудня','3 грудня')),a)
 a=row('Кількість загиблих у Запоріжжі зросла до двох. Ще троє людей постраждали.')
 b=row('2 загиблих в Запоріжжі. Ще 3 людей постраждали, — ОВА.',stamp='2026-12-03T07:10:00+02:00')
 assert duplicate_reason(b,a)
 assert not duplicate_reason(dict(b,raw_text=b['raw_text'].replace('2 загиблих','4 загиблих')),a)
 assert not duplicate_reason(dict(b,raw_text=b['raw_text']+' Новий удар.'),a)

def test_committed_query_no_mutation():
 a=dict(F['6354'],id=2);prior=dict(F['6320'],id=1)
 store=MagicMock();con=store.connect.return_value.__enter__.return_value
 con.execute.return_value.fetchall.return_value=[prior]
 assert find_committed_duplicate(store,a)[0]==1
 query=con.execute.call_args.args[0];assert 'COMMITTED' in query and 'delivery_receipt_archive' in query and query.lstrip().startswith('SELECT')
 con.execute.return_value.fetchall.return_value=[]
 assert find_committed_duplicate(store,a) is None
