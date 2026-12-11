import pytest
from telegram_autopilot.v2.regional_context_2410 import source_reason,copy_issue,source_text
from telegram_autopilot.v2.regional_daily_event_231 import aggregate_signature_2410,regional_daily_relation
from telegram_autopilot.v2.editorial_live_2339 import source_same_event_without_update
from telegram_autopilot.v2.editorial_owner_2368 import source_reason as owner_reason
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode
from telegram_autopilot.browser_media_249 import discover_in_html
from telegram_autopilot.media_engine_246 import classify_player_error

C=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING,pipeline_v3='on')
def art(raw,when='2026-12-11T07:06:56+02:00',**kwargs):
    return dict(raw_text=raw,title=raw[:180],source_published_at=when,source_url='https://t.me/example/1',canonical_source_url='https://t.me/example/1',**kwargs)

def test_real_owner_negative_and_positives():
    bad=art('🤷 Чи є комусь з чиновників діло хоч до чогось в нашому місті? Питання риторичне Ну проте містянам вранці повідомили, що вчора в Запоріжжі народилося три дитини. Дякуємо🤷#чесні_емоції Ми в 📲 https://whatsapp.com/channel/example')
    assert source_reason(bad)=='MONITORING_EDITORIAL_TROLLING_2410'
    assert owner_reason(C,bad)=='MONITORING_EDITORIAL_TROLLING_2410'
    assert copy_issue(bad,'У Запоріжжі вчора народилося троє дітей.')
    incident=art('❗️Під час антимопедної роботи кулі попали біля дамби в припарковані авто та ще в одну квартируМи в 📲 https://whatsapp.com/channel/example')
    assert len(source_text(incident))<150
    assert not source_reason(incident)
    assert not owner_reason(C,incident)
    visit=art('Очільниця Агенції розвитку Василівської громади взяла участь у триденному навчальному візиті до Гданська. Програма візиту, що розпочалася 25 листопада, була присвячена вивченню польського досвіду місцевого самоврядування, регіонального розвитку, міжмуніципальної співпраці та молодіжної політики. Учасниці ознайомилися з роботою порту та обговорили перспективи відновлення портової інфраструктури південних регіонів України.')
    assert not owner_reason(C,visit)

@pytest.mark.parametrize('raw',['Ось так і живемо. https://example.org/a','Без коментарів. #новини','Деталі на скриншоті.','На фото все видно.','Дивіться самі.','У Запоріжжі вчора народилося троє дітей.'])
def test_dependent_captions(raw):assert source_reason(art(raw))

def test_short_news_not_padded_or_rejected():
    assert not source_reason(art('У Запоріжжі відкрили новий реабілітаційний центр для ветеранів.'))
    assert not source_reason(art('У Запоріжжі народилася трійня: троє дітей та мама почуваються добре.'))

def test_missing_community():
    row=art('Працівники селищної військової адміністрації та селищної ради підготували допомогу мешканцям громади.',source_name='Михайлівська громада')
    assert copy_issue(row,'Працівники селищної військової адміністрації підготували допомогу мешканцям громади.')=='MONITORING_COMMUNITY_NAME_MISSING_2410'
    assert not copy_issue(row,'У Михайлівській громаді підготували допомогу мешканцям громади.')

A=art('909 ударів по 59 населених пунктах Запорізької області.22 людини поранені внаслідок ворожих атак на Запоріжжя та Запорізький район.')
B=art('22 людини, серед них двоє дітей, поранені через атаки на Запоріжжя та областьУпродовж доби російські війська завдали 909 ударів по 59 населених пунктах Запорізької області. Поранення дістали 22 людини, зокрема двоє дітей. Загалом зафіксовано 196 повідомлень про пошкодження житла.')
D=art('Поранено 22 людини, зокрема двоє дітей: під російськими ударами були 59 міст та сіл Запорізької областіВпродовж 10 грудня під російськими обстрілами були 59 міст та сіл Запорізької області. Загалом по ним ворог завдав 909 ударів. 22 людини, зокрема двоє дітей, отримали поранення внаслідок ворожих атак.',when='2026-12-11T10:40:18+02:00')
@pytest.mark.parametrize('current,prior',[(B,A),(D,A),(D,B)])
def test_same_daily_bulletin(current,prior):
    assert aggregate_signature_2410(current)==aggregate_signature_2410(prior)
    assert regional_daily_relation(current,prior)=='DUPLICATE'
    assert source_same_event_without_update(current,prior)

def test_changed_counts_and_date():
    changed=art(A['raw_text'].replace('22 людини','23 людини'))
    assert regional_daily_relation(changed,A)!='DUPLICATE'
    assert not source_same_event_without_update(changed,A)
    tomorrow=art(A['raw_text'],when='2026-12-12T07:00:00+02:00',source_id=2)
    from telegram_autopilot.v2.event_dedupe_guard import event_fingerprint_same_event
    assert not event_fingerprint_same_event(tomorrow,A,monitoring_profile=True)[0]
    assert regional_daily_relation(tomorrow,A)!='DUPLICATE'
    assert not source_same_event_without_update(tomorrow,A)
    fatal=art(A['raw_text']+' Загинули 2 людини.')
    assert regional_daily_relation(fatal,A)=='UPDATE'

@pytest.mark.parametrize('err,code', [('ERROR: Sign in to confirm you’re not a bot','ACCESS_RESTRICTED'),('Requested format is not available','FORMAT_UNAVAILABLE'),('HTTP Error 429','RATE_LIMIT'),('HTTP Error 403','HTTP_403'),('unknown with secret token','PROCESS_FAILED')])
def test_media_diagnostics(err,code):assert classify_player_error(err)=='MEDIA_ENGINE_'+code

def test_scoped_body_h1_sibling():
    url='https://example.org/story';title='Exact story about an advertising film';player='https://www.youtube.com/watch?v=0XRUHWj8f5M';embed='https://www.youtube.com/embed/0XRUHWj8f5M'
    body='The article reports the original advertising film and describes its creative narrative in detail. '*3
    content=f'<html><head><link rel="canonical" href="{url}"></head><body><div class="story"><h1>{title}</h1><div class="article-body"><p>{body}</p><iframe src="{embed}"></iframe></div></div><aside><iframe src="https://www.youtube.com/embed/ABCDEFGHIJK"></iframe></aside></body></html>'
    assert discover_in_html(content,url,title)==(player,'FOUND')
    assert not discover_in_html(content.replace('rel="canonical"','rel="alternate"'),url,title)[0]
    assert not discover_in_html(content.replace('</div></div><aside>','</div></div><div class="article-body"><p>'+body+'</p></div><aside>'),url,title)[0]
