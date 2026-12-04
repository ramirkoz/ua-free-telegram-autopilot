"""2.3.78: original-source scope and completed results, no Telegram or paid AI."""
import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from telegram_autopilot.v2.regional_integrity_2378 import distinct_event_reason, tree_duplicate_reason, source_reason, confirmed_local_damage, copy_issues
from telegram_autopilot.v2.editorial_integrity_2377 import find_committed_duplicate
from telegram_autopilot.v2.editorial_owner_2368 import source_reason as owner_gate
from telegram_autopilot.v2.editorial import hard_editorial_reject, deterministic_monitoring_exclusion, EditorialEngine, EditorialOutcome, restore_practical_literals, _postfactum_security_policy
from telegram_autopilot.v2.event_dedupe_guard import EventFingerprintDedupeEngine, event_fingerprint_same_event
from telegram_autopilot.v2.event_memory import _relation, EventMatch
from telegram_autopilot.v2.semantic_dedupe import semantic_same_event
from telegram_autopilot.v2.editorial_live_2339 import source_same_event_without_update
from telegram_autopilot.v2.domain import ChannelConfig, ChannelPolicy, ChannelMode, Decision
from telegram_autopilot.fact_guard import actionable_source_urls, strip_monitoring_nonform_urls
F=json.loads((Path(__file__).parent/'fixtures/live_2377_source_controls.json').read_text(encoding='utf-8'))
C=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING,policy=ChannelPolicy(channel_id=3))
CREATIVE=ChannelConfig(2,'ПРОДАНО!','',mode=ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=2))
def row(i,**kw):return dict(F[str(i)],**kw)

@pytest.mark.parametrize('a,b',[(123745,119147),(123780,123745),(123745,123780),(123780,119147)])
def test_actual_distinct_pairs_all_matchers(a,b):
    x,y=row(a),row(b)
    assert distinct_event_reason(x,y)
    assert not event_fingerprint_same_event(x,y,monitoring_profile=True)[0]
    assert not semantic_same_event(x,y)[0]
    assert not _relation(x,y)
    assert not source_same_event_without_update(x,y)

@pytest.mark.parametrize('published_only',[False,True])
def test_actual_pair_guard_prevents_shadow_fallback(published_only):
    x,y=row(123745),row(119147)
    store=MagicMock();store.get_article.return_value=x;store.get_channel.return_value=C
    engine=EventFingerprintDedupeEngine.__new__(EventFingerprintDedupeEngine);engine.store=store
    engine._ledger_candidates=MagicMock(return_value=[y]);engine._candidate_rows=MagicMock(return_value=[y]);engine._record_shadow_candidates=MagicMock()
    with patch('telegram_autopilot.v2.event_memory.find_published_event',return_value=EventMatch()),patch('telegram_autopilot.v2.event_dedupe_guard.find_initiative_duplicate',return_value=None),patch('telegram_autopilot.v2.editorial_integrity_2377.find_committed_duplicate',return_value=None),patch('telegram_autopilot.v2.event_dedupe_guard._validated_cluster_same_event',return_value=(True,'would falsely match')) as fuzzy:
        assert engine._find_duplicate(x['id'],published_only=published_only).relation=='SINGLE'
        fuzzy.assert_not_called()


def test_distinct_location_and_day_and_true_repeat():
    a=row(123745,content_hash='a');b=row(123745,content_hash='b',raw_text=row(123745)['raw_text'].replace('Новоолександрівка','Новоандріївка'))
    assert distinct_event_reason(a,b)
    b=row(123745,content_hash='b',raw_text=row(123745)['raw_text'].replace('2 грудня','1 грудня'))
    assert distinct_event_reason(a,b)
    assert not distinct_event_reason(a,row(123745,content_hash='c'))
    assert not distinct_event_reason(a,row(123745,channel_id=2,raw_text=b['raw_text']))
    assert not distinct_event_reason(a,row(123745,content_hash='a',raw_text=b['raw_text']))


def test_confirmed_local_damage_actual_and_alert_negatives():
    a=row(123784)
    assert confirmed_local_damage(a)
    assert not hard_editorial_reject(C,a)
    assert not deterministic_monitoring_exclusion(C,a)
    assert not _postfactum_security_policy(C,a)
    for text in ['Молнія на Хортиці','Молнія летить на Запоріжжя','Попередньо БпЛА «Молнія» пошкодив будинок у Запоріжжі.','БпЛА «Молнія» пошкодив будинок.','БпЛА «Молнія» пошкодив будинок у Запоріжжі, наслідки уточнюють.']:
        n=dict(a,raw_text=text,title=text)
        assert not confirmed_local_damage(n)
        assert hard_editorial_reject(C,n)


