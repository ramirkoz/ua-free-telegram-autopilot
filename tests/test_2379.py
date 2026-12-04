"""2.3.79 owner controls, actual stored source unless explicitly marked."""
import json
from pathlib import Path
from unittest.mock import MagicMock,patch
import pytest
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.editorial import EditorialEngine,EditorialOutcome,hard_editorial_reject,restore_practical_literals
from telegram_autopilot.v2.editorial_owner_2368 import source_reason,copy_issues
from telegram_autopilot.v2.editorial_integrity_2379 import editorial_reason,completed_rescue,distinct_aid_reason,numeric_issues
from telegram_autopilot.v2.regional_integrity_2378 import distinct_event_reason
from telegram_autopilot.v2.event_dedupe_guard import event_fingerprint_same_event,EventFingerprintDedupeEngine
from telegram_autopilot.v2.semantic_dedupe import semantic_same_event
from telegram_autopilot.v2.editorial_live_2339 import source_same_event_without_update
from telegram_autopilot.v2.event_memory import EventMatch,_relation
from telegram_autopilot.v2.monitoring_live_now import live_now_exclusion
from telegram_autopilot.fact_guard import actionable_source_urls,strip_monitoring_nonform_urls
F=json.loads((Path(__file__).parent/'fixtures/live_2378_source_controls.json').read_text(encoding="utf-8"))
def row(i,**kw):return dict(F[str(i)],**kw)
def channel(i):return ChannelConfig(i,'test','',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i,rejection_rules='[LIVE_NOW_RC96]' if i==3 else ''))
@pytest.mark.parametrize('i,code',[(123976,'EDITORIAL_CONVENTIONAL_PRODUCT_REVIEW_2379'),(124057,'EDITORIAL_NICHE_PERSONAL_UPDATE_2379'),(124097,'EDITORIAL_ROUTINE_PET_REACTION_2379'),(123969,'EDITORIAL_ARCHIVAL_STUDIES_RECAP_2379')])
def test_bad_source_all_gates(i,code):
    a=row(i);c=channel(a['channel_id']);assert editorial_reason(a)==code
    assert source_reason(c,a)==code
    assert hard_editorial_reject(c,a,a['final_text'])==code
    assert EditorialEngine.select(None,c,a).reason==code
    assert EditorialEngine.write(None,c,a,EditorialOutcome(Decision.PUBLISH)).reason==code
@pytest.mark.parametrize('i',[124038,123797,123967])
def test_owner_positive(i):
    a=row(i);assert not editorial_reason(a);assert not source_reason(channel(a['channel_id']),a)
@pytest.mark.parametrize('title,raw',[('Streamer discovers new species in live broadcast','Scientists confirmed a previously unknown species.'),('Cat accidentally shipped 600 miles','The cat returned home.'),('New research shows parrots react to novel stimuli','Researchers measured the response in a new study.'),('Researchers review new cancer findings','New study shows a promising clinical trial result.'),('Unusual chair built from recycled material','Original design and release price $350.')])
def test_no_topic_ban(title,raw):assert not editorial_reason(dict(title=title,raw_text=raw))
@pytest.mark.parametrize('a,b',[(123983,122610),(122610,123983),(124034,120670),(120670,124034)])
def test_real_distinct_aid(a,b):
    x,y=row(a),row(b)
    assert distinct_event_reason(x,y)
    assert not semantic_same_event(x,y)[0]
    assert not event_fingerprint_same_event(x,y,monitoring_profile=True)[0]
    assert not _relation(x,y)
    assert not source_same_event_without_update(x,y)
    assert not distinct_event_reason(x,dict(y,channel_id=2))
    assert not distinct_event_reason(dict(x,content_hash='same'),dict(y,content_hash='same'))
    assert not distinct_event_reason(x,dict(x,content_hash='different'))
@pytest.mark.parametrize('a,b',[(123983,122610),(124034,120670)])
def test_pair_veto_shadow(a,b):
    x,y=row(a),row(b);store=MagicMock();store.get_article.return_value=x;store.get_channel.return_value=channel(3)
    engine=EventFingerprintDedupeEngine.__new__(EventFingerprintDedupeEngine);engine.store=store
    engine._ledger_candidates=MagicMock(return_value=[y]);engine._candidate_rows=MagicMock(return_value=[y]);engine._record_shadow_candidates=MagicMock()
    with patch('telegram_autopilot.v2.event_memory.find_published_event',return_value=EventMatch()),patch('telegram_autopilot.v2.event_dedupe_guard.find_initiative_duplicate',return_value=None),patch('telegram_autopilot.v2.editorial_integrity_2377.find_committed_duplicate',return_value=None),patch('telegram_autopilot.v2.event_dedupe_guard._validated_cluster_same_event',return_value=(True,'false match')) as fuzzy:
        assert engine._find_duplicate(x['id'],published_only=True).relation=='SINGLE';fuzzy.assert_not_called()
def test_rescue_real_and_alert_negative():
    a=row(123965);c=channel(3);assert completed_rescue(a);assert not live_now_exclusion(c,a)
    assert not hard_editorial_reject(c,a)
    for raw in ['Дрон летить на Запоріжжя.','Рятувальники зараз шукають дітей, загроза дрона триває.',a['raw_text']+' Зараз летить БпЛА на місто.']:
        assert not completed_rescue(dict(a,raw_text=raw));assert live_now_exclusion(c,dict(a,title=raw,raw_text=raw))
@pytest.mark.parametrize('i,code',[(123996,'MONITORING_NONREGIONAL_POLITICAL_COMMENT_2379'),(123888,'MONITORING_INDEPENDENT_SPORTS_EVENTS_2379')])
def test_regional_source_reject(i,code):assert source_reason(channel(3),row(i))==code

def test_real_form_restoration():
    a=row(123992);urls=actionable_source_urls(a['raw_text']);assert len(urls)==1 and 'docs.google.com/forms/' in urls[0]
    out=restore_practical_literals(a,a['final_text'],hard_max_chars=1000);assert urls[0] in out
    assert urls[0] in strip_monitoring_nonform_urls(a,out)
    assert not actionable_source_urls('Реєстрація завершена. '+'x'*400+' '+urls[0])
    assert not actionable_source_urls('Реєстрація дітей. '+'x'*400+' https://docs.google.com.evil.test/forms/d/e/aaa/viewform')
    assert not actionable_source_urls('Новини громади. '+'x'*400+' '+urls[0])
def test_numeric_ambiguity_not_guessed():
    a=row(124081);assert numeric_issues(a,a['final_text']);assert copy_issues(channel(3),a,a['final_text'])
    assert not numeric_issues(a,'Сума 35 550 грн.');assert not numeric_issues(a,'Сума 35,55 млн грн.');assert not numeric_issues(a,'Виділено 500 тисяч гривень.')


def test_relic_story_kept_age_conflict_flagged():
    a=row(124038);c=channel(1)
    assert not source_reason(c,a)
    assert any('CHRONOLOGY_CONFLICT_2379' in x for x in copy_issues(c,a,a['final_text']))
    assert not any('CHRONOLOGY_CONFLICT_2379' in x for x in copy_issues(c,a,a['final_text'].replace('2000-річної кістки','кістки')))
