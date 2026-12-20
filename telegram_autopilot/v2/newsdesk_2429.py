"""Owner 19 Dec: separate topic fit, available evidence, and copy.
Existing source, fact, media, and delivery guards remain authoritative.
"""
from __future__ import annotations
import re
import sqlite3
from .editorial_core_24 import field, clean_source

SELECT = {
    'science': ('Відхиляй рядові аматорські збірки, налаштування й кластери без виразного нового результату для широкого читача. '
                'Нові види тварин та дослідження взаємодопомоги мурах — доречні наукові теми. Не вимагай технологічного застосування.'),
    'creative': ('Шлюбні тенденції — так. Концепт без пояснення ідеї — thin_source.'),
    'regional': ('Тільки підтверджений підсумок, не анонс, запрошення чи онлайн-подія. Потрібен підтверджений зв’язок самої події із Запоріжжям або громадою області, а не лише місцевий канал-джерело. '
                 'Відхиляй закордонні події без цього зв’язку, протокольну участь у змаганнях без результату чи значення, оперативні оцінки загроз, '
                 'попередні непідтверджені повідомлення. Не повторюй повідомлення про ту саму подію, якщо нове лише джерело, фото або інше формулювання. '
                 'Нові підтверджені суттєві наслідки, інша місцевість або інша подія допустимі; не сумуй та не зливай різні інциденти.')
}
WRITE = ('Пиши для неспеціаліста: що сталося, чому цікаво. Поясни незнайомий вид чи об’єкт. '
         'Не розтягуй короткий SOURCE і не описуй відсутні подробиці.')
REVIEW = ('Розрізняй тему, джерело й текст: хороша тема не виправдовує порожній POST. '
          'Короткий точний POST допустимий; незрозумілий текст — fix. '
          'Без основного пояснення в SOURCE — reject за thin_source. Не плутай вибірку з кількістю країн.')

def needs_completion(article):
    """Try the existing exact-publisher path for short excerpts, even two sentences.
    This is a retrieval preference, not a minimum publication length.
    """
    title=str(field(article,'title')).strip()
    body=clean_source(str(field(article,'raw_text')),title).strip()
    if title and body.casefold().startswith(title.casefold()):
        body=body[len(title):].lstrip(' \n:–—-')
    return bool(body and len(body)<480 and not re.search(r'ПОВНИЙ ТЕКСТ ТОГО САМОГО ВИДАВЦЯ',body))

def unresolved_teaser_reason(article):
    """The owner's rejected copy case: no mechanism in this truncated intro."""
    title=str(field(article,'title')).casefold()
    raw=str(field(article,'raw_text')).strip()
    if ('desk tracker concept aims to make working alone feel more like a shared race' in title
            and needs_completion(article) and raw.endswith(('...', '…'))):
        return 'EDITORIAL_UNRESOLVED_DESK_TRACKER_TEASER_2429'
    return ''

_FOREIGN_LEAD=re.compile(r'(?iu)^\W*(?:[ув]\s+(?:франції|німеччині|італії|іспанії|польщі|сша|канаді|великій\s+британії|японії|китаї|індії))\b')
_LOCAL=re.compile(r'(?iu)\b(?:запоріж\w*|запорізьк\w*|енергодар\w*|мелітопол\w*|бердянськ\w*|дніпрорудн\w*|василів\w*|токмак\w*|полог\w*|гул\w*пол\w*|оріхів\w*|великобілозер\w*)\b')
_PARTICIPATION=re.compile(r'(?iu)\b(?:взял\w*\s+участь|долучил\w*|серед\s+учасників|учасників\s+першості)\b')
_SPORT=re.compile(r'(?iu)\b(?:першіст\w*|першост\w*|турнір\w*|змаган\w*|чемпіонат\w*)\b')
_RESULT=re.compile(r'(?iu)\b(?:перемогл\w*|здобул\w*|посіл\w*|виборол\w*|нагороджен\w*|рекорд\w*|медал\w*|перше\s+місце|результат\w*\s+\d)\b')
# Operational estimates, not completed event summaries; avoid general keyword
# suppression when the source has verified local consequences.
_LIVE_ESTIMATE=re.compile(r'(?iu)\b(?:за\s+сьогодні\s+вже|від\s+початку\s+дня\s+вже|за\s+цей\s+час\s+вже)\b')
_TARGET_ESTIMATE=re.compile(r'(?iu)\b(?:застосовано|застосували|зафіксовано)\b[^.!?]{0,90}\bцілей\b')
_OUTCOME=re.compile(r'(?iu)\b(?:поран\w*|загину\w*|пошкоджен\w*|пошкодил\w*|зруйнован\w*|евакуюва\w*|врятува\w*)\b')
_PRELIM=re.compile(r'(?iu)\b(?:попередньо|за\s+попередніми\s+даними)\b')
_CONFIRMED=re.compile(r'(?iu)\b(?:підтвердил\w*|уточнил\w*|ліквідувал\w*|завершил\w*|після\s+завершення)\b')

