"""Offline owner-policy regressions; no network, production Data or paid AI."""
import json
from types import SimpleNamespace
from unittest.mock import patch, Mock
import pytest
from telegram_autopilot.v2 import editorial_policy_244 as policy
from telegram_autopilot.v2 import editorial_pipeline_24 as pipeline
from telegram_autopilot.v2 import editorial_owner_2368 as owner
from telegram_autopilot.v2 import regional_service_24 as service
from telegram_autopilot.media_pipeline import PreparedMedia
from telegram_autopilot.source_media_2357 import choose_editorial_media

def article(title,raw=''):
    return {'id':12,'title':title,'raw_text':raw or title,'source_id':1,'source_url':'https://example.org/story','canonical_source_url':'https://example.org/story','source_published_at':'2026-12-10'}

@pytest.mark.parametrize('title',[
    'Розпочато реверсивний рух мостом імені Преображенського з лівого берега в напрямку острова Хортиця: рух здійснюється двома смугами в одному напрямку, без зустрічного руху.',
    'Міст перекрито до 17:00', 'Відновили рух мостом', 'На мосту утворився затор', 'Закрили міст', 'Відкрили міст',
    'У Запоріжжі обмежили рух дорогою, об’їзд через вулицю', 'Рух транспорту перекрили до 18:00',
    'Повітряна тривога!', 'Відбій тривоги', 'У Запоріжжі оголосили повітряну тривогу', 'БПЛА на Запоріжжя', 'Шахеди летять', 'Чутно вибухи',
    'Запоріжжя: аварійне відключення води до 14:00', 'Графік погодинних відключень на завтра', 'ГПВ на 11 грудня', 'Без світла до 20:00', 'Відновлено електропостачання'
])
def test_operational_rejected(title):
    assert policy.regional_reason(article(title)).startswith('MONITORING_OPERATIONAL_')

@pytest.mark.parametrize('title,raw',[
    ('Відкрили школу на вулиці Перемоги','У громаді після реконструкції відкрили школу.'),
    ('Відкрили новий міст','Міст збудували за два роки.'),
    ('Завершено ремонт мосту','Відремонтували міст після пошкодження.'),
    ('Гаврилівська громада передала плівку військовим','Рулони передано для облаштування укриття.'),
    ('У Запоріжжі пошкоджено будинок','Внаслідок атаки пошкоджено будинок; підтверджено наслідки.'),
    ('Без світла 10 тисяч абонентів після атаки','Пошкоджено три підстанції. Відомі підтверджені наслідки атаки.'),
    ('Громада облаштує укриття','Там можна буде перечекати повітряну тривогу.'),
    ('Новий постійний маршрут','Змінено схему руху на постійній основі.')
])
def test_durable_news_not_vetoed(title,raw): assert policy.regional_reason(article(title,raw))==''
# Owner 21 Dec: prior permission to publish future cultural notices and
# bridge status (even with planned repair context) is explicitly superseded.
@pytest.mark.parametrize('title,raw',[
    ('Міст закрито','Капітальний ремонт триватиме до кінця року.'),
    ('У Запоріжжі відкриють виставку','Виставка відкриється 20 грудня.'),
])
def test_2430_notices_no_longer_eligible(title,raw):
    assert policy.regional_reason(article(title,raw)).endswith('_2430')


def test_ready_body_veto(): assert policy.regional_reason(article('Місцева подія','У громаді відбувся захід.'),'Розпочато реверсивний рух мостом.')=='MONITORING_OPERATIONAL_TRAFFIC_244'

def test_service_renderer_cannot_bypass(): assert service.render_service(None,article('Запоріжжя: обмежили рух вулицею, об’їзд через іншу смугу')) is None

def test_source_hook_before_selector():
    a=article('Розпочато реверсивний рух мостом'); channel=SimpleNamespace(id=3)
    with patch.object(owner,'role',return_value='regional'),patch.object(pipeline,'lane',return_value='regional'):
        assert owner.source_reason(channel,a)=='MONITORING_OPERATIONAL_TRAFFIC_244'
        engine=SimpleNamespace(gateway=Mock())
        assert str(pipeline.choose(engine,channel,a).decision)=='REJECT'
        engine.gateway.run.assert_not_called()

@pytest.mark.parametrize('role,title', [('creative','A journalist’s joke about predicting the future backfired with readers, exposing a trap in science reporting'),('science','Uber EV drivers can now fast-charge without leaving the app')])
def test_live_false_positive_rejected(role,title): assert policy.source_reason(role,article(title))

@pytest.mark.parametrize('role,title',[('creative','New study reveals how memories change after sleep'),('creative','Huawei WiFi Mesh X2 Pro Review: The Wi-Fi 7 Router That Camouflages in Your Decor'),('creative','Porsche recalls vehicles after investigation'),('science','How a Swiss startup turned 50,000 neural networks into training data for a single AI model'),('science','New wireless charging technology demonstrated by Uber engineers')])
def test_positive_topics_retained(role,title): assert not policy.source_reason(role,article(title))

@pytest.mark.parametrize('text',['За матеріалом, гра заробила близько $5 млрд.','Гра вийшла. За інформацією джерела, її продажі зросли.','У матеріалі йдеться про гру.','Як зазначається у статті, продажі зросли.','Автор статті повідомляє про нову модель.','За даними джерела, це оцінка.'])
def test_generic_attribution(text): assert policy.voice_issue(text)

@pytest.mark.parametrize('text',['За оцінкою аналітиків, гра заробила близько $5 млрд.','Дослідники повідомили, що результат потребує перевірки.','Компанія заявила, що продажі зросли.','Він сказав: «За матеріалом, гра заробила мільярд».','За даними Reuters, суму оцінюють у $5 млрд.'])
def test_meaningful_attribution_preserved(text): assert not policy.voice_issue(text)

