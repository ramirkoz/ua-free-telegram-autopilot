"""Owner correction: separate channel admission from interest and preserve lead facts.
Narrow deterministic rules; no semantic inference from images or automatic replay.
"""
from __future__ import annotations
import re
from decimal import Decimal
from .editorial_owner_2368 import field
from .editorial_policy_2390 import main_body

SCIENCE = ('CTRL+UA: спочатку наукове/технологічне/пізнавальне ядро, потім цікавість. '
           'Опис будинку, меблів, планування, інтер’єру або комерційного виробу без конкретної інженерної новизни — REJECT. '
           'Звичайний диван, кухня, причіп чи ціна не є технологією. Реальні нові матеріали, методи будівництва, енергоефективність та дослідження допустимі.')
CREATIVE = ('ПРОДАНО!: не забороняй спорт як тему. Буденні результати матчів, трансфери та турнірні таблиці — ні; '
            'винятковий історичний рекорд, рідкісне людське досягнення або незвичайна історія — так. '
            'Каррі: четвертий в історії НБА з 47 очками у віці від 38 років — позитивний приклад. Не підміняй винятковість просто відомим ім’ям.')
REGIONAL = ('ГРОМАДИ: перше речення про саму подію та наслідки для людей, не про появу фото, відео чи повідомлення. '
            '«Ще», «нагадаємо» означають продовження, не видавай давні наслідки за нові. '
            'Збережи головний факт заголовка та істотні різні епізоди, масштаби, відновлення послуг і поточний стан; '
            'не стискай до останнього абзацу джерела. Не виводь причинність, дату або місце з медіа. '
            'Коротка конкретна оперативна новина допустима. Пиши просто: дороги, чотири машини, розчищають сніг; не канцелярит.')

_HOUSE = re.compile(r'(?i)\b(?:tiny houses?|tiny homes?|towable (?:house|home)|compact (?:house|home)|micro.home)\b')
_LAYOUT = re.compile(r'(?i)\b(?:living room|sofa|kitchen|bedroom|loft|storage|interior|layout)\b')
_INNOVATION = re.compile(r'(?i)\b(?:researchers?|scientists?|prototype|patent(?:ed)?|new (?:material|construction method|technology|structural system)|3d.print(?:ed|ing)|self.healing|novel (?:material|structural|construction)|energy (?:saving|efficiency)|passive house|net.zero|solar.powered|earthquake.resistant|engineering breakthrough|autonomous)\b')
_SPORTS_PATH = re.compile(r'(?i)/(?:sports|football|basketball|soccer|nba|nfl|mlb|nhl|tennis)/')
_SPORTS_ROUTINE = re.compile(r'(?i)\b(?:match preview|game preview|predictions? and odds|betting odds|where to watch|how to watch|live scores?|standings|fixture list|match schedule|game schedule|transfer rumors?|transfer news)\b')
_SPORTS_EXCEPTION = re.compile(r'(?i)\b(?:world record|all.time record|in (?:the )?history|first.ever|first (?:player|athlete|person|team) (?:ever|in history)|only (?:the )?(?:second|third|fourth|fifth|sixth) (?:player|athlete|person)|researchers?|new (?:technology|mechanism|material)|unprecedented|historic achievement)\b')
def creative_reason(article):
    title=field(article,'title'); url=field(article,'canonical_source_url') or field(article,'source_url')
    if _SPORTS_PATH.search(url) and _SPORTS_ROUTINE.search(title) and not _SPORTS_EXCEPTION.search(title+'\n'+main_body(article)[:6000]):
        return 'CREATIVE_ROUTINE_SPORTS_SERVICE_2391'
    return ''

def science_reason(article):
    title=field(article,'title'); body=main_body(article)
    if _HOUSE.search(title) and _LAYOUT.search(title) and len(set(x.group().lower() for x in _LAYOUT.finditer(body))) >= 3 and not _INNOVATION.search(title+'\n'+body):
        return 'SCIENCE_ROUTINE_HOUSE_LAYOUT_2391'
    return ''

# A video is evidence/illustration, not the central event when the source
# explicitly describes casualties. Restrict to retrospective incident captions.
_MEDIA_UPDATE = re.compile(r'(?iu)^\W*(?:ще|додатков\w*|нов\w*)\s+(?:відео|кадри|фото)\b')
_REMINDER = re.compile(r'(?iu)\b(?:нагадаємо|раніше повідомляли|раніше було відомо)\b')
_CASUALTY = re.compile(r'(?iu)\b(?:поранен\w*|поранення|постраждал\w*|травмован\w*|загинул\w*|загибл\w*)\b')
_MEDIA_WORD = re.compile(r'(?iu)\b(?:відео|відеозапис\w*|кадр\w*|фото|фотограф\w*|ролик\w*)\b')
_CONTEXT = re.compile(r'(?iu)\b(?:ще|додатков\w*|раніше|нагада\w*|повторн\w*|нові кадри|нове відео)\b')
_PEOPLE_COUNT = re.compile(r'(?iu)\b(\d{1,3}|одна|один|дві|два|двоє|три|троє|трьох|чотири|четверо|п[’\']ять|п[’\']ятеро)\s+(?:людин\w*|людей|осіб|особ\w*)\b')
_NUMBER_WORDS = {'одна':1,'один':1,'дві':2,'два':2,'двоє':2,'три':3,'троє':3,'трьох':3,'чотири':4,'четверо':4,"п’ять":5,"п'ять":5,"п’ятеро":5,"п'ятеро":5}
def _casualty_counts(text):
    values=set()
    for sentence in re.split(r'[.!?\n]+',text):
        if not _CASUALTY.search(sentence):continue
        for m in _PEOPLE_COUNT.finditer(sentence):
            token=m[1].casefold()
            values.add(int(token) if token.isdigit() else _NUMBER_WORDS[token])
    return values

