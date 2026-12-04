"""2.3.80: deterministic output integrity and conservative delivered-fact identity.
Only source-owned event dates and already COMMITTED copy are anchors. No new AI,
replay, inferred identity, or publication entitlement.
"""
from __future__ import annotations
import re
from datetime import timedelta
from zoneinfo import ZoneInfo
from .compilation_2375 import field
from .editorial_integrity_2377 import _stamp
from .regional_daily_event_231 import _DATE, _MONTHS

_PLACEHOLDER = re.compile(r'(?iu)\[(?:\s*)(?:факт\s+відсутн\w*\s+у\s+джерелі|(?:дані|інформаці\w*|вік|ім[’ʼ\']я|дата|сума|адреса)\s+(?:відсутн\w*|невідом\w*|не\s+вказан\w*)|встав(?:ити|те)\s+[^\]\n]{1,100}|уточнити\s+[^\]\n]{1,100}|fact\s+(?:missing|not\s+in\s+source)|insert\s+(?:name|date|age|amount|link))\s*\]')
# Only a terminal, wholly empty attribute sentence may be deleted automatically.
_EMPTY_ATTRIBUTE = re.compile(r'(?iu)(?:^|(?<=[.!?])\s+)(?:загиблому|загиблій|потерпілому|потерпілій|чоловікові|жінці|йому|їй)\s+було\s*[-–—:]?\s*'+_PLACEHOLDER.pattern.removeprefix('(?iu)')+r'\s*[.!?]?\s*$')

def placeholder_issue(text):
    return 'EDITORIAL_PLACEHOLDER_LEAK_2380: вилучи службову заглушку і непідтверджену фразу, не вигадуй факт' if _PLACEHOLDER.search(str(text or '')) else ''

def remove_empty_attribute_tail(text):
    s=str(text or '').strip()
    m=_EMPTY_ATTRIBUTE.search(s)
    if not m: return s
    rest=s[:m.start()].rstrip()
    # No stripping a sole sentence, quoted passage, or unclosed quotation.
    if not rest or rest[-1] not in '.!?' or rest.count('«')!=rest.count('»') or rest.count('"')%2: return s
    return rest

GUIDANCE = 'Не вставляй службові заглушки на кшталт [факт відсутній у джерелі], [вставити дату], [уточнити вік]. Якщо необов’язкового факту немає, опусти все відповідне речення. Реальну невизначеність, підтверджену джерелом, зберігай. Не вигадуй фактів.'

# Narrow, source-owned format vetoes; preserve completed events and useful
# official local instructions. A video is not automatically a news event.
def regional_reason(row):
    raw=field(row,'raw_text')
    main=re.split(r'(?iu)\bми\s+в\s*📲|\bдетальніше\s+читайте\s+за\s+посиланням',raw,maxsplit=1)[0]
    main=re.sub(r'https?://\S+',' ',main).strip()
    if re.fullmatch(r'(?iu)\W*перші\s+хвилини\s+після\s+(?:вчорашніх\s+)?(?:денних\s+і\s+вечірніх\s+)?(?:ворожих\s+)?обстрілів[.!?\s]*відео\s+патрульної\s+поліції[.!?\s]*',main):
        return 'MONITORING_VIDEO_CAPTION_WITHOUT_EVENT_2380'
    if (re.search(r'(?iu)^\W*якщо\s+дитина\s+веде\s+власні\s+трансляції',main)
            and re.search(r'(?iu)налаштуван\w*\s+приватності',main)
            and re.search(r'(?iu)кібербулінг',main)
            and not re.search(r'(?iu)запоріж|запоріз|мелітопол|бердян|енергодар|громад\w*|відкрили|відбув\w*|розпочал\w*|ухвалил\w*|запрош\w*|реєстраці\w*|\d{1,2}:\d{2}',main)):
        return 'MONITORING_GENERAL_ADVICE_NO_LOCAL_EVENT_2380'
    # 2.3.81 #125024: an old utility quote plus a complaint/hotline suggestion
    # is not a newly announced schedule, outage, decision or official instruction.
    if (re.search(r'(?iu)запоріжжяобленерго\s+заявляло',main)
            and re.search(r'(?iu)намагається\s+уникати\s+повторного\s+застосування\s+відключень',main)
            and re.search(r'(?iu)це\s+геть\s+не\s+смішно|ніхто\s+не\s+може\s*\(або\s+не\s+хоче\)',main)
            and not re.search(r'(?iu)\b(?:оновили|оприлюднили|затвердили|повідомили\s+сьогодні|підтвердили|аварі\w*|відновили|знеструмлено|графік\s+на|\d{1,2}:\d{2})\b',main)):
        return 'MONITORING_OLD_UTILITY_QUOTE_COMMENTARY_2381'
    return ''