def verdict(kind='publish',reason='Конкретний підтверджений факт'):
    return {'verdict':kind,'reason_uk':reason,'checks':{k:kind=='publish' or k!='lead' for k in pipeline.CHECKS},'issues':[] if kind=='publish' else [{'type':'other','quote':'Текст.','replacement':''}]}

def test_reader_can_reject_topic():
    assert pipeline.parse_review(json.dumps(verdict('reject','NO_STORY: нудна професійна довідка')),'Текст.')['verdict']=='reject'
    for kind in ('publish','fix'):
        with pytest.raises(ValueError):pipeline.parse_review(json.dumps(verdict(kind,'NO_STORY: нудна професійна довідка')),'Текст.')

def test_reader_prompt_contains_current_role():
    with patch.object(pipeline,'lane',return_value='creative'):
        s=pipeline.review_prompt(article('News'),'source',pipeline.StoryBrief('publish','why','','',(),(),{},'','none'),'Текст.',object())
    assert all(x in s for x in ('NO_STORY:', 'ПРОДАНО!', 'самостійним голосом редакції','не ремонтуй слабку тему'.capitalize()))

def test_selector_policy_appended_after_custom():
    c=SimpleNamespace(policy=SimpleNamespace(rejection_rules='OLD_RULE',selection_rules='OLD_SELECTION',selector_extra_prompt='OLD_EXTRA'))
    with patch.object(pipeline,'lane',return_value='regional'):
        s=pipeline.select_prompt(c,article('News'),'Source text')
    assert s.index('OLD_EXTRA')<s.index('ОСТАННЄ ОБОВ’ЯЗКОВЕ ПРАВИЛО ВЛАСНИКА 2.4.4')<s.index('<<<DATA')

@pytest.mark.parametrize('old_verdict',['publish','reject','fix'])
def test_old_ready_one_review(old_verdict):
    cache={}; a=dict(article('News','Source text, enough information to review.'),draft_text='Текст.',ai_provider='openrouter',ai_model='openai/gpt-6-luna'); c=SimpleNamespace(id=2,policy='policy'); g=Mock();g.run.return_value=SimpleNamespace(text=json.dumps(verdict(old_verdict)))
    def get(_,aid,stage,token):return cache.get((aid,stage,token))
    def put(_,aid,stage,token,value):cache[(aid,stage,token)]=value
    with patch.object(pipeline,'lane',return_value='creative'),patch.object(pipeline,'get_receipt',side_effect=get),patch.object(pipeline,'put_receipt',side_effect=put):
        token=pipeline.key(c,a,'accepted','Текст.');cache[(12,'accepted',token)]={'reason':'old'}
        first=pipeline.revalidate_ready_244(None,g,c,a,'Текст.')
        second=pipeline.revalidate_ready_244(None,g,c,a,'Текст.')
        assert bool(first)==bool(second)==(old_verdict!='publish')
        assert g.run.call_count==1
        if old_verdict=='publish': assert cache[(12,'accepted',token)]['policy_244']

def test_old_ready_wrapper_no_paid_retry():
    g=Mock(); a=article('News'); c=SimpleNamespace(id=2,policy='policy')
    with patch.object(pipeline,'lane',return_value='creative'),patch.object(pipeline,'get_receipt',return_value={'reason':'old'}):
        assert pipeline.revalidate_ready_244(None,g,c,a,'За матеріалом, це факт.')=='EDITORIAL_META_ATTRIBUTION_244'
    g.run.assert_not_called()

def test_validated_source_owned_video_preferred():
    image=PreparedMedia(0,'image','https://example.org/photo.jpg',caption='Robot demonstration',relevance_score=95)
    video=PreparedMedia(1,'video','https://example.org/robot-demo.mp4',caption='Robot demonstration',relevance_score=40,video_provenance='article_html5')
    with patch('telegram_autopilot.source_media_2357.video_has_story_proof',return_value=True):
        assert choose_editorial_media([image,video],'Robot demonstration','A robot demonstration took place.')==[video]
    with patch('telegram_autopilot.source_media_2357.video_has_story_proof',return_value=False):
        assert choose_editorial_media([image,video],'Robot demonstration','A robot demonstration took place.')==[image]

@pytest.mark.parametrize('markup,expected',[
    ('<video src="blob:https://example.org/placeholder" data-src="https://example.org/story.mp4"></video>','video|https://example.org/story.mp4'),
    ('<video><source src="about:blank" data-src="https://example.org/story.mp4" type="video/mp4"></video>','video|https://example.org/story.mp4'),
    ('<iframe src="about:blank" data-src="https://www.youtube.com/embed/abcdefghijk"></iframe>','iframe|https://www.youtube.com/watch?v=abcdefghijk'),
    ('<figure><img data-src="data:image/gif;base64,AAAA" src="https://example.org/story.jpg" alt="Robot demonstration"></figure>','https://example.org/story.jpg'),
])
def test_lazy_scoped_media(markup,expected):
    from telegram_autopilot.article_extractor import extract_article_content
    html='<html><head><title>Robot demonstration</title></head><body><article><h1>Robot demonstration</h1><p>A robot demonstration was recorded for the story. The robot completed a test and demonstrated the new capability.</p>'+markup+'</article></body></html>'
    assert expected in extract_article_content(html,'https://example.org/news/robot').media_urls

def test_fake_player_host_not_admitted():
    from telegram_autopilot.article_extractor import extract_article_content
    html='<article><h1>Robot demonstration</h1><p>Robot demonstration story with a specific new result.</p><iframe src="https://example.org/youtube.com/watch?v=abcdefghijk"></iframe></article>'
    assert not any(x.startswith('iframe|') for x in extract_article_content(html,'https://example.org/news/robot').media_urls)