_INCIDENT = re.compile(r'(?iu)\b(?:шахед\w*|безпілотник\w*|дрон\w*|обстріл\w*|пожеж\w*|атак\w*|аварі\w*|дтп)\b')

def video_update(article):
    raw=main_body(article)
    return bool(_MEDIA_UPDATE.search(raw) and _REMINDER.search(raw) and _CASUALTY.search(raw) and _INCIDENT.search(raw))

# Only explicit headline total plus two distinguishable outage episodes.
# Match counts adjacent to the affected group, never arbitrary numbers/dates.
_COUNT = re.compile(r'(?iu)(?<![\w\d.,])(?P<n>\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+(?:[.,]\d+)?)\s*(?P<scale>тис(?:яч\w*|\.)?)?\s*(?:споживач\w*|абонент\w*|родин\w*|домогосподарств\w*|осіб|підприємств\w*)\b')
_OUTAGE = re.compile(r'(?iu)\b(?:знеструм\w*|електропостачан\w*|електрообладнан\w*|живлен\w*|заживлен\w*)\b')
_FIRST = re.compile(r'(?iu)\b(?:вчора|напередодні|\d{1,2}\s+(?:січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня))\b')
_SECOND = re.compile(r'(?iu)\b(?:нічн\w*\s+(?:обстріл\w*|атак\w*|удар\w*)|[ув]ночі|під час наступн\w*\s+атак\w*)\b')
_RESTORED = re.compile(r'(?iu)(?:\b(?:відновил\w*|відновлен\w*|заживил\w*|заживлен\w*|повернул\w*)\b|\b(?:зі світлом|з електрикою|зі струмом)\b)')
_HALF_HOUR = re.compile(r'(?iu)\b(?:пів\s*години|півгодини|30\s*хвилин\w*|пів\s*годин\w*)\b')

def _counts(text):
    return {Decimal(re.sub(r'\s+', '',m['n']).replace(',','.'))*(1000 if m['scale'] else 1) for m in _COUNT.finditer(text)}

def outage_facts(article):
    title=field(article,'title'); raw=main_body(article)
    if not (_OUTAGE.search(title) and _FIRST.search(raw) and _SECOND.search(raw) and _RESTORED.search(raw)):return None
    # Telegram title may include the start of the next sentence. The first
    # count must be the headline, not the second event or a timestamp.
    headline=_COUNT.search(title)
    if not headline:return None
    total=next(iter(_counts(headline.group())),None)
    amounts=_counts(raw)
    parts=amounts-{total}
    if total is None or len(parts)!=2 or min(parts)<=0 or abs(sum(parts)-total)>max(Decimal(100),total*Decimal('0.003')):return None
    return total,parts,bool(_HALF_HOUR.search(raw))

def copy_issues(role,article,text):
    if role!='regional':return ()
    issues=[]
    if video_update(article):
        media=_MEDIA_WORD.search(text); harm=_CASUALTY.search(text)
        if not harm or (media and media.start()<harm.start()):
            issues.append('MONITORING_EVENT_FIRST_2391: почни з підтвердженої події та поранених, не з оприлюднення відео')
        if not _CONTEXT.search(text):
            issues.append('MONITORING_FOLLOWUP_CONTEXT_2391: збережи, що це додаткові кадри раніше описаної події')
        source_counts=_casualty_counts(main_body(article))
        if len(source_counts)==1 and not source_counts <= _casualty_counts(text):
            issues.append('MONITORING_CASUALTY_COUNT_MISSING_2391: збережи підтверджену кількість постраждалих')
    facts=outage_facts(article)
    if facts:
        total,parts,half=facts
        present=_counts(text)
        # Explicit two component counts and restoration, with no requirement to
        # reproduce a rounded headline if both exact components are preserved.
        if not parts<=present or not _FIRST.search(text) or not _SECOND.search(text) or not _RESTORED.search(text) or (half and not _HALF_HOUR.search(text)):
            issues.append('MONITORING_OUTAGE_MAIN_FACTS_2391: збережи обидва епізоди, кількість споживачів кожного, відновлення та час відновлення за SOURCE')
    return tuple(issues)
