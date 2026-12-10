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
