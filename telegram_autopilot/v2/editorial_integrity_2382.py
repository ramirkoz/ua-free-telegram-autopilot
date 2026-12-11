"""Source-owned editorial completeness, before paid writing and at final delivery.
No general minimum length, new provider calls, data changes or inferred facts.
"""
from __future__ import annotations
import re
from .compilation_2375 import field
from .regional_integrity_2378 import distinct_event_reason
from .editorial_integrity_2377 import _stamp
from .numeric_schedule_2313 import restore_joined_schedule_rows


def _clean(s):
    s = re.sub(r'https?://\S+|(?:t\.me/|www\.)\S+', ' ', str(s or ''))
    s = re.sub(r'(?<=[а-яіїєґ])(?=Ми\s+в\s*📲)', ' ', s)
    s = re.split(r'(?iu)\bми\s+в\s*📲|(?:5️⃣\s*)?\bпідписатись\b|\bнадіслати новину\b', s, maxsplit=1)[0]
    s = re.sub(r'5️⃣\s*$', '', s)
    return ' '.join(s.strip(' .!?…💔🚧⚡️❗🔴😡').split())

# Narrow patterns derived from live captions. A specific location, action or
# outcome is not rejected just because the original is a single sentence.
_EMPTY = re.compile(r'(?iu)^(?:у\s+)?(?:будинок\s+(?:в|у)\s+центрі\s+міста|(?:в|у)\s+центрі\s+міста\s*[-–—:]?\s*будинок|наслідки\s+(?:ворожих\s+)?ударів\s+по\s+іншому\s+району\s+міста|у\s+(?:ще\s+)?(?:іншому|одному)\s+районі\s+(?:запоріжжя|міста)\s+зафіксували\s+наслідки\s+(?:ворожих\s+)?ударів|(?:у\s+[^.!?]{1,70}\s+)?повідомили\s+про\s+наслідки\s+(?:ворожого\s+)?(?:удару|атаки)|(?:також\s+)?постражда(?:в|ли|ло)\s+приватний\s+сектор\s+і\s+(?:тц|торговий\s+центр)(?:,\s*повідомляє\s+рада\s+оборони\s+області)?)$')
_EMPTY_COMMENT = re.compile(r'(?iu)^(?:про\s+наслідки\s+[^.!?]{1,170}\s*[-–—]\s*у\s+коментарі\s+[^.!?]{1,100}|[^.!?]{1,100}\s+прокоментував(?:ла|ли)?\s+наслідки\s+[^.!?]{1,150})$')


def regional_source_reason(row):
    s = _clean(field(row, 'raw_text') or field(row, 'title'))
    s = re.sub(r'^[^\w]+|[^\w]+$', '', s)
    if _EMPTY.fullmatch(s) or _EMPTY_COMMENT.fullmatch(s):
        return 'MONITORING_CONTEXTLESS_CAPTION_2382'
    return ''

# Strict numbered electricity tables. Preserve original group/range identity.
_GROUP = re.compile(r'(?<![\d.])([1-6]\.[12])\s*[:：]\s*')
_CLOCK = r'(?:[01]\d|2[0-3]):[0-5]\d|24:00'
_RANGE = re.compile(r'(' + _CLOCK + r')\s*(?:[-–—]|до)\s*(' + _CLOCK + r')', re.I)
_POWER = re.compile(r'(?iu)(?:графік\w*[^.!?\n]{0,90}(?:відключен\w*|світл\w*|електро\w*|обленерго)|\bГПВ(?=\b|[1-6]\.[12]\s*:))')
_DATE = re.compile(r'(?iu)\b\d{1,2}\s+(?:січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)\b')
_UPDATE = re.compile(r'(?iu)чергове\s+оновлення\s+графік\w*\s+відключення\s+світла\s+по\s+запоріжжю\s+на\s+сьогодні[!:.\s]*')
_ALL = {f'{i}.{j}' for i in range(1,7) for j in (1,2)}


