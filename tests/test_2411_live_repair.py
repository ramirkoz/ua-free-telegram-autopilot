from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from telegram_autopilot.v2.regional_context_2410 import source_reason, copy_issue
from telegram_autopilot.v2.regional_daily_event_231 import daily_signature_2411, aggregate_relation_2410
from telegram_autopilot.v2.event_dedupe_guard import event_fingerprint_same_event
from telegram_autopilot.v2.editorial_live_2339 import source_same_event_without_update
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2.domain import ChannelConfig,DedupeProfile,ChannelMode
from telegram_autopilot.v2.cost_quality_232 import retry_instruction_2370
from telegram_autopilot.v2 import editorial_engine_248 as e
from telegram_autopilot import language_tool_local as lt

def article(raw,stamp='2026-12-11T12:02:12+02:00',**kw):
    return dict(raw_text=raw,title=raw[:180],source_published_at=stamp,source_url='https://t.me/example/1',canonical_source_url='https://t.me/example/1',**kw)

@pytest.mark.parametrize('raw',['🤬 Також ворог вдарив по транспорту в Олександрівському районі','Також окупанти атакували транспорт у місті.','А також ворог поцілив по будинку.'])
def test_dependent_source_early_and_final(raw):
    a=article(raw)
    assert source_reason(a)=='MONITORING_DEPENDENT_CAPTION_2411'
    assert copy_issue(a,'Ворог вдарив по транспорту.')
    c=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING,pipeline_v3='on')
    gateway=Mock()
    outcome=p.choose(SimpleNamespace(gateway=gateway),c,a)
    assert str(outcome.decision)=='REJECT'
    gateway.run.assert_not_called()

@pytest.mark.parametrize('raw',['Під час антимопедної роботи кулі попали біля дамби в припарковані авто та ще в одну квартиру','Також окупанти атакували Запоріжжя. У Хортицькому районі поранено чоловіка та пошкоджено авто.','У Запоріжжі відкрили новий центр реабілітації.','Очільниця Агенції розвитку Василівської громади взяла участь у навчальному візиті до Гданська. Програма охопила місцеве самоврядування та міжмуніципальну співпрацю.'])
def test_preserve_substantive_short_news(raw):assert not source_reason(article(raw))

FULL=article('909 ударів по 59 населених пунктах Запорізької області.22 людини поранені внаслідок ворожих атак на Запоріжжя та Запорізький район.',stamp='2026-12-11T07:06:56+02:00',source_id=1)
PART=article('Безперервні дронові атаки по Запоріжжю, прильоти по центру міста: 22 людини поранені за добуУпродовж 10 грудня російські війська завдали 909 ударів по населених пунктах Запорізької області. Тільки у Запоріжжі 19 людей отримали поранення. Прильоти були в районі ТЦ «Україна» та на Алеї троянд. Росіяни знову атакували транспортну інфраструктуру. 5 штурмів на Запорізьких напрямках відбили Сили оборони.',source_id=2)

def test_partial_daily_matches_full_and_is_source_only():
    assert daily_signature_2411(PART)[1:4]==(909,None,22)
    assert aggregate_relation_2410(PART,FULL)=='DUPLICATE'
    assert source_same_event_without_update(PART,FULL)
    assert event_fingerprint_same_event(PART,FULL,monitoring_profile=True)[0]
    assert aggregate_relation_2410(dict(PART,final_text='700 ударів, 10 людей поранені'),FULL)=='DUPLICATE'

@pytest.mark.parametrize('old,new',[('22 людини','23 людини'),('909 ударів','910 ударів'),('10 грудня','11 грудня'),('по населених пунктах','по 60 населених пунктах')])
def test_changed_totals_or_day_survive(old,new):
    a=dict(PART,raw_text=PART['raw_text'].replace(old,new))
    assert aggregate_relation_2410(a,FULL)!='DUPLICATE'
    assert not event_fingerprint_same_event(a,FULL,monitoring_profile=True)[0]

def test_daily_without_confirmed_regional_injury_not_guessed():
    a=dict(PART,raw_text=PART['raw_text'].replace('22 людини поранені за добу','є постраждалі'))
    assert daily_signature_2411(a) is None

