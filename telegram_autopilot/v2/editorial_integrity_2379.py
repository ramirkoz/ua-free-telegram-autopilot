"""Owner-reviewed admission, schedule identity and numeric ambiguity controls.

Source-only, role-scoped rules. No additional AI, quotas, replay or media bypass.
A distinct scheduled service is eligible for evaluation, not automatically published.
"""
from __future__ import annotations
import re
from datetime import date
from .compilation_2375 import field

# Work on the main article, not its recommendations/footer.
def main_text(row):
    raw=field(row,'raw_text')
    return re.split(r'(?im)^\s*(?:Related(?: Stories| Articles)?|Read More|What to Read Next|Recommended for you)\s*$',raw,maxsplit=1)[0]

_REVIEW_TITLE=re.compile(r'(?i)(?:^review\s*:|\breview\s*(?::|\?|$)|\breview\s*[-–—])')
_REVIEW_EVIDENCE=re.compile(r'(?i)\b(?:[1-9]|10)/10\b|\b(?:weeks? (?:of testing|with (?:this|the))|I(?:’ve|\'ve| have) tested|our verdict|pros and cons|I tested|is it worth it)\b')
_PRODUCT_EVIDENCE=re.compile(r'(?i)\b(?:retails? for|price point|subscription|model|buy|MSRP|price|costs?)\b|\$\s*\d')
_PUBLIC_EVENT=re.compile(r'(?i)\b(?:recall(?:ed|s)?|regulator(?:s)? ordered|new study|new research|researchers (?:found|discovered|demonstrated)|clinical trial|world record|first-ever|first in the world|public safety investigation)\b')
_NICHE=re.compile(r'(?i)\b(?:streamer|twitch star|youtuber|influencer|content creator|tiktok star)\b')
_PERSONAL=re.compile(r'(?i)\b(?:coma|car crash|hospitali[sz]\w+|medical (?:bills|expenses)|health update|recover(?:y|ing|ed)|fundraiser|gofundme)\b')
_PET=re.compile(r'(?i)\b(?:cat|dog|puppy|kitten|parrot|macaw|cockatoo|pet bird|pet)\b')
_PET_REACTION=re.compile(r'(?i)\b(?:blows? (?:soap )?bubbles|(?:reacts?|reaction) to|plays? with|tilts? (?:its|his|her) head|meets? (?:a |the )?(?:toy|mirror)|cute|adorable)\b')
_EXTRAORDINARY=re.compile(r'(?i)\b(?:world record|new study|researchers|scientists|discovered|(?:saved|rescued) (?:a |an |the )?(?:child|person|man|woman|family)|accidentally shipped|survived (?:a |an )?(?:fire|earthquake|flood|crash))\b')


def editorial_reason(row):
    title=field(row,'title');raw=main_text(row);lead=raw[:6500];text=title+'\n'+lead
    if _REVIEW_TITLE.search(title) and _REVIEW_EVIDENCE.search(text) and _PRODUCT_EVIDENCE.search(text) and not _PUBLIC_EVENT.search(title):
        return 'EDITORIAL_CONVENTIONAL_PRODUCT_REVIEW_2379'
    if _NICHE.search(title) and _PERSONAL.search(title) and _PERSONAL.search(lead) and not _PUBLIC_EVENT.search(title+' '+lead[:1200]):
        return 'EDITORIAL_NICHE_PERSONAL_UPDATE_2379'
    if _PET.search(title) and _PET_REACTION.search(title) and not _EXTRAORDINARY.search(title+' '+lead[:1800]):
        return 'EDITORIAL_ROUTINE_PET_REACTION_2379'
    # Narrow old research recap: explicit multiple dated older studies in the lead,
    # not an old date in the background of a newly reported study or cultural story.
    intro=re.search(r'(?i)\bacross a (20\d{2}) study and (?:two |three |several )?earlier investigations from (20\d{2}) and (20\d{2})',lead)
    if intro:
        try: year=int(field(row,'source_published_at')[:4])
        except ValueError: year=0
        if year and max(map(int,intro.groups()))<=year-2 and not re.search(r'(?i)\b(?:new (?:study|research|paper|analysis|experiment)|newly published|published this (?:year|month|week)|recently published|new findings)\b',lead):
            return 'EDITORIAL_ARCHIVAL_STUDIES_RECAP_2379'
    return ''