def _rows(s):
    # Remove only an exact terminal Telegram subscribe signature. Never strip
    # arbitrary text after a schedule: it may be an exception or extra group.
    s = re.sub(r'(?iu)\s*(?:[0-9]\ufe0f?\u20e3\s*)?https?://t\.me/[^\s]+\s+Підписатись\s*$', '', s)
    s = restore_joined_schedule_rows(s).strip()
    matches = list(_GROUP.finditer(s))
    out = {}
    for i, m in enumerate(matches):
        tail = s[m.end():matches[i+1].start() if i+1<len(matches) else len(s)].strip()
        pieces = [p.strip() for p in tail.split(',')]
        ranges = [ _RANGE.fullmatch(p) for p in pieces ]
        if m[1] in out or not ranges or not all(ranges):
            return {}
        out[m[1]] = tuple((r[1],r[2]) for r in ranges)
    return out


def relative_table_2386(row):
    # Only a complete last revision explicitly labelled today, source timestamp
    # anchored in Kyiv. Earlier teaser about tomorrow is not the current table.
    from zoneinfo import ZoneInfo
    raw=field(row,'raw_text')
    matches=list(re.finditer(r'(?iu)оновлено\s+графік(?:и)?(?:\s+погодинних\s+відключень)?\s+на\s+сьогодні(?:\s*,\s*[-–—]\s*обленерго)?\s*:?',raw))
    ts=_stamp(row)
    if len(matches)!=1 or not ts or not _POWER.search(raw):return '',{}
    rows=_rows(raw[matches[0].end():])
    if set(rows)!=_ALL:return '',{}
    # Explicit power context is required; geography is never inferred. A
    # source may be a local power operator without naming the city in body.
    if not _POWER.search(raw[:matches[0].end()]):return '',{}
    from .regional_daily_event_231 import _MONTHS
    d=ts.astimezone(ZoneInfo('Europe/Kyiv'))
    month=next(m for m,n in _MONTHS.items() if n==d.month)
    return f'{d.day} {month}',rows


def operational_power_table_signal(row):
    """Explicit numbered power-outage table, even when Telegram joined its rows."""
    raw=field(row,'raw_text')
    return bool(_POWER.search(raw) and len(set(_GROUP.findall(restore_joined_schedule_rows(raw)))) >= 3)


def table_contract(row):
    relative=relative_table_2386(row)
    if relative[1]:return relative
    raw = field(row, 'raw_text')
    if not _POWER.search(raw) or len(set(_GROUP.findall(restore_joined_schedule_rows(raw)))) < 3:
        return '', {}
    dates = set(d.casefold() for d in _DATE.findall(raw))
    if len(dates) != 1:
        return '', {}
    day = next(iter(dates))
    # One explicitly later revision in a merged Telegram source. Accept only
    # its complete 12-row table and only when "today" is source-date anchored.
    updates = list(_UPDATE.finditer(raw))
    if len(updates) == 1:
        ts = _stamp(row)
        from zoneinfo import ZoneInfo
        from .regional_daily_event_231 import _MONTHS
        d, month = day.split()
        if not ts or (ts.astimezone(ZoneInfo('Europe/Kyiv')).day, ts.astimezone(ZoneInfo('Europe/Kyiv')).month) != (int(d), _MONTHS[month]):
            return day, {}
        rows = _rows(raw[updates[0].end():])
        return day, rows if set(rows)==_ALL else {}
    if updates:
        return day, {}
    return day, _rows(raw)


