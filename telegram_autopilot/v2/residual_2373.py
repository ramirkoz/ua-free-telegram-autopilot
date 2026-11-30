"""Narrow residual safety checks, no model or policy threshold changes."""
import re
from datetime import datetime, timedelta, time
from .editorial_admission_2349 import _effective_day, _kyiv_tz
from .event_memory import _v
from .numeric_schedule_2313 import restore_joined_schedule_rows

def expired_outage_schedule(article, now=None):
    if _v(article,'channel_id')!='3': return ''
    text=restore_joined_schedule_rows(_v(article,'raw_text'))
    if not re.search(r'(?iu)\b(?:гпв|графік\w*\s+(?:погодинн\w*\s+)?відключен\w*|години відсутності електропостачання)\b',text): return ''
    if not re.search(r'(?iu)\b(?:оновлено|змінено|скориговано)\b',text): return ''
    if len(re.findall(r'(?<![\d.])[1-6]\.[12]\s*:',text))<4: return ''
    local=(now or datetime.now(_kyiv_tz())).astimezone(_kyiv_tz())
    day=_effective_day(article,text,local)
    if day is None: return ''
    # Only explicit same-day schedule table, no new emergency rule. A day
    # already expired or <60 minutes left is not useful as a delayed recap.
    if not re.search(r'(?iu)\b\d{1,2}\s+(?:січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)\b',text): return ''
    end=datetime.combine(day+timedelta(days=1),time(0),tzinfo=_kyiv_tz())
    return 'OUTAGE_TABLE_NEAR_EXPIRY_2373' if end-local<timedelta(hours=1) else ''

def incompatible_unit_issue(text):
    # The source itself may be inconsistent. Do not invent a replacement.
    t=str(text or '')
    if re.search(r'(?iu)\b(?:прискорен\w*|струс\w*\s+мозку|вдаря\w*\s+дзьобом)\b',t) and re.search(r'(?iu)\d[\d\s,.]*\s*g\s*(?:[—–-]|\()\s*(?:приблизно|близько|майже|тобто|еквівалентно)?\s*\d[\d,.]*\s*фунт',t):
        return 'UNIT_CONFLICT_2373: не прирівнюй прискорення g до маси у фунтах; не повторюй суперечливе перетворення джерела'
    return ''
