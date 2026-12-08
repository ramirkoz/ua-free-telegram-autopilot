import json
from pathlib import Path
from datetime import datetime, timedelta
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,Decision
from telegram_autopilot.v2.editorial_owner_2368 import source_reason,copy_issues
from telegram_autopilot.v2.editorial_integrity_2384 import same_aggregate,aggregate_signature,creative_reason
from telegram_autopilot.v2.editorial import EditorialEngine,hard_editorial_reject
from telegram_autopilot.v2.source_fact_integrity import non_overridable_quality_issues
from telegram_autopilot.v2.virality_2369 import guidance
from telegram_autopilot.v2.editorial_integrity_2382 import recent_update_duplicate
ROWS={r['id']:r for r in json.loads((Path(__file__).parent/'fixtures/live_2384.json').read_text(encoding="utf-8"))}
C=ChannelConfig(2,'PROD','@test');R=ChannelConfig(3,'REG','@test',mode=ChannelMode.MONITORING)
@pytest.mark.parametrize('id,reason',[(128177,'CREATIVE_ROUTINE_EQUITY_TRANSACTION_2384'),(127797,'MONITORING_CONTEXTLESS_SOURCE_2384'),(128087,'MONITORING_CONTEXTLESS_SOURCE_2384'),(128131,'MONITORING_OUTAGE_ADDRESS_TEASER_2384')])
def test_actual_source_veto_at_admission_and_ready(id,reason):
    a=ROWS[id]; ch=C if a['channel_id']==2 else R
    assert source_reason(ch,a)==reason
    assert hard_editorial_reject(ch,a,a['final_text'])==reason
    e=EditorialEngine.__new__(EditorialEngine); e.store=Mock();e.gateway=Mock();e.store.get_article.return_value=a;e.store.get_channel.return_value=ch
    assert e.process_article(id).decision==Decision.REJECT
    e.gateway.run.assert_not_called()
@pytest.mark.parametrize('id',[128003,128020,127878,128143,128190,128213])
def test_positive_controls(id):
    a=ROWS[id];ch=C if a['channel_id']==2 else R
    assert not source_reason(ch,a)

def test_creative_scope():
    assert 'перший офіційний трейлер' in guidance(C)
    assert not creative_reason({'title':'Studio reveals a revolutionary new chair'})
    assert not creative_reason({'title':'Workers buy a minority stake in their company'})
    assert creative_reason({'title':'Company buys a stake in a luxury brand'})
    assert not source_reason(ChannelConfig(1,'CTRL','@test'),ROWS[128177]).startswith('CREATIVE_ROUTINE')

def test_real_aggregate_pair_and_updates():
    a,b=ROWS[128059],ROWS[128062]
    assert same_aggregate(b,a)
    assert not same_aggregate(a,b) # additional damage figure retained
    assert not same_aggregate(dict(b,source_published_at='2026-12-08T07:08:22+02:00'),a)
    assert not same_aggregate(dict(b,raw_text=b['raw_text'].replace('11 людей','12 людей')),a)
    assert not same_aggregate(dict(b,channel_id=2),a)
    assert not same_aggregate(dict(b,raw_text=b['raw_text'].replace('Ми в 📲','Відновили водопостачання. Ми в 📲')),a)
    assert not same_aggregate(dict(b,raw_text=b['raw_text'].replace('853 удари','854 удари')),a)

def test_pre_ai_committed_aggregate(monkeypatch):
    a,b=ROWS[128059],ROWS[128062];e=EditorialEngine.__new__(EditorialEngine);e.store=Mock();e.gateway=Mock();e.store.get_article.return_value=b;e.store.get_channel.return_value=R
    monkeypatch.setattr('telegram_autopilot.v2.editorial_integrity_2382.recent_update_duplicate',lambda *args:a['id'])
    assert e.process_article(b['id']).reason=='MONITORING_AGGREGATE_DUPLICATE_2384'
    e.store.mark_duplicate.assert_called_once();e.gateway.run.assert_not_called()

def test_final_copy_and_short_positive():
    assert any('CONTEXTLESS_COPY_2384' in x for x in non_overridable_quality_issues(R,ROWS[128087],ROWS[128087]['final_text']))
    a={'title':'Ремонтні роботи','raw_text':'Додаткові відключення світла: вул. Соборна, 15, з 09:00 до 15:00.'}
    assert any('OUTAGE_DETAILS_LOST' in x for x in copy_issues(R,a,'Запланували відключення світла.'))
    assert not any('OUTAGE_DETAILS_LOST' in x for x in copy_issues(R,a,a['raw_text']))
    assert not source_reason(R,{'title':'У Запоріжжі відкрили пункт обігріву.','raw_text':'У Запоріжжі відкрили пункт обігріву.'})
