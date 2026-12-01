"""2.3.75: owner format prohibition and actual semantic false-positive controls."""
import json
from pathlib import Path
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.compilation_2375 import compilation_reason, REASON
from telegram_autopilot.v2.editorial import EditorialEngine, EditorialOutcome, hard_editorial_reject
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, ChannelPolicy, Decision
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.event_dedupe_guard import event_fingerprint_same_event, _fingerprint_stats, _validated_cluster_same_event, SemanticGuardedPublisher
from telegram_autopilot.v2.science_reader_clarity_243 import science_plain_language_issue
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2.ai_gateway import _rc111_qa_signature
FIX=json.loads((Path(__file__).parent/'fixtures/live_2374_source_controls.json').read_text(encoding='utf-8'))
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
@pytest.mark.parametrize('cid',[1,2,3])
def test_real_gift_roundup_before_ai(cid):
 a=FIX['119589']; c=C[cid]
 assert source_reason(c,a)==REASON
 assert EditorialEngine.select(None,c,a).reason==REASON
 assert EditorialEngine.write(None,c,a,EditorialOutcome(Decision.PUBLISH)).reason==REASON
 assert hard_editorial_reject(c,a)==REASON
@pytest.mark.parametrize('title',['Top 10 best gadgets for a trip','50 funny memes','Gift guide for winter','20 Best Books of 2026','10 Best Stocking Stuffers Men Actually Want','Добірка фото за тиждень','Найкращі товари: дайджест','Weekly news roundup'])
def test_roundup_formats(title):
 assert compilation_reason({'title':title,'raw_text':''})==REASON
@pytest.mark.parametrize('i',['119376','119403','119456','119598','119619','119622','119593','119594'])
def test_single_event_allowed(i):
 assert not compilation_reason(FIX[i])
@pytest.mark.parametrize('title',['5 photos show damage to a bridge after a storm','3 games were banned after a court decision','A research team creates a new material','У Запоріжжі погодили 91 заяву на допомогу'])
def test_factual_enumeration_not_listicle(title):
 assert not compilation_reason({'title':title,'raw_text':'1. Fact A\n2. Fact B\n3. Fact C'})
@pytest.mark.parametrize('a,b',[('119598','118410'),('119619','117095'),('119589','118410')])
def test_actual_unrelated_stories(a,b):
 x,y=FIX[a],FIX[b]
 assert not event_fingerprint_same_event(x,y,commercial_profile=True,compound_events=True,rare_terms=True,scientific_names=True)[0]
 assert not _validated_cluster_same_event(_fingerprint_stats(x,y),commercial_profile=True)[0]
def test_prepublication_genre_rejection_not_duplicate():
 a=dict(FIX['119589'],stage='READY',decision='PUBLISH'); store=Mock();store.get_article.return_value=a;store.get_channel.return_value=C[2];store.delivery_journal.return_value={};store.publication_guard.return_value=(True,'OK')
 pub=object.__new__(SemanticGuardedPublisher);pub.store=store;pub.semantic_dedupe=Mock()
 assert pub.publish_one(a['id'])==REASON
 store.reject_editorial_article.assert_called_once_with(a['id'],REASON)
 pub.semantic_dedupe.prepublish.assert_not_called()
def test_acronym_once_and_retry_hint():
 assert science_plain_language_issue('NAND (тип флешпам’яті для зберігання даних) використано в новій системі. NAND працює в пристрої.')==''
 issue=science_plain_language_issue('Вчені дослідили NAND без пояснення.')
 assert 'SCIENCE_READER_ACRONYM' in issue
 assert _rc111_qa_signature(ValueError(issue))=='unexplained_acronym'
 assert retry_instruction_2370(ValueError(issue))

@pytest.mark.parametrize("body", [
    "Engineers proposed six new electrochemical designs. A paper reports lab measurements.",
    "Researchers tested six prototypes. The study reports performance measurements.",
])
def test_ranked_title_single_original_measured_study(body):
    a={"title":"The 6 Best Battery Designs from New Research","raw_text":body}
    assert compilation_reason(a)==""
    assert not source_reason(C[1],a)
    assert not hard_editorial_reject(C[1],a)

@pytest.mark.parametrize("body", [
    "New research suggests these are the best batteries.",
    "Engineers proposed six new electrochemical designs. A paper reports lab measurements. Our picks: Best Overall A.",
    "Engineers proposed six new electrochemical designs. A paper reports lab measurements. We may earn affiliate commission.",
    "Engineers proposed six new electrochemical designs. A paper reports lab measurements. Several studies contributed.",
    "Engineers proposed six new electrochemical designs. A paper reports lab measurements.\n1. Design A\n2. Design B\n3. Design C",
])
def test_ranked_title_research_mention_does_not_exempt_roundup(body):
    a={"title":"The 6 Best Battery Designs from New Research","raw_text":body}
    assert compilation_reason(a)==REASON
    assert hard_editorial_reject(C[1],a)==REASON