GUIDANCE='2.3.79: REJECT звичайні огляди одного товару з оцінкою, характеристиками й досвідом тестувальника; це не самостійна історія. REJECT особисті медичні оновлення, збори на лікування та приватне життя нішевих інфлюенсерів без незалежної суспільної події. REJECT звичайну милу реакцію домашньої тварини, відеозамальовку або побутовий трюк без незвичайного результату. Відомість у фанатській спільноті, кількість донатів, емоційність або гарне фото не доводять широкий інтерес. Не забороняй історії про людей, тварин, товари або минулі події як теми: справді незвичайні випадки, незалежні наукові відкриття, історія з культурним значенням, масштабне відкликання, оригінальний дизайн допустимі. Не вигадуй цікавість, якщо її немає; пропусти інтервал, а не заповнюй його слабкою історією.'

_AID=re.compile(r'(?iu)\b(?:видач\w*|видава\w*|видават\w*|отримати)\s+(?:[\w’ʼ\'-]+\s+){0,5}(?:продуктов\w*\s+набор\w*|гуманітарн\w*\s+допомог\w*)')
_COMMUNITY=re.compile(r'(?iu)\b(?:впо|мешканц\w*|жител\w*|зареєстрован\w*)\s+(?:з\s+)?([а-яіїєґ’ʼ\'-]{4,})\s+громад\w*')
_MONTHS={m:i for i,m in enumerate('січня лютого березня квітня травня червня липня серпня вересня жовтня листопада грудня'.split(),1)}
_DMY=re.compile(r'(?iu)(?<!\d)(\d{1,2})\s+('+'|'.join(_MONTHS)+r')\s+(20\d{2})|(?<!\d)(\d{1,2})[./](\d{1,2})[./](20\d{2})(?!\d)')

def aid_identity(row):
    # Only original body, and only the notice before registration deadlines or venue.
    raw=field(row,'raw_text')
    if not _AID.search(raw[:1600]):return None
    head=re.split(r'(?iu)реєстрація\s+за\s+формою|форма\s+реєстрації\s+закривається|(?:місце|адреса)\s+видачі',raw,maxsplit=1)[0][:1800]
    head=re.sub(r'(?<=[а-яіїєґ])(?=[А-ЯІЇЄҐ][а-яіїєґ])',' ',head)
    groups={m.group(1).casefold().rstrip('оїийа') for m in _COMMUNITY.finditer(head)}
    dates=set()
    for a,b,c,d,e,f in _DMY.findall(head):
        try:dates.add(date(int(c or f),_MONTHS[b.casefold()] if b else int(e),int(a or d)))
        except ValueError:pass
    streets=re.search(r'(?iu)вулиць\s*:\s*([^.!?📍]{8,1000})',head)
    recipients={x.strip().casefold() for x in streets[1].split(',') if x.strip()} if streets else set()
    return groups,dates,recipients

def distinct_aid_reason(a,b):
    x,y=aid_identity(a),aid_identity(b)
    if not x or not y:return ''
    if len(x[0])==len(y[0])==1 and x[0]!=y[0]:return '2379 different aid recipient communities'
    if len(x[1])==len(y[1])==1 and x[1]!=y[1]:return '2379 different explicit distribution dates'
    if x[2] and y[2] and x[2].isdisjoint(y[2]) and len(x[2])>=2 and len(y[2])>=2:return '2379 different aid recipient street lists'
    return ''

