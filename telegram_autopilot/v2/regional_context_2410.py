"""Source-only editorial admission: distinguish dependent captions from short news.
No external calls, screenshot OCR, invented place names or automatic approvals.
"""
import re
from urllib.parse import urlsplit
from .editorial_core_24 import field

REGIONAL_GUIDANCE = ('Не перетворюй сарказм, редакційний тролінг, риторичні питання чи підписи до скриншотів на новину. '
    'Головний факт має бути основною темою цілого оригіналу, а не випадковою фразою. '
    'Не роби висновків із непрочитаних медіа. Короткий самодостатній опис підтверджених пошкоджень біля дамби допустимий; '
    'змістовний навчальний візит Василівської громади до Гданська допустимий, навіть якщо оприлюднений пізніше. '
    'Збережи фактичну дату, не вигадуй результат чи географію. Назви конкретну громаду, якщо її встановлено з джерела.')
_FOOTER = re.compile(r'(?iu)(?:\bми\s+в\s*(?=[📲📱]|https?://)|\b(?:підписуйтесь|підписатися|підписатись)\s+(?:на|тут)\b)')
_LINK = re.compile(r'(?iu)https?://\S+|(?:t\.me/|www\.)\S+')
_RHETORICAL = re.compile(r'(?iu)\b(?:питання\s+риторичне|риторичне\s+питання|чесні[_\s]+емоції|чи\s+є\s+комусь\s+з\s+чиновників\s+діло)\b')
_DEPENDENT = re.compile(r'(?iu)^\W*(?:ось\s+(?:так|що|як|це)|так\s+(?:і\s+живемо|це\s+виглядає)|дивіться\s+(?:самі|на\s+фото|на\s+відео)|без\s+коментарів|коментарі\s+зайві|на\s+(?:фото|відео|скриншоті|скріншоті)\b|що\s+скажете|як\s+вам\s+(?:це|таке)|підписники\s+надіслали|фото\s+від\s+підписник\w*|відео\s+від\s+підписник\w*|звернення\s+від\s+підписник\w*)')
_REFERENCE = re.compile(r'(?iu)\b(?:ус[еі]\s+на\s+(?:фото|скриншоті|скріншоті|відео)|деталі\s+(?:на|у|в)\s+(?:фото|скриншоті|скріншоті|відео)|на\s+скриншотах\s+все|читайте\s+на\s+скриншоті)\b')
_BIRTH = re.compile(r'(?iu)\b(?:народил\w*|народжен\w*)\b[^.!?\n]{0,70}\b(?:дітей|дитини|дитина|немовлят|немовляти|малюк\w*)\b')
_BIRTH_SPECIAL = re.compile(r'(?iu)\b(?:трійня|трійнят\w*|двійня|двійнят\w*|рекорд\w*|перш\w*\s+дитин\w*|евакуац\w*|порятун\w*)\b')
_BIRTH_DAILY = re.compile(r'(?iu)\b(?:вчора|за\s+добу|минул\w*\s+доб\w*|протягом\s+доби|упродовж\s+доби)\b')
_GENERIC = re.compile(r'(?iu)\b(?:наш\w*\s+громад\w*|мешканц\w*\s+громад\w*|(?:сільськ|селищн|міськ)\w*\s+(?:рад\w*|військов\w*\s+адміністрац\w*))\b')
_COMMUNITY = re.compile(r'(?iu)^\s*(?:\d+\s*[:.-]\s*)?([а-яіїєґ’\-]{5,}(?:ська|цька|зька))\s+(?:територіальна\s+)?громада\s*$')

def telegram_source(article):
    try:
        u=urlsplit(str(field(article,'canonical_source_url') or field(article,'source_url')))
        return u.hostname in {'t.me','www.t.me','telegram.me','www.telegram.me'}
    except ValueError:return False

def source_text(article):
    raw=str(field(article,'raw_text'))
    # Strip known publisher footer even where Telegram flattened the preceding line.
    cut=_FOOTER.search(raw)
    if cut: raw=raw[:cut.start()]
    raw=_LINK.sub(' ',raw)
    raw=re.sub(r'(?u)#[\w]+',' ',raw)
    return ' '.join(raw.split())

def source_reason(article):
    if not telegram_source(article):return ''
    raw=str(field(article,'raw_text'))
    clean=source_text(article)
    # Hashtags may be the very marker of the editorial format; inspect raw before removal.
    if _RHETORICAL.search(raw) and (len(clean)<500 or _RHETORICAL.search(raw[:250])):
        return 'MONITORING_EDITORIAL_TROLLING_2410'
    if len(clean)<300 and (_DEPENDENT.search(clean) or _REFERENCE.search(clean)):
        return 'MONITORING_DEPENDENT_CAPTION_2410'
    if (len(clean)<300 and re.match(r'(?iu)^\W*(?:також|а\s+також|ще\s+й|і\s+ще)\b',clean)
            and re.search(r'(?iu)\b(?:вдарил?\w*|вдарив\w*|атакува\w*|поціли\w*|завда\w*\s+удар\w*|обстріля\w*)\b',clean)
            and not re.search(r'(?iu)\b(?:поран\w*|загин\w*|пошкод\w*|зруйн\w*|знищ\w*|врятува\w*|евакуюва\w*|пожеж\w*)\b',clean)):
        return 'MONITORING_DEPENDENT_CAPTION_2411'
    # Leave historical/title-only classification and empty-source handling to existing gates.
    if not clean:return ''
    if not re.search(r'[а-яіїєґa-z]',clean,re.I):return 'MONITORING_CONTEXT_MISSING'
    if len(clean)<300 and _BIRTH.search(clean) and _BIRTH_DAILY.search(clean) and not _BIRTH_SPECIAL.search(clean):
        return 'MONITORING_ROUTINE_BIRTH_COUNT_2410'
    # No blanket 300-char veto: completed factual incidents survive, even one sentence.
    return ''

def verified_community(article):
    """Only an explicitly registered community name with a local institutional context."""
    if not telegram_source(article) or not _GENERIC.search(source_text(article)):return ''
    name=str(field(article,'source_name'))
    m=_COMMUNITY.fullmatch(name)
    return m.group(1) if m else ''

def copy_issue(article,text):
    if issue:=source_reason(article):return issue
    community=verified_community(article)
    if community and _GENERIC.search(str(text or '')):
        # Adjective stem supports normal Ukrainian inflections, not invented place.
        stem=community[:-1]
        if not re.search(r'(?iu)\b'+re.escape(stem)+r'\w*\b',str(text or '')):
            return 'MONITORING_COMMUNITY_NAME_MISSING_2410'
    return ''
