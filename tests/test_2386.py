import json
from pathlib import Path
from dataclasses import replace
from telegram_autopilot.models import CollectedArticle
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy
from telegram_autopilot.v2.editorial_integrity_2386 import community_location_issue, school_batch, incompatible_aggregate, copy_issues
from telegram_autopilot.v2.editorial_integrity_2382 import exact_table,table_contract,schedule_issue
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.regional_integrity_2376 import fragment_meta,recover_component
from telegram_autopilot.v2.source_fact_integrity import non_overridable_quality_issues
from telegram_autopilot.v2.editorial import prepublish_quality_issues
R={a['id']:a for a in json.loads((Path(__file__).parent/'fixtures/live_2386.json').read_text(encoding="utf-8"))}
C=ChannelConfig(3,'ГРОМАДИ','@test',mode=ChannelMode.MONITORING,policy=ChannelPolicy(channel_id=3,monitoring_source_policy='connected_original'))
S=ChannelConfig(1,'CTRL+UA','@test')
def items():
 return [CollectedArticle(a['external_id'],a['title'],a['source_url'],a['raw_text'],a['source_published_at'],['https://example.org/'+str(i)+'.jpg']) for i in (128649,128650,128651,128654) for a in [R[i]]]
def batch(xs,known=lambda a:False,name='Комиш-Зорянська громада'):
 return school_batch(xs,source_name=name,eligible=lambda a:not source_reason(C,a),known=known)
def test_actual_geo():
 a=R[128526]; assert community_location_issue(a,a['draft_text']); assert not community_location_issue(a,a['draft_text'].replace('У Дніпрорудному','У Дніпрорудненській громаді')); assert not community_location_issue(dict(a,raw_text='У Дніпрорудному видають допомогу. '+a['raw_text']),a['draft_text']); assert any('COMMUNITY_NOT_CITY' in x for x in non_overridable_quality_issues(C,a,a['draft_text']))
def test_school_group():
 xs=items();out=batch(xs);assert len(out)==4; assert len([a for a in out if fragment_meta(a).get('role')=='anchor'])==1;anchor=out[0];meta=fragment_meta(anchor);assert len(meta['records'])==4;assert anchor.media_urls==xs[0].media_urls;assert all(a.raw_text in anchor.raw_text for a in xs);assert not source_reason(C,anchor);assert all(source_reason(C,x)=='MONITORING_FRAGMENT_CONSUMED_2376' for x in out[1:]);assert fragment_meta(recover_component(xs[3],lambda ids:[anchor])).get('role')=='component';assert any('DATE_MISSING' in x for x in copy_issues('regional',anchor,'1 грудня провели урок про СНІД.'));assert not copy_issues('regional',anchor,'1 грудня говорили про СНІД. 2 грудня — про торгівлю людьми. 3 грудня — про безбар’єрність. 4 грудня — про День Збройних Сил.')
def test_school_scope():
 xs=items();assert batch(xs,name='Інші новини')==xs;assert batch(xs,known=lambda a:True)==xs;assert batch([xs[0],replace(xs[1],published_at='2026-12-07T16:10:11+02:00')])==[xs[0],replace(xs[1],published_at='2026-12-07T16:10:11+02:00')]
def test_actual_schedule():
 a=R[129510];day,rows=table_contract(a);t=exact_table(a);assert day=='8 грудня' and len(rows)==12 and '1.1: 00:00 – 02:30' in t;assert schedule_issue(a,a['draft_text']);assert not schedule_issue(a,t);assert "MONITORING_OPERATIONAL_UTILITY_244" in prepublish_quality_issues(C,a,t);assert not non_overridable_quality_issues(C,a,t);assert not exact_table(dict(a,raw_text=a['raw_text'].replace('6.2:','6.1:')))
def test_actual_cards():
 a=R[129809];assert source_reason(S,a)=='EDITORIAL_HEADLINE_ONLY_PAGE_CARDS_2386';assert any('HEADLINE_ONLY_PAGE_CARDS' in x for x in non_overridable_quality_issues(S,a,a['draft_text']));assert not source_reason(S,dict(a,raw_text='NASA’s Roman Space Telescope released its first images. The Roman Space Telescope captured a wide field of stars and galaxies in a new scientific observation.'))
def test_actual_bridge():
 assert source_reason(C,R[129147])=='MONITORING_UNRESOLVED_BRIDGE_FRAGMENT_2386';assert source_reason(C,dict(R[129147],raw_text='У районі Канівського та Розумівки відкрито рух мостом після ремонту.',title='Відкрито рух мостом'))=='MONITORING_OPERATIONAL_TRAFFIC_244';assert not source_reason(C,dict(R[129147],raw_text='У районі Канівського та Розумівки завершили капітальний ремонт мосту. Міст відремонтували після пошкодження.',title='Завершено капітальний ремонт мосту'))
def test_actual_aggregate():
 a=R[129739];assert incompatible_aggregate(a['raw_text']);assert copy_issues('regional',a,a['draft_text']);assert not incompatible_aggregate(a['raw_text'].replace('41 авіаудар','31 авіаудар'));assert not copy_issues('regional',a,'Унаслідок ударів по Запоріжжю та Запорізькому району загинула одна людина, семеро поранені.')
