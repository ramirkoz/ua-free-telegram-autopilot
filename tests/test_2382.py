"""Regression contracts for source-owned regional integrity and schedules."""
import pytest
from telegram_autopilot.v2.editorial_integrity_2382 import (
    regional_source_reason, copy_issues, exact_table, schedule_issue, same_update,
)
from telegram_autopilot.v2.editorial_owner_2368 import source_reason, copy_issues as owner_copy
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode
from telegram_autopilot.v2.editorial import prepublish_quality_issues
from telegram_autopilot.v2.source_fact_integrity import non_overridable_quality_issues

REG=ChannelConfig(3,'GROM','@test',mode=ChannelMode.MONITORING)
SCI=ChannelConfig(1,'CTRL','@test')
PROD=ChannelConfig(2,'PROD','@test')

def row(raw,**kwargs):
    return dict({'id':1,'channel_id':3,'raw_text':raw,'title':raw[:250],
        'source_published_at':'2026-12-06T06:35:03+02:00','source_url':'https://example.org/news','canonical_source_url':'https://example.org/news'},**kwargs)

@pytest.mark.parametrize('raw',[
    '💔 Будинок в центрі міста...',
    '❗ Наслідки ворожих ударів по іншому району містаМи в 📲 https://example.org/x WhatsApp',
    'Також постраждав приватний сектор і ТЦ, повідомляє Рада оборони області',
    '🔴Про наслідки бомбардування в Олександрівському районі Запоріжжя - у коментарі голови райадміністрації.5️⃣ https://example.org/x Підписатись',
])
def test_bare_source_rejected_early(raw):
    assert regional_source_reason(row(raw))=='MONITORING_CONTEXTLESS_CAPTION_2382'
    assert source_reason(REG,row(raw))

@pytest.mark.parametrize('raw',[
    'У Запоріжжі відкрили новий пункт обігріву.',
    'У центрі міста пошкоджено будинок.',
    'У Запоріжжі працівники поліції евакуювали трьох людей.',
    'Про наслідки удару повідомили в адміністрації. У районі відновили водопостачання.',
])
def test_concrete_dispatch_still_eligible(raw):
    assert not regional_source_reason(row(raw))

@pytest.mark.parametrize('copy',[
    'У центрі міста — будинок.',
    'У ще одному районі Запоріжжя зафіксували наслідки ворожих ударів.',
    'Постраждали приватний сектор і торговий центр.',
    'Голова райадміністрації прокоментував наслідки бомбардування в Олександрівському районі Запоріжжя.',
])
def test_old_ready_contextless_copy_blocked(copy):
    a=row('У Запоріжжі пошкоджено будинок. На місці працювали комунальні служби.')
    assert any('CONTEXTLESS_COPY' in x for x in non_overridable_quality_issues(REG,a,copy))

ROWS=''.join(f'{i}.{j}: 06:30 – 10:30, 14:30 – 19:30' for i in range(1,7) for j in (1,2))
SOURCE='Знову ОНОВЛЕНО графіки на 6 ГРУДНЯ 1.1: 07:30 - 12:00, 16:00 - 21:00 1.2: 10:00 - 15:00 2.1: 07:30 - 10:30…🚧⚡️🕯Чергове оновлення графіків відключення світла по Запоріжжю на сьогодні!'+ROWS

def test_latest_complete_table_rendered_not_mixed():
    a=row(SOURCE); table=exact_table(a)
    assert len(table.splitlines())==14
    assert '07:30' not in table and '2.1: 06:30' in table
    assert not schedule_issue(a,table)
    assert "MONITORING_OPERATIONAL_UTILITY_244" in prepublish_quality_issues(REG,a,table)
    assert not non_overridable_quality_issues(REG,a,table)