def exact_table(row):
    day, rows = table_contract(row)
    if not rows:
        return ''
    # Only claim location when attested in source. No inference from channel.
    raw = field(row,'raw_text')
    if not (relative_table_2386(row)[1] or re.search(r'(?iu)(?:графік\w*[^.!?\n]{0,80}(?:світл\w*|електро\w*)|\bГПВ(?=\b|[1-6]\.[12]\s*:))',raw)) or re.search(r'(?iu)\b(?:попередн\w*|орієнтовн\w*|скасован\w*|не\s+буде|можлив\w*|водопостачан\w*|газопостачан\w*)\b',raw):
        return ''
    place = ' у Запорізькій області' if re.search(r'(?iu)запорізьк\w*\s+област\w*',raw) else ' у Запоріжжі' if re.search(r'(?iu)\bзапоріжж\w*',raw) else ''
    return f'Графік відключення світла{place} на {day}.\n\n' + '\n'.join(f'{g}: '+', '.join(f'{a} – {b}' for a,b in times) for g,times in rows.items())


def exact_schedule_tail(row, text):
    day, rows = table_contract(row)
    return bool(day and rows and day in text.casefold() and _rows(text)==rows)


def schedule_issue(row, text):
    day, rows = table_contract(row)
    raw = field(row,'raw_text')
    if not day and not (_POWER.search(raw) and len(set(_GROUP.findall(restore_joined_schedule_rows(raw)))) >= 3):
        return ''
    if relative_table_2386(row)[1] and not (rows and _rows(text)==rows and day in text.casefold()):
        return 'MONITORING_FULL_UPDATED_SCHEDULE_REQUIRED_2386: збережи всі 12 підчерг та дату останнього оновлення'
    # A concise pointer is permitted if a complete table cannot be safely
    # represented. No partial hours or queue claims, and the footer is required.
    if not _GROUP.search(text) and not re.search(r'(?<!\d)[1-6]\.[12](?!\d)',text) and not re.search(r'(?<!\d)\d{1,2}[:.]\d{2}(?!\d)',text):
        if re.search(r'(?iu)повн\w*\s+графік\w*[^.!?]{0,70}(?:першоджерел\w*|джерел\w*|посилан\w*)',text) and (field(row,'canonical_source_url') or field(row,'source_url')).startswith(('http://','https://')):
            return ''
    if rows and _rows(text)==rows and day in text.casefold():
        return ''
    return 'MONITORING_SCHEDULE_INCOMPLETE_2382: повна остання підтверджена таблиця або лише повідомлення про графік із посиланням на першоджерело; не публікуй вибіркові черги/години'


# A second study introduced solely by a methodology sentence is an unfinished
# editorial tail even when a different study has a valid result earlier.
_METHOD_TAIL = re.compile(r'(?iu)^(?:інше|друге|ще\s+одне|окреме|наступне)(?:,?\s+[^.!?]{0,35})?\s+дослідження\s+(?:почал\w*|охопил\w*|тривал\w*|включал\w*|залучил\w*|спостерігал\w*)[^.!?]*[.!?]?$')
_RESULT = re.compile(r'(?iu)\b(?:виявил\w*|показал\w*|засвідчил\w*|встановил\w*|зросл\w*|знизил\w*|підтвердил\w*|пов[’ʼ\']язал\w*|не\s+вплинул\w*)\b')


def copy_issues(role, row, text):
    out=[]
    if role=='regional':
        if _EMPTY.fullmatch(re.sub(r'^[^\w]+|[^\w]+$', '', _clean(text))) or _EMPTY_COMMENT.fullmatch(_clean(text)):
            out.append('MONITORING_CONTEXTLESS_COPY_2382: конкретна підтверджена подія, не підпис до медіа')
        if issue:=schedule_issue(row,text): out.append(issue)
    if role in ('science','creative'):
        tail=re.split(r'(?<=[.!?])\s+',str(text).strip())[-1]
        if _METHOD_TAIL.fullmatch(tail) and not _RESULT.search(tail):
            out.append('EDITORIAL_SECOND_STUDY_NO_RESULT_2382: додай підтверджений результат або прибери опис другої методики')
    if role=='creative' and re.search(r'(?iu)\bколекці\w*',text) and len(set(re.findall(r'\$\s*\d+(?:\.\d+)?',text)))>=4:
        out.append('CREATIVE_PRICE_CATALOG_COPY_2382: залиш головну творчу ідею та лише ціни, істотні для історії, не перелік товарів')
    return tuple(out)


