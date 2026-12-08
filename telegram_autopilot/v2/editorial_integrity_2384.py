"""Owner calibration and narrow source-owned regional checks (2.3.84)."""
from __future__ import annotations
import re
from zoneinfo import ZoneInfo
from .compilation_2375 import field
from .editorial_integrity_2377 import _stamp

_TRANSACTION = re.compile(r"(?iu)\b(?:acquir\w*|buys?|bought|takes?|purchases?|sells?|sold|secures?|raises?|invests?|acquisition\s+of)\b[^.!?]{0,100}\b(?:minority\s+stake|majority\s+stake|(?:equity|ownership)\s+stake|stake\s+in|shares\s+in|funding\s+round|investment\s+in)\b|\b(?:придба\w*|купу\w*|купил\w*|прода\w*|інвесту\w*|залучи\w*)\s+[^.!?]{0,70}\b(?:частк\w*|акці\w*|інвестиці\w*)\b")
_INDEPENDENT = re.compile(r'(?iu)\b(?:world record|world.first|first.ever|unprecedented|employee.owned|worker.owned|employees? buy|workers? buy|рекорд\w*|вперше|працівник\w*\s+викуп\w*)\b')

def creative_reason(article):
    title = field(article, 'title')
    if _TRANSACTION.search(title) and not _INDEPENDENT.search(title):
        return 'CREATIVE_ROUTINE_EQUITY_TRANSACTION_2384'
    return ''

GUIDANCE = ('2.3.84: перший офіційний трейлер популярного фільму, серіалу або приквелу, '
            'нова прем’єра, важлива новина масової попкультури є самостійним допустимим '
            'культурним приводом. Не вимагай рекорду або технологічної новизни. '
            'REJECT звичайні придбання часток, корпоративні інвестиції та угоди, '
            'де сам факт угоди є єдиною новиною. Популярність бренду та його історія '
            'не роблять фінансову угоду цікавою. Не забороняй творчі проєкти, '
            'дизайн, ігрові досягнення та культурні прем’єри.')


def _body(text):
    text = re.split(r'(?iu)відео\s*:|(?:5️⃣\s*)?підписатись|ми\s+в\s*📲|надіслати новину|детальніше\s*:|©', str(text or ''), maxsplit=1)[0]
    text = re.sub(r'https?://\S+', ' ', text)
    return ' '.join(text.strip(' .!?…❤️‍🩹🚧💪🎅⚡️🛠❗').split())

_EMPTY = re.compile(r'(?iu)^(?:як\s+)?(?:у\s+)?(?:запоріжж[яі]|місті|громаді)\s+(?:день\s+святого\s+миколая\s+святкували|святкували\s+день\s+святого\s+миколая)|^(?:покинуті\s+напризволяще\s*:\s*)?волонтери\s+допомагають\s+тваринам\s*,?\s*від\s+яких\s+відмовилися\s+колишні\s+господарі$')
_POWER = re.compile(r'(?iu)\b(?:додатков\w*|планов\w*|ремонтн\w*)\b[^.!?]{0,100}\bвідключенн\w*\b|\bвідключенн\w*\b[^.!?]{0,100}\b(?:ремонтн\w*|адрес\w*)\b')
_ADDRESS = re.compile(r'(?iu)(?:\bвул(?:иц[яі]|\.)|\bпросп(?:ект|\.)|\bпров(?:улок|\.)|\bбул(?:ьвар|\.))\s+[а-яіїєґ][а-яіїєґ\-’\' ]{1,65}(?:,?\s+\d+[а-яіїєґ]?(?!\w))')
_TIME = re.compile(r'(?<!\d)\d{1,2}:[0-5]\d\s*(?:[-–—]|до)\s*\d{1,2}:[0-5]\d(?!\d)')
_GROUP = re.compile(r'(?<![\d.])[1-6]\.[12]\s*:')

def _specific(text):
    return bool(_ADDRESS.search(text) or (_GROUP.search(text) and _TIME.search(text)))

def regional_reason(article):
    raw = field(article,'raw_text') or field(article,'title')
    body = _body(raw)
    if _EMPTY.fullmatch(body):
        return 'MONITORING_CONTEXTLESS_SOURCE_2384'
    if _POWER.search(body) and re.search(r'(?iu)\bадрес\w*\b',body) and not _specific(body) and re.search(r'(?iu)детальніше\s*:\s*https?://',raw):
        return 'MONITORING_OUTAGE_ADDRESS_TEASER_2384'
    return ''


def copy_issues(role, article, text):
    if role != 'regional': return ()
    if _EMPTY.fullmatch(_body(text)):
        return ('MONITORING_CONTEXTLESS_COPY_2384: збережи конкретну підтверджену подію або відхили матеріал',)
    raw = field(article,'raw_text')
    if _POWER.search(raw) and _specific(raw) and not _specific(text):
        return ('MONITORING_OUTAGE_DETAILS_LOST_2384: збережи підтверджені адреси або графік',)
    return ()

# Same-day regional aggregate report. Require the same set of aggregate
# counters, strong lexical containment and no new numeric facts. Never match
# across dates or use casualty count alone as identity.
_TOTAL = re.compile(r'(?iu)(?<!\d)(\d{2,4})\s+(?:ворож\w*\s+)?(?:удар\w*|атак\w*|обстріл\w*)\s+по\s+(\d{1,3})\s+населен\w*\s+пункт\w*')
_AIR = re.compile(r'(?iu)\b(\d+)\s+авіаудар\w*')
_DRONE = re.compile(r'(?iu)\b(\d+)\s+(?:різних\s+)?(?:бпла|безпілотник\w*)')
_ART = re.compile(r'(?iu)\b(\d+)\s+артилерійськ\w*\s+удар\w*')

def aggregate_signature(row):
    if field(row,'channel_id') != '3': return None
    body = _body(field(row,'raw_text'))
    if not re.search(r'(?iu)запорізьк\w*\s+област\w*',body): return None
    matches = [_TOTAL.search(body), _AIR.search(body), _DRONE.search(body), _ART.search(body)]
    if not all(matches): return None
    return tuple(int(x) for m in matches for x in m.groups())

def same_aggregate(current, prior):
    sig = aggregate_signature(current)
    if not sig or sig != aggregate_signature(prior): return False
    a,b = _stamp(current),_stamp(prior)
    if not a or not b or abs((a-b).total_seconds())>14400: return False
    kyiv=ZoneInfo('Europe/Kyiv')
    if a.astimezone(kyiv).date()!=b.astimezone(kyiv).date(): return False
    x,y=(_body(field(r,'raw_text')).casefold() for r in (current,prior))
    if not set(re.findall(r'\d+',x)) <= set(re.findall(r'\d+',y)): return False
    def words(s):return set(re.findall(r'[а-яіїєґ]+',s))
    wx,wy=words(x),words(y)
    # Match only minor inflections or this source's routine wording variation.
    # A genuinely new nonnumeric detail must remain eligible.
    prior_stems={w[:5] for w in wy if len(w)>=5}
    novel={w for w in wx-wy if w not in {'різних'} and (len(w)<5 or w[:5] not in prior_stems)}
    return bool(wx and len(wx&wy)/len(wx)>=0.96 and not novel)