def source_issue(role,article):
    if role!='regional':return ''
    from .regional_context_2410 import source_text
    text=source_text(article) or str(field(article,'title')).strip()
    text=re.sub(r'(?<=[а-яіїєґ])(?=[А-ЯІЇЄҐ])',' ',text)
    if _FOREIGN_LEAD.search(text) and not _LOCAL.search(text):return 'MONITORING_NONLOCAL_EVENT_2429'
    if _PARTICIPATION.search(text) and _SPORT.search(text) and not _RESULT.search(text):
        # Only routine participation with explicit protocol boilerplate.
        if re.search(r'(?iu)\b(?:спілкуван\w*|обмін\w*\s+досвідом|бажаємо\s+нових|представили\s+громаду)\b',text):
            return 'MONITORING_ROUTINE_SPORT_PARTICIPATION_2429'
    if _LIVE_ESTIMATE.search(text) and _TARGET_ESTIMATE.search(text) and not _OUTCOME.search(text):
        return 'MONITORING_OPERATIONAL_ESTIMATE_2429'
    if _PRELIM.search(text) and len(text)<250 and re.search(r'(?iu)\b(?:атак\w*|удар\w*)\b',text) and not _CONFIRMED.search(text) and not _OUTCOME.search(text):
        # A short explicitly preliminary alert is not yet a settled summary.
        return 'MONITORING_PRELIMINARY_EVENT_2429'
    return ''

_PADDING=re.compile(r'(?iu)\b(?:джерело\s+не\s+(?:пояснює|розкриває|наводить|уточнює|вказує)|(?:у|в)\s+(?:короткому\s+)?описі\s+не\s+(?:пояснюють|вказано|розкрито)|(?:конкретне\s+місце\s+та\s+дата|точну\s+дату\s+(?:відкриття|події|повернення))[^.!?]{0,90}\sне\s+вказано)\b')
_DUP_PAREN=re.compile(r'(?iu)(\b\d+(?:[,.]\d+)?\s*°\s*[CFСФ])\s*\(\s*(?:близько\s+)?\1\s*\)')
def copy_issue(role,article,text):
    if role not in ('science','creative'):return ''
    body=str(field(article,'raw_text'))
    t=str(text or '')
    # Narrow meta-padding sentinel for thin material; preserve genuine
    # uncertainty on risk, cause, estimates, court status and research limits.
    if len(clean_source(body,str(field(article,'title'))))<800 and _PADDING.search(t):
        return 'COPY2429_THIN_SOURCE_META_PADDING'
    if _DUP_PAREN.search(t):return 'COPY2429_DUPLICATE_UNIT'
    return ''

def recent_context(store,channel,article):
    """Read-only bounded context for selector. Never evidence for new claims."""
    try:
        with store.connect() as con:
            rows=con.execute("""SELECT final_text FROM articles WHERE channel_id=? AND id<>?
                AND stage='PUBLISHED' AND datetime(published_at)>=datetime('now','-6 hours')
                ORDER BY datetime(published_at) DESC,id DESC LIMIT 12""",
                (channel.id,int(field(article,'id')))).fetchall()
        return [str(r[0])[:650] for r in rows if r[0]]
    except (sqlite3.Error,AttributeError,TypeError,ValueError):
        return []

def recoverable_source_veto(channel,article,reason):
    """Only the recoverable teaser format can reach the exact publisher fetch.
    All other admission vetoes stay irreversible; no AI runs before rechecking.
    """
    from urllib.parse import urlsplit
    if str(getattr(channel,'mode',''))!='editorial' or reason!='EDITORIAL_RSS_TEASER_2377' or not needs_completion(article):
        return False
    try:
        u=urlsplit(str(field(article,'canonical_source_url')))
        return bool(u.scheme=='https' and u.hostname and u.hostname not in ('t.me','telegram.me') and not u.username and not u.password and u.port in (None,443) and u.path not in ('','/'))
    except ValueError:return False
