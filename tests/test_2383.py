"""2.3.83 regression controls from 06.12.2026 live audit; no network/Data writes."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, ChannelPolicy, Decision
from telegram_autopilot.v2.editorial import EditorialEngine, EditorialOutcome, prepublish_quality_issues, hard_editorial_reject
from telegram_autopilot.v2.editorial_owner_2368 import source_reason
from telegram_autopilot.v2.editorial_integrity_2383 import exact_civic_report, distinct_scope, evidence_service
from telegram_autopilot.v2.source_fact_integrity import non_overridable_quality_issues
from telegram_autopilot.v2.regional_integrity_2378 import distinct_event_reason
from telegram_autopilot.v2.private_document_contact_2322 import no_announcement_reason_2322
from telegram_autopilot.v2.ai_gateway import GatewayExhausted, _contract_class_failure
from telegram_autopilot.v2.runtime import _rc111_quality_retry_limit

CREATIVE=ChannelConfig(2,'ПРОДАНО!','@test')
REGIONAL=ChannelConfig(3,'ГРОМАДИ','@test',mode=ChannelMode.MONITORING,policy=ChannelPolicy(target_min_chars=500,target_max_chars=750))

def row(raw, **kw):
    return dict({'id':1,'channel_id':3,'title':raw[:250],'raw_text':raw,'source_url':'https://t.me/source/1','canonical_source_url':'https://t.me/source/1'},**kw)

@pytest.mark.parametrize('title',[
    'Undertale creator Toby Fox responds after fans are stunned to learn he has a wife and child',
    'Fans discover a streamer has a wife and children',
    'Фанати дізналися, що розробник одружений і має дітей',
])
def test_private_life_gossip_rejected_at_source_and_ready(title):
    a=row(title,channel_id=2)
    assert source_reason(CREATIVE,a)=='CREATIVE_NICHE_PRIVATE_LIFE_GOSSIP_2383'
    assert hard_editorial_reject(CREATIVE,a,'Текст для перевірки.')=='CREATIVE_NICHE_PRIVATE_LIFE_GOSSIP_2383'

@pytest.mark.parametrize('title',[
    'Fortnite players already unlocked Thor’s hammer for everyone by winning 22 straight games',
    'Developer and wife set world record in gaming fundraiser, fans react',
    'Study finds a relationship between family sleep patterns and stress',
])
def test_positive_topic_not_blacklisted(title):
    assert not source_reason(CREATIVE,row(title,channel_id=2)).startswith('CREATIVE_NICHE_PRIVATE_LIFE')

GALLERY='«Малюю Перемогу»Дитячі малюнки, сповнені віри, надії та любові до України. Дякуємо всім дітям за творчість і небайдужість.'
def test_gallery_with_no_result_and_real_outcome():
    assert source_reason(REGIONAL,row(GALLERY))=='MONITORING_PARTICIPATION_GALLERY_NO_RESULT_2383'
    assert not source_reason(REGIONAL,row(GALLERY+' На виставці представили 120 робіт.')).startswith('MONITORING_PARTICIPATION_GALLERY')

def test_document_submission_not_lost_found():
    text='Комісія ООН приймає свідчення про конфіскацію житла. Якщо знайшли документ про право власності, можна додати докази. https://ukraine.un.org/en/326935-call-submissions-united-nations-independent-international-commission-inquiry-ukraine'
    assert evidence_service(text)
    assert not no_announcement_reason_2322(row(text))
    assert no_announcement_reason_2322(row('Знайшли паспорт. Допоможіть знайти власника.'))=='MONITORING_CLASSIFIED_LOST_FOUND_2322'
    assert not evidence_service(text.replace('ukraine.un.org','example.org'))
    assert not evidence_service(text+' Поверніть паспорт власнику.')

def test_distinct_local_incident_scopes():
    a=row('Масштабні пошкодження житлового фонду та цивільної інфраструктури Запоріжжя. Пошкоджено житлові будинки.')
    b=row('Повідомили про удар по інфраструктурі підрозділу у тимчасово окупованому Бердянську.')
    assert distinct_event_reason(a,b).startswith('2383')
    assert distinct_event_reason(b,a).startswith('2383')
    assert not distinct_scope(a['raw_text'],a['raw_text'])
    assert not distinct_event_reason(dict(a,channel_id=2),b)

REPORT='Муніципальна варта підбиває підсумки тижняІнспектори склали 11 адміністративних протоколів:▪️ Дніпровський район — 4▪️ Заводський район — 3▪️ Вознесенівський район — 2▪️ Шевченківський і Хортицький райони — по 1Також інспектори допомагали ліквідовувати наслідки російських атак, перевіряли укриття та забезпечували громадський порядок під час демонтажу незаконної споруди.~Запорізька міська рада:🕊 https://www.instagram.com/zaporizhzhia_city_council/ Instagram'

def test_civic_report_exact_and_all_final_gates():
    a=row(REPORT)
    result=exact_civic_report(a)
    assert result and '11 адміністративних протоколів' in result
    assert not prepublish_quality_issues(REGIONAL,a,result)
    assert not non_overridable_quality_issues(REGIONAL,a,result)
    assert not exact_civic_report(row(REPORT.replace('11 адміністративних','12 адміністративних')))
    assert not exact_civic_report(row(REPORT.replace('~Запорізька міська рада:', '')))
    assert not exact_civic_report(row(REPORT.replace('Дніпровський район','Заводський район')))

def test_writer_reject_does_not_become_ready(monkeypatch):
    a=row('У Запоріжжі завершили ремонт укриття. Міська рада повідомила про виконані роботи.')
    store=Mock();store.get_article.return_value=a;store.get_channel.return_value=REGIONAL
    engine=EditorialEngine.__new__(EditorialEngine);engine.store=store
    engine.select=Mock(return_value=EditorialOutcome(Decision.PUBLISH))
    engine.write=Mock(return_value=EditorialOutcome(Decision.REJECT,reason='MONITORING_COMMITTED_UPDATE_DUPLICATE_2382'))
    monkeypatch.setattr('telegram_autopilot.v2.editorial.topic_saturation_reason',lambda *_:'')
    monkeypatch.setattr('telegram_autopilot.v2.focused_rewrite.focused_rewrite_instructions',lambda *_:'')
    result=engine.process_article(1)
    assert result.decision==Decision.REJECT
    store.reject_editorial_article.assert_called_once_with(1,result.reason)
    store.mark_ready.assert_not_called()

def test_language_failure_is_not_provider_contract_but_bounded_retry():
    assert not _contract_class_failure(ValueError('AI не повернув природний український текст'))
    assert _rc111_quality_retry_limit('AI не повернув природний український текст')==1
    assert _rc111_quality_retry_limit('Provider returned an empty assistant response')==1
    assert not _contract_class_failure(ValueError('AI додав число'))

def test_cross_channel_same_numeric_id_cannot_recover_video(monkeypatch):
    from telegram_autopilot.v2 import strict_ingest as s
    from telegram_autopilot.v2.ingest import TelegramEntry
    orig=TelegramEntry('owner/55','Original',None,[],video_attachment_seen=True)
    monkeypatch.setattr(s.collector,'_source_fetch',lambda *a,**k:SimpleNamespace(body=b'html'))
    class Parser:
        def __init__(self,*a): self.entries=[TelegramEntry('other/55','other',None,['video|https://cdn.example.org/video.mp4'])]
        def feed(self,*a): pass
        def close(self): pass
    monkeypatch.setattr(s,'StrictTelegramParser',Parser)
    assert s._hydrate_exact_video_post('owner',orig).video_recovery=='no_video'
    assert not orig.media
