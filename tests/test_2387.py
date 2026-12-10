"""Regression checks for the 2.3.86 live editorial/queue failures."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from telegram_autopilot.v2.study_result_completeness_2347 import study_results_missing_2347, study_results_guidance_2347
from telegram_autopilot.video_recovery_2381 import central_video_signal
from telegram_autopilot.v2.publisher import Publisher
from telegram_autopilot.v2.media_pipeline import MediaBundle, MediaItem
from telegram_autopilot.fact_guard import article_actionable_source_urls, strip_monitoring_nonform_urls, validate_fact_guard
from telegram_autopilot.v2.editorial import restore_practical_literals
from telegram_autopilot.v2.supervisor import SupervisorService, SupervisorConfig
from test_2216_priority_age_and_entity_qa import _seed_backlog, _picked_source
from test_216_ready_buffer_supervisor import _snapshot


def test_named_sample_cannot_borrow_other_study_outcome():
    source = {'title':'Psychologists test humor and mental distance', 'raw_text':
        'An experiment tested 54 outpatients in remission. Participants viewed distressing photos. '
        'Generating jokes lowered negative emotions and raised positive ones. '
        'Still, humor worked no better than plain positive reappraisal. '
        'A separate study surveyed 120 adults. They reported lower stress.'}
    failed = ('В експерименті 54 пацієнтів попросили вигадати жартівливі коментарі. '
              'В опитуванні 120 дорослих виявили зниження рівня стресу.')
    good = ('В експерименті 54 пацієнтів гумор зменшував негативні емоції та посилював позитивні почуття. '
            'В опитуванні 120 дорослих виявили зниження рівня стресу.')
    assert study_results_missing_2347(source, failed).startswith('STUDY_SAMPLE_RESULT_MISSING_2387')
    assert not study_results_missing_2347(source, good)
    assert 'no better than plain positive reappraisal' in study_results_guidance_2347(source)


@pytest.mark.parametrize('title,body,expected',[
    ('Tiny Ducks Operate Big Machines in a Tasty LEGO Pizza Factory Stop Motion Animation','Animator makes a LEGO film.',True),
    ('New video game releases','A studio released a game.',False),
    ('An artist created sculptures','A gallery shows the work.',False),
    ('A new campaign film','The creative campaign is a film.',True),
])
def test_video_story_signal(title,body,expected):
    assert central_video_signal(title,body) == expected


def test_video_backoff_does_not_send_or_rewrite():
    store=Mock(); pub=Publisher(store)
    pub._media_recovery_plan=Mock(return_value=('recoverable',600,1))
    a={'id':123}; bundle=MediaBundle((MediaItem('image','https://example.org/photo.jpg'),))
    assert pub._central_video_backoff_2387(a,bundle,2)=='CENTRAL_VIDEO_REQUIRED_2387'
    assert store.publication_backoff.call_args.kwargs['retry_seconds']==600
    store.archive_permanent_missing_media.assert_not_called()
    pub._media_recovery_plan.return_value=('permanent',None,5)
    pub._central_video_backoff_2387(a,bundle,2)
    store.archive_permanent_missing_media.assert_called_once()


def test_practical_form_title_context_consistent():
    url='https://forms.gle/Abc123xyz'
    a={'title':'Відкрита реєстрація на отримання допомоги', 'raw_text':'Участь доступна мешканцям громади. '+url,
       'source_name':'Громада','source_url':'https://example.org/notice'}
    assert article_actionable_source_urls(a)==[url]
    result=restore_practical_literals(a,'Допомога доступна мешканцям громади.',hard_max_chars=750)
    assert url in result
    assert url in strip_monitoring_nonform_urls(a,result)
    assert url not in strip_monitoring_nonform_urls(a,'https://example.org/notice')
    validate_fact_guard(a,result)


def test_creative_elevated_queue_prefers_fresh_without_deletion(tmp_path):
    # 21 candidates, 16 TTL slots: elevated, not legacy >32 overload.
    store=_seed_backlog(tmp_path,old_priority=2,fresh_priority=95,old_hours=4,fresh_hours=1,old_count=20,channel_id=2)
    assert _picked_source(store,channel_id=2)==2
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM jobs WHERE state='QUEUED'").fetchone()[0]==20
        assert con.execute('SELECT min_publish_interval_minutes FROM channels').fetchone()[0]==45


def test_ready_capacity_and_ttl_are_separate_diagnostics():
    supervisor=object.__new__(SupervisorService);supervisor.store=SimpleNamespace(get_channel=lambda _:None)
    snap=_snapshot();stats=snap['channel_stats']['1'];stats.update(ready_publishable=4,ready_buffer_usable=2,due_jobs=64,oldest_due_age_seconds=81160)
    r=supervisor._operational_states(snap,SupervisorConfig())['1']
    assert r['cadence_buffer_paused_2387'] and r['ttl_pressure_2387']
    assert r['state']=='DEGRADED'
    stats['ready_buffer_usable']=0
    assert supervisor._operational_states(snap,SupervisorConfig())['1']['state']=='STALLED'
