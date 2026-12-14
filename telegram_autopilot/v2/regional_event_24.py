"""High precision event normalization for civic recognition reports.
No matching of distinct dates or bare topic words. A later receipt/presentation,
recipient, award or other substantive detail is an update, not a duplicate.
"""
from __future__ import annotations
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from .editorial_core_24 import field

_CITY = re.compile(r'(?iu)\b(запоріжж\w*|мелітопол\w*|бердянськ\w*|енергодар\w*|оріхов\w*|оріхів\w*|гуляйпол\w*|токмак\w*|полог\w*)\b')
_AWARD = re.compile(r'(?iu)\bміст[оауі][\s\-–—]+геро[йяюєм]\w*\b')
_ACTION = re.compile(r'(?iu)\b(?:присво\w*|нада\w*|удосто\w*)\b')
_EVENT = re.compile(r'(?iu)\b(?:отрим\w*|вручи\w*|переда\w*|підпис\w*|указ\w*|церемоні\w*|відбу\w*)\b')

def _day(row):
    try:
        dt=datetime.fromisoformat(str(field(row,'source_published_at')).replace('Z','+00:00'))
        return dt.astimezone(ZoneInfo('Europe/Kyiv')).date() if dt.tzinfo else None
    except (ValueError,TypeError): return None

def _text(row):
    return re.sub(r'https?://\S+|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]', ' ', str(field(row,'raw_text')))

def _key(row):
    text=_text(row)
    match=_CITY.search(text)
    day=_day(row)
    if not (day and match and _AWARD.search(text) and _ACTION.search(text)):return None
    return (match[0].casefold()[:6],day)

def same_recognition(current,prior):
    a,b=_key(current),_key(prior)
    if not a or a!=b:return False
    text=re.sub(r'(?iu)\s*(?:[0-9]\s*\u20e3)?\s*Підписатись\s*$', '', _text(current))
    # Restrict suppression to a plain announcement plus ceremonial rhetoric.
    # Anything with another action, date/number, named recipient or extra
    # substantive detail must go through the ordinary update/brief path.
    if _EVENT.search(text) or re.search(r'\b\d+\b',text):return False
    head=re.search(r'(?iu)(?:звання\s*[«"“]?міст[оауі][\s\-–—]+геро[йяюєм]\w*(?:\s+України)?[»"”]?|міст[оауі][\s\-–—]+геро[йяюєм]\w*\s+України)',text)
    if not head:return False
    tail=text[head.end():].strip(' .!,:;–—-')
    tail=re.sub(r'(?iu)\bпідписатись\b','',tail).strip(' .!,:;–—-')
    return not tail or bool(re.fullmatch(r'(?isu)(?:Це звання\s*[-–—:]?\s*визнання\s+[^.!?]{0,260}[.!?]?\s*)?(?:(?:запоріжж\w*|мелітопол\w*|бердянськ\w*|енергодар\w*|оріхів\w*|гуляйпол\w*|токмак\w*|полог\w*)\s*[-–—:]\s*місто сильних людей\s*)?',tail))


_DISTRICT = re.compile(r'(?iu)\b(Дніпровськ\w*|Олександрівськ\w*|Вознесенівськ\w*|Комунарськ\w*|Хортицьк\w*|Шевченківськ\w*|Заводськ\w*)\s+район\w*')
_SPORT = re.compile(r'(?iu)\b(?:спорткомплекс\w*|спортивн\w*\s+комплекс\w*)\b')
_ROOF = re.compile(r'(?iu)\bдах\w*\b')
_DEBRIS = re.compile(r'(?iu)\b(?:уламк\w*|уламок|реактив\w*|безпілотник\w*|дрон\w*)\b')
# A repeat cannot remove a genuinely new outcome or another named facility.
_UPDATE = re.compile(r'(?iu)\b(?:загину\w*|поранен\w*|госпіталіз\w*|врятува\w*|евакую\w*|ліквідова\w*|загаси\w*|погаси\w*|зруйновано|обвал\w*|розсліду\w*|віднов\w*|ремонт\w*|вулиц\w*|проспект\w*|імені|адрес\w*|площею|кв\.?\s*м|інший|іншого|іншому|повторно|знову)\b')

def same_sportcomplex_roof_repeat_2422(current,prior):
    # Narrow observed event family; only a short repeated report, never a
    # new casualty, new address or additional result. Use published facts, not
    # an unaccepted candidate. Source date must be the same Kyiv calendar day.
    if str(field(prior,'stage'))!='PUBLISHED' or not _day(current) or _day(current)!=_day(prior):return False
    try:
        x,y=(datetime.fromisoformat(str(field(row,'source_published_at')).replace('Z','+00:00')) for row in (current,prior))
        if not x.tzinfo or not y.tzinfo or abs((x-y).total_seconds())>2700:return False
    except (ValueError,TypeError):return False
    a=' '.join((str(field(current,'title')),_text(current)))
    b=' '.join((str(field(prior,'title')),_text(prior),str(field(prior,'final_text'))))
    ma,mb=_DISTRICT.search(a),_DISTRICT.search(b)
    if not (ma and mb and ma[1].casefold()[:5]==mb[1].casefold()[:5]):return False
    if not all(p.search(t) for t in (a,b) for p in (_SPORT,_ROOF,_DEBRIS)):return False
    if not all(re.search(r'(?iu)\bзапоріжж\w*',t) for t in (a,b)):return False
    # Do not merge distinct times/locations or newly confirmed facts.
    if _UPDATE.search(a) or re.search(r'\b\d+\b',a) or len(_text(current))>550:return False
    if re.search(r'(?iu)\b(?:пожеж\w*|займан\w*|загор\w*)\b',a) and not re.search(r'(?iu)\b(?:пожеж\w*|займан\w*|загор\w*)\b',b):return False
    if re.search(r'(?iu)\b(?:постраждал\w*|травмован\w*)\b',a) and not re.search(r'(?iu)\b(?:постраждал\w*\s+немає|без\s+постраждал\w*|інформаці\w*\s+про\s+травмован\w*\s+не\s+надходил\w*)\b',a):return False
    return True