def test_compact_rules_no_lost_unique_operator_rule():
    assert p._unique_rules('one\n two','one\nthree','two\nFour')=='one\ntwo\nthree\nFour'

def test_science_writer_explicitly_requires_acronym_explanation():
    c=ChannelConfig(1,'CTRL+UA','',pipeline_v3='on',dedupe_profile=DedupeProfile.SCIENTIFIC_NEWS,dedupe_scientific_names=True,dedupe_compound_events=True)
    brief=p.StoryBrief('publish','reason','lead','source quote',(),(),{},'','image_ok')
    assert 'незнайомого латинського скорочення' in p.writer_prompt(c,article('source'), 'source quote',brief,900)

def test_retry_contract_hints_match_actual_schema():
    assert 'E0001' in retry_instruction_2370(ValueError('BRIEF24_UNVERIFIED_EVIDENCE'))
    assert 'must_keep' in retry_instruction_2370(ValueError('BRIEF24_FACT_LIST'))
    assert 'reason_uk' in retry_instruction_2370(ValueError('BRIEF24_FIELD_reason_uk'))

def test_languagetool_not_ready_reason_without_install(monkeypatch):
    monkeypatch.setattr(lt,'_endpoint',lambda:'http://127.0.0.1:8081/v2/check')
    run=Mock(return_value=lt.LanguageToolEditResult('Текст.',0,failure_code='SERVER_NOT_READY'))
    monkeypatch.setattr(lt,'apply_local_languagetool_detailed',run)
    assert e.proofread_draft('Текст.','Джерело',900)[1]=={'state':'NOT_READY','changes':0,'reason':'SERVER_NOT_READY'}
    assert run.call_args.kwargs['allow_install'] is False
    assert run.call_args.kwargs['timeout']==4.0

def test_player_failure_retains_typed_reason():
    from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer, MediaPreflightPending
    from telegram_autopilot.v2.media_pipeline import MediaBundle,MediaItem
    from telegram_autopilot.media_engine_246 import MediaEngineError
    player='https://www.youtube.com/watch?v=abcdefghijk'
    a=dict(id=1,title='Official film trailer',raw_text='Film trailer',source_url='https://example.org/story')
    c=SimpleNamespace(id=2,mode=ChannelMode.EDITORIAL,policy=SimpleNamespace(normalized_media_policy=lambda:'required'))
    b=MediaBundle((MediaItem('video',player),),video_link=player,provenance=(('video',player,'ARTICLE_PLAYER'),))
    with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=b),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=True),patch('telegram_autopilot.v2.publisher.Publisher') as pub,patch('telegram_autopilot.player_integrity_2412.check_player',return_value=('Independently verified fixture trailer','PASS')),patch('telegram_autopilot.media_engine_246.download_player',side_effect=MediaEngineError('MEDIA_ENGINE_ACCESS_RESTRICTED')) as dl:
        pub.return_value._recover_expected_video_2374.return_value=b
        with pytest.raises(MediaPreflightPending,match='central_video_download_failed:MEDIA_ENGINE_ACCESS_RESTRICTED'):
            ensure_media_for_editorial_writer(object(),c,a)
        assert dl.call_count==1

def test_numbered_evidence_bracket_alias_is_exact():
    source='An exact source-owned sentence of sufficient length.'
    spans=e.evidence_spans(source)
    assert e.resolve_evidence('[E0001]',source,spans)==source
    for value in ('[E9999]','[E0001] plus extra','[E0001,E0002]'):
        with pytest.raises(ValueError):e.resolve_evidence(value,source,spans)


def test_media_retry_reason_and_startup_telemetry():
    from telegram_autopilot.v2.supervisor import media_wait_reason_2411,runtime_phase_2411
    from telegram_autopilot.v2.editorial_media_preflight_237 import MediaPreflightPending
    assert media_wait_reason_2411('MEDIA_PREWRITE','MEDIA_PREWRITE: central_video_missing')=='PLAYER_NOT_FOUND'
    assert media_wait_reason_2411('MEDIA_PREWRITE','MEDIA_PREWRITE: central_video_download_failed:MEDIA_ENGINE_HTTP_403')=='VIDEO_DOWNLOAD_FAILED'
    assert media_wait_reason_2411('TELEGRAM_VIDEO_PENDING','')=='TELEGRAM_VIDEO_PENDING'
    assert MediaPreflightPending('MEDIA_PREWRITE: central_video_download_failed:MEDIA_ENGINE_HTTP_403').retry_seconds==3600
    assert MediaPreflightPending('MEDIA_PREWRITE: no_source_media').retry_seconds==1200
    now=datetime.now(timezone.utc);rt={'running':True,'started_at':(now-timedelta(seconds=4)).isoformat(),'live_workers':0,'live_collectors':0}
    assert runtime_phase_2411(rt,3,now=now)=='STARTING'
    assert runtime_phase_2411(rt,3,now=now+timedelta(seconds=90))=='THREADS_INCOMPLETE'
    assert runtime_phase_2411(dict(rt,live_workers=3,live_collectors=3),3,now=now)=='RUNNING'

