"""Editorial lessons distilled from three 20-post owner reviews. No extra model calls."""
import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from .editorial_core_24 import field
from .regional_context_2410 import verified_community

SELECT = {
    'science': 'Відсій довідки, давні роботи без нового результату, курйози й анонси без змісту. Що відкрили, виміряли чи випробували?',
    'creative': 'Відсій ігрові інструкції. Знайди задум для широкої аудиторії.',
    'regional': 'Відсій протокол зустрічі без рішення, практики чи користі. Підпис громади ≠ місце. Незвичайні біографічні твердження без незалежного підтвердження опусти. Не об’єднуй схожі атаки.',
}
WRITE = {
    'science': 'Результат перед методом, механізм перед інвестиціями. Поясни термін простими словами. Відрізняй точність від частоти, доступ від використання, випробування від прогнозу. Зіставляй однакові величини.',
    'creative': 'Покажи дію або парадокс перед брендом. Замість «особливість дизайну» — що можна зробити з предметом. Для простого образу досить 1–2 речень.',
    'regional': 'Почни з наслідку для людей. Відділи задум від початку робіт. Громада у підписі чи реєстрі — автор повідомлення, місце потребує окремого доказу. Уникай протоколу й подяк. Не повторюй сумнівні посади чи вік.',
}
REVIEW = {
    'science': 'Перевір одиниці, назви видів, межі висновку і свіжість приводу.',
    'creative': 'Лиши сильну наочну деталь. Прибери каталог, інструкцію, домисли про зображення.',
    'regional': 'Звір місце окремо від автора, статус робіт та час послуги. Не додавай місцеві втрати до обласних.',
}
CLEAN = 'Прибери кальки, повтор висновку й фрази про відсутні другорядні подробиці. Збережи суттєві застереження.'

_HOT = re.compile(r'(?:гаряч|телефонн)\w*[»"”]?\s+(?:телефонн\w*\s+)?ліні\w*', re.I)
_DATE = re.compile(r'\b(\d{1,2})[./](\d{1,2})[./](20\d\d)\b')
_RANGE = re.compile(r'\b(\d{1,2}):(\d\d)\s*(?:до|[-–—])\s*(\d{1,2}):(\d\d)\b')
_SIGN = re.compile(r'\s[-–—]\s+([а-яіїєґ’\x27-]+(?:ська|зька|цька))\s+(?:територіальна\s+)?громада[.\s]*$', re.I)
_ODD = re.compile(r'\b(?:[взу]|у віці)\s+1[0-7]\s+років\b[^.!?]{0,44}\b(?:очол\w+|керував\w*|керувала|директор\w*|начальник\w*)\s+(?:міськ\w+\s+)?(?:відділ|департамент|управлін|архітектурн|міністерств)', re.I)
_GAME = re.compile(r'\b(?:відеогр\w*|ігров\w+|fortnite|gta|video games?|gameplay|gaming|grand theft auto)\b', re.I)
_TOTAL = re.compile(r'\b(\d+)\s+удар\w*\s+по\s+(\d+)\s+населен\w+\s+пункт\w+', re.I)


def window(raw, now=None):
    """A single explicit hotline announcement. Never guess dates or overnight intervals."""
    if not _HOT.search(raw) or not re.search(r'відбудеться|можна буде|проведуть|заплановано', raw, re.I):
        return ''
    dates, times = _DATE.findall(raw), _RANGE.findall(raw)
    if len(dates) != 1 or len(times) != 1:
        return ''
    zone = ZoneInfo('Europe/Kyiv')
    try:
        d,m,y = map(int, dates[0])
        h,i,j,k = map(int, times[0])
        start = datetime(y,m,d,h,i,tzinfo=zone)
        end = start.replace(hour=j,minute=k)
    except ValueError:
        return ''
    if end <= start:
        return ''
    local = (now or datetime.now(zone)).astimezone(zone)
    return 'майбутня' if local < start else 'чинна' if local < end else 'завершена'


def advice(role, article):
    if role != 'regional':
        return ''
    state = window(str(field(article,'raw_text')))
    return (' Лінія за розкладом (Київ) — '+state+'. Назви точні дату й години, без припущень про фактичний початок.') if state else ''


def issue(role, article, text='', now=None):
    if not role:
        return ''
    if re.search(r'\b(?:авіатаксик\w*|клуб розширення)\b', text, re.I):
        return 'COPY2427_CALQUE'
    if role == 'creative' and re.search(r'подробиць про [^.]{1,80} немає|як саме [^.]{1,90}у джерелі не пояснюють', text, re.I):
        return 'COPY2427_MISSING_DETAIL_PADDING'
    if role != 'regional':
        return ''
    raw = str(field(article,'raw_text'))
    state = window(raw, now)
    if state == 'завершена':
        return 'COPY2427_EXPIRED_HOTLINE'
    if not text:
        return ''
    if state and re.search(r'була запланована|могли звернутися|відбулася|завершилася', text, re.I):
        return 'COPY2427_HOTLINE_TENSE'
    if _ODD.search(text):
        return 'COPY2427_VERIFY_UNUSUAL_APPOINTMENT'
    body = re.sub(r'https?://\S+', '', raw)
    signature = _SIGN.search(body)
    name = signature[1] if signature else verified_community(article)
    if name:
        place = re.compile(r'\b[ву]\s+'+re.escape(name[:-1])+r'ій\s+(?:територіальній\s+)?громаді\b', re.I)
        if place.search(text) and not place.search(body):
            return 'COPY2427_COMMUNITY_IS_SOURCE_ONLY'
    return ''


def update_hint(store, channel, article, source):
    match = _TOTAL.search(source)
    if not match or not re.search(r'Запорізьк\w+\s+област',source,re.I) or not callable(getattr(store,'connect',None)):
        return ''
    try:
        with store.connect() as con:
            rows = con.execute("""SELECT final_text FROM articles WHERE channel_id=? AND stage='PUBLISHED'
                AND datetime(published_at) BETWEEN datetime('now','-90 minutes') AND datetime('now')
                ORDER BY datetime(published_at) DESC LIMIT 12""",(channel.id,)).fetchall()
    except (sqlite3.Error, AttributeError, TypeError):
        return ''
    for row in rows:
        prior = str(row[0])
        old = _TOTAL.search(prior)
        if old and re.search(r'Запорізьк\w+\s+област',prior,re.I) and old.groups() == match.groups() and not re.search(r'діт|дитин',prior,re.I) and re.search(r'діт|дитин',source,re.I):
            return ' Схожий підсумок уже виходив. Перевір уточнення про дітей, винеси його вперед з місцем і періодом. Не повторюй перелік ударів, не сумуй втрати, не стверджуй тотожності подій.'
    return ''


def balance(con, channel_id, rows):
    if len(rows) < 2:
        return rows
    recent = con.execute("""SELECT final_text FROM articles WHERE channel_id=? AND stage='PUBLISHED'
        ORDER BY published_at DESC,id DESC LIMIT 2""",(channel_id,)).fetchall()
    if len(recent) == 2 and all(_GAME.search(str(r[0])) for r in recent):
        # At most three positions of soft penalty within the eligible retry lane.
        def weight(pair):
            i, row = pair
            return i + 3.5 * bool(_GAME.search(str(row['rank_title'])+' '+str(row['rank_body'])[:300]))
        return [row for _,row in sorted(enumerate(rows),key=weight)]
    return rows