# Retrospective rescue result with an explicit victim and successful evacuation.
# Never exempt current alerts, unfinished rescue, uncertainty or active flight.
def completed_rescue(row):
    t=field(row,'raw_text')
    return bool(re.search(r'(?iu)\bврятува(?:в|ла|ли|но)\b',t) and re.search(r'(?iu)\bевакуюва(?:в|ла|ли|но)\b',t) and re.search(r'(?iu)\b(?:поранен\w*|постраждал\w*)\b',t) and re.search(r'(?iu)\b(?:діт\w*|підлітк\w*|люд\w*|чоловік\w*|жін\w*|мешканц\w*)\b',t) and not re.search(r'(?iu)\b(?:зараз|наразі|щойно|летить|летять|рухається|повітряна\s+тривога|відбій|попередньо|рятувальн\w*\s+операці\w*\s+трива\w*|ще\s+шукають|наслідки\s+уточню\w*|загроза\s+триває|залишайтеся\s+в\s+укритт\w*)\b',t))


def regional_reason(row):
    raw=field(row,'raw_text');title=field(row,'title')
    # Independent named sporting competitions, not one championship's results.
    if re.search(r'(?iu)спортсмен\w*.*(?:медал\w*|нагород\w*|чемпіон\w*)',title) and re.search(r'(?iu)\b(?:також|та\s+ще)\b',raw[:1600]):
        sports=[r'плавальн\w*|плаван\w*',r'кікбоксинг\w*',r'(?:пара)?настільн\w*\s+теніс\w*',r'легк\w*\s+атлетик\w*',r'боксу\b']
        if sum(bool(re.search(p,raw[:1800],re.I)) for p in sports)>=3 and re.search(r'(?iu)\b(?:кубк\w*|кубок|змаганн\w*)\b',raw) and re.search(r'(?iu)чемпіон\w*\s+світу',raw):return 'MONITORING_INDEPENDENT_SPORTS_EVENTS_2379'
    # Reject a national political reaction absent any source-body regional connection.
    body=re.sub(r'https?://\S+',' ',raw)
    if re.search(r'(?iu)\b(?:радник\w*\s+президента|речник\w*\s+президента)\b',body) and re.search(r'(?iu)\b(?:відреагував|прокоментував)\b',body) and not re.search(r'(?iu)запоріж|запоріз|мелітопол|бердян|енергодар|василів|оріхів|гуляйпол|полог\w*|токмак|кушугум',body):return 'MONITORING_NONREGIONAL_POLITICAL_COMMENT_2379'
    return ''

# Do not guess whether the source meant 35 550 UAH or 35 550 thousand UAH.
# Only the unusual double-scaled currency notation is withheld, not all millions.
_GROUPED_THOUSANDS=re.compile(r'(?iu)(?<!\d)\d{1,3}(?:[ \u00a0\u202f]\d{3})+\s+(?:тисяч\w*|тис\.?)\s+(?:грив\w*|грн\b|долар\w*|євро|рубл\w*)')
def numeric_issues(row,text):
    if _GROUPED_THOUSANDS.search(text):return ('MONITORING_AMBIGUOUS_CURRENCY_SCALE_2379: звір одиницю суми з оригіналом; не множ та не виправляй суму навмання',)
    return ()


def chronology_issues(row,text):
    # A specific, internally inconsistent source claim. Keep the story and
    # exact attested dates; omit the conflicting age, not a guessed new age.
    raw=main_text(row)
    if (re.search(r'(?i)\b2,?000-year-old bone\b',raw)
            and re.search(r'(?i)\b(?:lived|bishop lived)[^.!?]{0,170}\b(?:during|in) the 4th century\b',raw)
            and re.search(r'(?iu)(?:2[ \u00a0]?000|двохтисячн\w*)[-– ]?(?:річн\w*\s+кістк\w*|років\s+кістц\w*)',text)):
        return ('EDITORIAL_SOURCE_CHRONOLOGY_CONFLICT_2379: джерело суперечить саме собі щодо віку кістки; збережи підтверджені дати, не повторюй спірний вік і не вигадуй заміну',)
    return ()