def test_bare_caption_at_all_boundaries_and_real_transport():
    a=row(123744);code='MONITORING_LOCATION_CAPTION_NO_EVENT_2378'
    assert source_reason(a)==code
    assert owner_gate(C,a)==code
    assert hard_editorial_reject(C,a,a['final_text'])==code
    assert EditorialEngine.select(None,C,a).reason==code
    assert EditorialEngine.write(None,C,a,EditorialOutcome(Decision.PUBLISH)).reason==code
    good=dict(a,raw_text='На зупинці «Василя Сергієнко» автобус №39 не курсуватиме з 12:00 через ремонт.',title='Зміна руху автобуса №39')
    assert not source_reason(good)
    assert copy_issues(good,a['final_text'])
    assert not copy_issues(good,good['raw_text'])


def test_tree_title_only_evidence_and_synthetic_full_source():
    # Current source title is genuine telemetry; source publication time is
    # unavailable in earlier SQLite, so use a clearly synthetic same-day time.
    a=row(123811,source_published_at='2026-12-03T11:00:00+02:00')
    b=row(123036)
    assert tree_duplicate_reason(a,b)
    assert not tree_duplicate_reason(dict(a,raw_text=a['final_text']+' Ялинку прикрасили та увімкнули гірлянди.'),b)
    assert distinct_event_reason(dict(a,raw_text=a['final_text']+' Ялинку прикрасили.'),b)
    assert not tree_duplicate_reason(dict(a,raw_text='У Запоріжжі встановили новорічну ялинку на площі Поляка.'),b)
    assert not tree_duplicate_reason(a,dict(b,stage='READY'))
    assert not tree_duplicate_reason(a,dict(b,final_text=''))
    assert not tree_duplicate_reason(dict(a,source_published_at='2026-12-05T12:00:00+02:00'),b)
    store=MagicMock();con=store.connect.return_value.__enter__.return_value
    con.execute.return_value.fetchall.return_value=[b]
    assert find_committed_duplicate(store,a)[0]==b['id']
    query=con.execute.call_args.args[0];assert 'COMMITTED' in query and 'delivery_receipt_archive' in query
    con.execute.return_value.fetchall.return_value=[]
    assert find_committed_duplicate(store,a) is None


def test_protocol_no_result_and_concrete_outcome():
    a=row(123802)
    # The delivered text demonstrates the weakness; don't treat a clipped
    # title as full source. Synthetic source control mirrors that wording.
    assert not source_reason(a)
    synthetic=dict(a,raw_text=a['final_text'])
    assert source_reason(synthetic)=='MONITORING_CONFERENCE_NO_CONCRETE_RESULT_2378'
    assert not source_reason(dict(synthetic,raw_text=synthetic['raw_text']+' Голова підписав угоду про створення центру.'))
    assert not source_reason(dict(synthetic,raw_text=synthetic['raw_text']+' Партнери зобов’язалися профінансувати проєкт.'))


def test_official_petition_preserved_and_no_invented_links():
    a=row(123748);url='https://petition.president.gov.ua/petition/270378'
    assert url in actionable_source_urls(a['raw_text'])
    text=restore_practical_literals(a,a['final_text'],hard_max_chars=1000)
    assert url in text
    assert url in strip_monitoring_nonform_urls(a,text)
    assert 'https://petition.president.gov.ua/petition/99999' not in strip_monitoring_nonform_urls(a,text+' https://petition.president.gov.ua/petition/99999')
    assert not actionable_source_urls('Підписати петицію https://petition.president.gov.ua.evil.test/petition/270378')
    assert not actionable_source_urls('Архів новин https://petition.president.gov.ua/petition/270378')
    from telegram_autopilot.v2.publisher import _strip_all_publication_links
    stripped=_strip_all_publication_links(text)
    assert url not in stripped and not stripped.endswith('Петиція:')


def test_owner_ford_approved_no_new_creative_veto():
    a=row(123797)
    assert not owner_gate(CREATIVE,a)
    assert not hard_editorial_reject(CREATIVE,a,a['final_text'])