@pytest.mark.parametrize('copy',[
    'У Запоріжжі оновили графіки на 6 грудня. Для черги 1.1 відключення з 07:30 до 12:00.',
    'У Запоріжжі оновили графіки на 6 грудня. 1.1: 06:30 – 10:30',
    'Графік на 6 грудня. Повний графік у джерелі. Відключення з 6:30.',
])
def test_partial_table_rejected(copy):
    assert schedule_issue(row(SOURCE),copy)

def test_source_pointer_without_partial_rows_allowed():
    assert not schedule_issue(row(SOURCE),'У Запоріжжі оновили графіки відключень на 6 грудня. Повний графік — у першоджерелі.')

def test_dont_infer_latest_revision_or_missing_group():
    assert not exact_table(row(SOURCE,source_published_at='2026-12-05T06:35:03+02:00'))
    assert not exact_table(row(SOURCE.replace('6.2:','6.1:')))
    assert not exact_table(row(SOURCE.replace('на сьогодні!','на сьогодні! Попередньо. ')))

def test_source_contract_not_global_length():
    assert not copy_issues('regional',row('У Запоріжжі відкрили центр.'),'У Запоріжжі відкрили центр.')

def test_price_catalog_and_second_study():
    assert any('PRICE_CATALOG' in x for x in owner_copy(PROD,row('Collection',channel_id=2),'Колекція: $10, $20, $30, $40.'))
    assert not copy_issues('creative',row('Collection'),'Колекція перетворює пакування на витвір мистецтва. Ціна $20.')
    assert any('SECOND_STUDY' in x for x in owner_copy(SCI,row('Study',channel_id=1),'Перше дослідження показало зміни. Інше, довше дослідження почалося із сімей.'))
    assert not copy_issues('science',row('Study'),'Друге дослідження охопило учасників і показало зростання показника.')

def test_count_only_repeat_but_not_new_fact():
    a=row('У Запоріжжі вже 19 травмованих після російської атакиСеред тих, хто дістав поранення, – троє дітей.',source_published_at='2026-12-05T23:40:54+02:00')
    b=row('Вже 19 поранених через ворожу атаку на Запоріжжя. Серед них троє дітей. Ще фото наслідків прильотів по Запоріжжю!',source_published_at='2026-12-06T00:03:17+02:00')
    assert same_update(b,a)
    assert not same_update(dict(b,raw_text=b['raw_text'].replace('19','20')),a)
    assert not same_update(dict(b,raw_text=b['raw_text']+' Відновлено водопостачання.'),a)
    assert not same_update(dict(b,channel_id=1),a)
    assert not same_update(dict(b,source_published_at='2026-12-06T01:03:17+02:00'),a)

def test_runtime_video_counter_retains_unique_observations_and_resets(tmp_path):
    from datetime import datetime, timedelta
    import json
    from telegram_autopilot.v2.video_runtime_2382 import RuntimeVideoCounter
    now=datetime.now().astimezone(); start=(now-timedelta(hours=2)).isoformat(); stamp=(now-timedelta(minutes=75)).strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
    def log(stream,event,d):return f'{stamp} INFO telegram_autopilot.v2.{stream} {event} '+json.dumps(d)+'\n'
    p=tmp_path/'media.log';p.write_text(log('media','prepared media',{'article_id':7,'video_expected_2381':True,'prepared_video_count_2381':1}),encoding='utf8')
    q=tmp_path/'publish.log';q.write_text(log('publish','published local-upload media with caption',{'article_id':7,'video_expected_2381':True,'published_video_count_2381':1,'media_outcome':'COMPLETE'}),encoding='utf8')
    c=RuntimeVideoCounter();r=c.snapshot(tmp_path,start,now=now,force=True)
    assert r['committed_video_articles_observed']==1 and r['prepared_video_articles_observed']==1
    p.unlink();q.unlink()
    assert c.snapshot(tmp_path,start,now=now,force=True)['video_files_committed_observed']==1
    assert c.snapshot(tmp_path,(now-timedelta(minutes=5)).isoformat(),now=now,force=True)['committed_video_articles_observed']==0
