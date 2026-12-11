"""Conservative extractive regional service renderer.
No inferred cause, geography, date, hours or routes. Unsupported or ambiguous
formats return None and stay on the normal editorial path. Raw source is kept.
"""
from __future__ import annotations
from dataclasses import dataclass
import re
from .editorial_core_24 import field, verified_schedule_body, practical_traffic_restriction

@dataclass(frozen=True)
class ServiceBody:
    kind: str
    text: str

_EMOJI = re.compile(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0E\uFE0F\u203C]')
_LOCAL = re.compile(r'(?iu)\b(?:запоріжж\w*|запорізьк\w*\s+област\w*)\b')
_RUMOUR = re.compile(r'(?iu)\b(?:нібито|чутк\w*|непідтверджен\w*|кажуть|можливо|ймовірно)\b')
_TRAFFIC = re.compile(r'(?iu)\b(?:рух\w*|проїзд\w*)\b.{0,65}\b(?:обмеж\w*|перекри\w*|змін\w*)\b|\b(?:обмеж\w*|перекри\w*|змін\w*)\b.{0,65}\b(?:рух\w*|проїзд\w*)\b')
_TRANSIT = re.compile(r'(?iu)\b(?:тролейбус\w*|трамва\w*|автобус\w*)\b')
_RANGE = re.compile(r'(?iu)\b(?:з|із|від)\s*\d{1,2}:\d{2}\s*(?:до|по|[-–—])\s*\d{1,2}:\d{2}\b')
_UTILITY = re.compile(r'(?iu)\b(?:без\s+(?:води|водопостачання|газу|тепла|опалення|світла|електропостачання)|знеструмлен\w*|відключен\w*\s+(?:води|водопостачання|газу|тепла|опалення|світла|електро\w*))\b')
_DETAIL = re.compile(r'(?iu)\b(?:аварійн\w*\s+ремонт\w*|аварі\w*|пошкоджен\w*|ремонт\w*|планов\w*\s+робот\w*)\b')
_DATE = re.compile(r'(?iu)\b\d{1,2}\s+(?:січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)\b')
_ADDRESS = re.compile(r'(?iu)\b(?:вул\.|вулиц\w*|проспект\w*|просп\.|бульвар\w*|будинк\w*)')
_FOOTER = re.compile(r'(?iu)(?:\s*Детальніше:\s*https?://[^\s©]+(?:\s+https?://[^\s©]+)*(?:\s*©\s*ЗаБор)?\s*$|\s*Повний перелік [^.!?]{0,160}—\s*https?://\S+(?:\s+читайте на сайті\.?)?\s*$|\s*https?://t\.me/[^\s]+\s+Підписатись\s*$)')


def _body(article):
    raw = str(field(article,'raw_text')).strip()
    raw = _EMOJI.sub(' ',raw)
    # Only documented exact footer forms; do not remove arbitrary paragraphs.
    footer = _FOOTER.search(raw)
    if footer: raw = raw[:footer.start()]
    raw = re.sub(r'(?<=[.!?])(?=[А-ЯІЇЄҐ])', ' ', raw)
    raw = re.sub(r'(?<=[а-яіїєґ])(?=Детальніше:)', ' ', raw)
    return ' '.join(raw.split())


def render_service(channel, article):
    from .editorial_policy_244 import regional_reason
    if regional_reason(article): return None
    from .editorial_integrity_2382 import exact_table
    table = exact_table(article)
    if table and verified_schedule_body(channel, article, table):
        return ServiceBody('utility_schedule',table)
    # Only trusted connected/institutional-source admission is done by caller.
    text = _body(article)
    if not (50<=len(text)<=850 and _LOCAL.search(text)) or _RUMOUR.search(text): return None
    if re.search(r'https?://|www\.|\b(?:підписатись|читати далі|читайте на сайті)\b',text,re.I): return None
    if _TRAFFIC.search(text) and (practical_traffic_restriction(text) or (_TRANSIT.search(text) and _RANGE.search(text) and re.search(r'№\s*\d+',text))):
        # Keep all route facts, including concurrent routes and conditions.
        text=re.sub(r'(?<=[)»])\s+(?=На ділянці\b)', '. ',text)
        text=re.sub(r'(?iu):\s*як курсує транспорт\s*\.', '.',text,count=1)
        text=re.sub(r'(?iu)\s*та закликає водіїв враховувати це під час планування маршрутів\.?$', '.',text)
        text=re.sub(r'(?iu)\s+(?=Крім того,)', '\n\n',text,count=1)
        return ServiceBody('transport_change',text.rstrip('.')+'.')
    if _UTILITY.search(text) and _DETAIL.search(text) and (_DATE.search(text) or _RANGE.search(text)) and (_ADDRESS.search(text) or re.search(r'\d',text)):
        # A headline ending in ': адреси' is navigation, not a body fact.
        # Discard it only if followed by a complete local outage dispatch.
        match=re.search(r'(?iu):\s*адреси\s+(?=\d{1,2}\s+\w+)',text)
        if match:
            suffix=text[match.end():]
            if _LOCAL.search(suffix) and _UTILITY.search(suffix) and _DETAIL.search(suffix): text=suffix
        if text.endswith(':'): return None
        return ServiceBody('utility_outage',text.rstrip('.')+'.')
    # Explicit utility schedule with place and date/interval; no guessed rows.
    if _UTILITY.search(text) and re.search(r'(?iu)\bграфік\w*\b',text) and _RANGE.search(text) and _ADDRESS.search(text) and _DATE.search(text):
        return ServiceBody('utility_schedule',text.rstrip('.')+'.')
    return None


def verified_service(channel,article,text):
    result=render_service(channel,article)
    return bool(result and result.text.strip()==str(text).strip())