# Exact high-precision same-event cases. Never equate arbitrary incident counts.
# A second count-only dispatch must be the same city/short interval, explicitly
# an attack, equal injury and child counts, and carry no additional fact.
_NUM = r'(?:\d{1,3}|троє|четверо|двоє|п[’ʼ\']ятеро)'
_NUMS={'двоє':2,'троє':3,'четверо':4,"п’ятеро":5,"п'ятеро":5,'пʼятеро':5}
_INJ = re.compile(r'(?iu)(?:\b(?:травмованих|травмувалися|поранених|поранені|постраждали)\s+(?:вже\s+)?('+_NUM+r')\b|\b('+_NUM+r')\s+(?:травмованих|поранених|поранені|постраждалих)\b)')
_CHILD = re.compile(r'(?iu)\b('+_NUM+r')\s+дітей\b')
_ATTACK = re.compile(r'(?iu)\b(?:атак\w*|удар\w*|обстріл\w*)\b')
_ALLOWED = re.compile(r'(?iu)^(?:у|в|на|по|через|після|внаслідок|запоріжж\w*|ворож\w*|російськ\w*|атак\w*|удар\w*|обстріл\w*|вже|люд\w*|серед|них|тих|хто|дістав|поран\w*|травм\w*|постраждал\w*|дітей|двоє|троє|четверо|п[’ʼ\']ятеро|ще|фото|нові|наслідк\w*|прильот\w*|публікують|\d+)$')

def _count(m):
    if not m:return None
    s=next(x for x in m.groups() if x is not None).casefold()
    return int(s) if s.isdigit() else _NUMS.get(s)


def _count_only(row):
    raw=field(row,'raw_text')
    text=re.sub(r'https?://\S+',' ',raw)
    text=re.split(r'(?iu)надіслати новину|підписатись',text,maxsplit=1)[0]
    text=re.sub(r'(?<=[а-яіїєґ])(?=[А-ЯІЇЄҐ])',' ',text)
    if not (_ATTACK.search(text) and re.search(r'(?iu)запоріжж',text)):return None
    inj,child=_count(_INJ.search(text)),_count(_CHILD.search(text))
    if inj is None or child is None:return None
    if any(not _ALLOWED.fullmatch(w) for w in re.findall(r'[\w’ʼ\']+',text)):return None
    return inj,child


def same_update(current,prior):
    if field(current,'channel_id')!='3' or field(prior,'channel_id')!='3' or distinct_event_reason(current,prior):return False
    a,b=_stamp(current),_stamp(prior)
    if not a or not b or not 0<=(a-b).total_seconds()<=1800:return False
    x,y=_count_only(current),_count_only(prior)
    return x is not None and x==y


def recent_update_duplicate(store,channel_id,article_id,article):
    from .editorial_integrity_2384 import aggregate_signature, same_aggregate
    if int(channel_id)!=3 or (_count_only(article) is None and aggregate_signature(article) is None):return None
    with store.connect() as con:
        rows=con.execute('''SELECT a.* FROM articles a WHERE a.channel_id=? AND a.id<>? AND a.stage='PUBLISHED' AND a.decision='PUBLISH'
          AND datetime(a.published_at)>=datetime('now','-2 hours')
          AND (EXISTS(SELECT 1 FROM publication_delivery_journal j WHERE j.article_id=a.id AND j.channel_id=a.channel_id AND j.state='COMMITTED')
          OR EXISTS(SELECT 1 FROM delivery_receipt_archive j WHERE j.article_id=a.id AND j.channel_id=a.channel_id AND j.state='COMMITTED')) ORDER BY datetime(a.published_at) DESC LIMIT 100''',(channel_id,article_id)).fetchall()
    for prior in rows:
        if same_update(article,prior) or same_aggregate(article,prior):return int(prior['id'])
    return None