@pytest.mark.parametrize('failure,tries',[('MEDIA_ENGINE_FILE_SIZE',2),('MEDIA_ENGINE_FORMAT_UNAVAILABLE',2),('MEDIA_ENGINE_ACCESS_RESTRICTED',1),('MEDIA_ENGINE_NETWORK',1)])
def test_video_retry_lower_resolution_only_for_size_or_format(tmp_path,monkeypatch,failure,tries):
    from telegram_autopilot import media_engine_246 as m
    monkeypatch.setattr(m,'_root',lambda:tmp_path)
    monkeypatch.setattr(m,'_installed',lambda:tmp_path)
    monkeypatch.setattr(m,'_CACHE',__import__('collections').OrderedDict())
    monkeypatch.setattr(m,'_PROOF',{})
    monkeypatch.setattr(m,'_FAILED',__import__('collections').OrderedDict())
    calls=[]
    def run(args,timeout,**kw):
        calls.append(args)
        if len(calls)==1:raise m.MediaEngineError(failure)
        from pathlib import Path
        out=Path(args[args.index('--output')+1])
        out.write_bytes(b'mock validated MP4')
        out.with_suffix('.info.json').write_text(__import__('json').dumps({'id':'abcdefghijk','webpage_url':'https://www.youtube.com/watch?v=abcdefghijk','title':'Fixture verified video'}),encoding='utf-8')
    monkeypatch.setattr(m,'_run',run)
    validate=Mock();monkeypatch.setattr(m,'validate_file',validate)
    url='https://www.youtube.com/watch?v=abcdefghijk'
    if tries==2:
        assert m.download_player(url)==b'mock validated MP4'
        assert 'height<=360' in calls[1][calls[1].index('--format')+1]
        validate.assert_called_once()
    else:
        with pytest.raises(m.MediaEngineError,match=failure):m.download_player(url)
        validate.assert_not_called()
    assert len(calls)==tries


def test_actual_daily_commit_receipt_scope(tmp_path):
    import sqlite3
    from telegram_autopilot.v2.editorial_live_2339 import recent_committed_daily_duplicate_2411
    db=tmp_path/'ledger.db';con=sqlite3.connect(db)
    con.executescript('''CREATE TABLE articles(id,channel_id,stage,decision,published_at,raw_text,title,source_published_at);
    CREATE TABLE publication_delivery_journal(article_id,channel_id,state);
    CREATE TABLE delivery_receipt_archive(article_id,channel_id,state);''')
    now=datetime.now(timezone.utc).isoformat()
    con.execute('INSERT INTO articles VALUES(?,?,?,?,?,?,?,?)',(10,3,'PUBLISHED','PUBLISH',now,FULL['raw_text'],FULL['title'],FULL['source_published_at']))
    con.execute("INSERT INTO publication_delivery_journal VALUES(10,3,'UNKNOWN')");con.commit();con.close()
    def connect():
        c=sqlite3.connect(db);c.row_factory=sqlite3.Row;return c
    store=SimpleNamespace(connect=connect)
    assert recent_committed_daily_duplicate_2411(store,3,20,PART,window_hours=24)==0
    with connect() as c:c.execute("UPDATE publication_delivery_journal SET state='COMMITTED'")
    assert recent_committed_daily_duplicate_2411(store,3,20,PART,window_hours=24)==10
    assert recent_committed_daily_duplicate_2411(store,2,20,PART,window_hours=24)==0
    assert recent_committed_daily_duplicate_2411(store,3,20,PART,window_hours=0)==0