# High precision lane for short fatality dispatches. It intentionally does not
# guess that every local casualty of the same age is the same person.
_LOCATION = re.compile(r'\b(?:У|В|у|в|по)\s+([А-ЯІЇЄҐ][а-яіїєґ’ʼ\'-]{3,}(?:ому|ьому|івці|івську|ові|ині|ані|ені|елі|іллі|улі|і|у))\b')
_AGE = re.compile(r'(?iu)\b(\d{1,3})\s*[-–]?річн\w*\s+(чоловік|жінк[аи]|дитин[аи])\b')
_FATAL = re.compile(r'(?iu)\bзагину(?:в|ла)\b')
_ATTACK = re.compile(r'(?iu)\b(?:удар\w*|атак\w*|вдарил\w*|обстріл\w*|бпла|дрон\w*)\b')
_UPDATE = re.compile(r'(?iu)\b(?:поран\w*|травм\w*|евакую\w*|вряту\w*|пошкодж\w*|зруйн\w*|знищ\w*|пожеж\w*|розсліду\w*|підозр\w*|ідентифіку\w*|встановил\w*|спрост\w*|виправ\w*|уточнен\w*|зросл\w*|вулиц\w*|вул\.|адрес\w*|ім[’ʼ\']я|прізвищ\w*)\b')
_ATTRIBUTION = re.compile(r'(?iu)\s*про\s+це\s+повідомил\w*\s+[^.!?]{1,80}[.!?]?\s*$')

def _day(row, text):
    stamp=_stamp(row)
    if not stamp: return None
    stamp=stamp.astimezone(ZoneInfo('Europe/Kyiv'))
    dates={(int(d),_MONTHS[m.casefold()]) for d,m in _DATE.findall(text)}
    if len(dates)==1:
        d,m=next(iter(dates))
        try:
            result=stamp.date().replace(day=d,month=m)
            if result>stamp.date()+timedelta(days=1): result=result.replace(year=result.year-1)
            return result
        except ValueError: return None
    if not dates and re.search(r'(?iu)\b(?:вчора|учора|напередодні|за\s+минулу\s+добу)\b',text): return stamp.date()-timedelta(days=1)
    return None

def _signature(row):
    text=field(row,'final_text')
    raw=field(row,'raw_text')
    if not text or not raw or len(text)>350 or not (_FATAL.search(text) and _ATTACK.search(text)): return None
    # Keep extra facts out of this narrow positive-match lane. Dates may be
    # in an attributed closing sentence; use all original visible text for date.
    core=_ATTRIBUTION.sub('',text)
    if _UPDATE.search(core) or len(_FATAL.findall(core))!=1: return None
    ages=_AGE.findall(core); places=_LOCATION.findall(core)
    places={p.casefold() for p in places if not p.casefold().startswith('запорізьк')}
    if len(ages)!=1 or len(places)!=1:return None
    age,sex=ages[0]; place=next(iter(places))
    if (age,sex.casefold()) not in {(a,s.casefold()) for a,s in _AGE.findall(raw)} or not re.search(r'(?iu)\b'+re.escape(place)+r'\b',raw): return None
    # Only an explicit date in delivered text, or source-owned relative date.
    d=_day(row,raw[:1800])
    rendered_day=_day(row,text)
    if not d or (rendered_day and rendered_day!=d): return None
    return (place,age,sex.casefold(),d)

# Allowed words for a very short repeated death dispatch. Unknown names,
# different target details, extra circumstances and claims are kept eligible.
_CORE_WORD=re.compile(r'(?iu)^(?:у|в|по|через|внаслідок|від|на|за|і|та|й|увечері|ввечері|напередодні|вчора|учора|російськ\w*|ворож\w*|військ\w*|окупант\w*|запорізьк\w*|район\w*|удар\w*|атак\w*|вдарил\w*|обстріл\w*|бпла|дрон\w*|приватн\w*|домоволодін\w*|загину(?:в|ла)|річн\w*|чоловік|жінк[аи]|дитин[аи]|грудня|січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|\d+)$')

def same_delivered_fact(current,prior):
    if field(current,'channel_id')!='3' or field(prior,'channel_id')!='3': return False
    a,b=_signature(current),_signature(prior)
    if not a or a!=b:return False
    # All new words must be in the limited dispatch lexicon; no broad fuzzy
    # acceptance of new facts. A specific new address/name always escapes.
    core=_ATTRIBUTION.sub('',field(current,'final_text'))
    if any(not _CORE_WORD.fullmatch(w) and w.casefold()!=a[0] for w in re.findall(r'[\w’ʼ\']+',core)):
        return False
    # A new weapon explicitly incompatible with the prior source is a veto.
    arms=lambda t:{m.group().casefold() for m in re.finditer(r'(?iu)\b(?:ракет\w*|каб\w*|артилері\w*|міномет\w*)\b',t)}
    x,y=arms(field(current,'raw_text').split('.')[0]),arms(field(prior,'raw_text').split('.')[0])
    return not (x or y) or x==y

def recent_delivered_duplicate(store,channel_id,article_id,article,*,window_hours):
    if int(channel_id)!=3 or not _signature(article):return None
    with store.connect() as con:
        rows=con.execute('''SELECT a.id,a.channel_id,a.title,a.raw_text,a.final_text,a.source_published_at
            FROM articles a WHERE a.channel_id=? AND a.id<>? AND a.stage='PUBLISHED' AND a.decision='PUBLISH'
            AND datetime(a.published_at)>=datetime('now',?)
            AND (EXISTS(SELECT 1 FROM publication_delivery_journal j WHERE j.article_id=a.id AND j.channel_id=a.channel_id AND j.state='COMMITTED')
                 OR EXISTS(SELECT 1 FROM delivery_receipt_archive j WHERE j.article_id=a.id AND j.channel_id=a.channel_id AND j.state='COMMITTED'))
            ORDER BY datetime(a.published_at) DESC LIMIT 300''',(channel_id,article_id,f'-{max(1,int(window_hours))} hours')).fetchall()
    for prior in rows:
        if same_delivered_fact(article,prior):return int(prior['id'])
    return None
