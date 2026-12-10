"""2.3.90 reader value: narrow source-owned vetoes, not a topic blacklist."""
from __future__ import annotations
import re
from datetime import date
from .editorial_owner_2368 import field
from .editorial_integrity_2377 import _stamp
from zoneinfo import ZoneInfo

RULE = ('2.3.90: головний факт має бути конкретним і підтвердженим тілом джерела, а не лише заголовком. '
        'Вступ, загальні міркування і PR-прикметники без результату або механізму не є матеріалом. '
        'Назви учасника, відкриття, його значення, якщо це основа історії. Не вимагай наукової сенсації чи шаблонних застережень.')
COMMERCIAL = ('2.3.90: перевипуск старого товару, анонс продажів, тизер майбутньої колаборації, відкриття магазину або виставки '
              'не є гачком самі по собі. Відхили, якщо новина лише про бренд, місце продажу, фанатів або дату релізу. '
              'Самостійний незвичайний механізм, реальний творчий результат, нова конструкція, експеримент або людська історія допустимі. '
              'Не підміняй новий факт описом давнього виробу. Baccarat reissue — REJECT; Porsche, Mercedes з імітацією передач, пряникова вулиця та алюмінієва піна — позитивні.')
REGIONAL = ('2.3.90: відрізняй дату події від дати публікації. Не повторюй застарілі церемонії без нового результату. '
            'Не вигадуй дату за назвою свята. Оперативний самодостатній факт може бути одним реченням; '
            'не вимагай розважальної цікавості, невідомих наслідків чи довільної довжини.')
COPY = ('Використовуй живу українську. one-of-a-kind / one-off piece — унікальний екземпляр, не одноразовий. '
        'Імперські одиниці передавай точно за SOURCE; локальний код конвертує підтверджені значення, не округлюй самовільно. '
        'Не прирівнюй 60 миль/год до 100 км/год.')

def main_body(article):
    return re.split(r'(?i)Read Full Article|What to Read Next|Related (?:Posts|Stories|Articles)|Recommended for you', field(article,'raw_text'),maxsplit=1)[0].strip()

# Not a universal length floor. Only thin introductory fragments with explicit
# subject absence and generic language; genuine short concrete news survives.
_INTRO = re.compile(r'(?i)\b(?:hard to (?:study|understand|imagine)|difficult to (?:study|understand|imagine)|truly spectacular|perhaps even more|we (?:all )?know|have you ever wondered|unfortunately,? it(?:’s|\'s| is) (?:really )?hard|важко (?:досліджувати|уявити|зрозуміти)|важко вивчати|може бути ще вражаюч)\b')
_SPECIFIC = re.compile(r'(?i)\b(?:discovered|found that|revealed|measured|demonstrated|developed|created|built|identified|mapped|published|observed|виявил\w*|відкрил\w*|створил\w*|розробил\w*|вимірял\w*|опублікувал\w*)\b|\d')
def thin_source(article):
    raw=main_body(article)
    if not raw or len(raw)>340: return False
    title=field(article,'title')
    return bool(_INTRO.search(raw) and not _SPECIFIC.search(raw) and re.search(r'(?i)\b(?:map|discovery|quest|scientist|research|experiment|invention|карта|відкриття|дослідження)\b',title))

def source_completeness_reason(article):
    return 'EDITORIAL_SOURCE_INTRO_ONLY_2390' if thin_source(article) else ''

_REISSUE = re.compile(r'(?iu)\b(?:reissues?|reissued|reissuing|re.release[sd]?|relaunch(?:es|ed)?|returns? (?:to|with)|перевипуск\w*|перевипуска\w*)\b')
_SALE = re.compile(r'(?iu)\b(?:purchase|retail network|available (?:to buy|for purchase|at|from)|on sale|release across|shop|придбати|роздрібн\w*|у продаж)\b')
_OLD = re.compile(r'(?iu)\b(?:originally (?:designed|unveiled|released|introduced|launched)|(?:first|initially) (?:released|designed)|years? later|original design|первісн\w*|оригінальн\w*\s+дизайн)\b')
_NEW_MECHANISM = re.compile(r'(?iu)\b(?:new (?:patented |recycling |manufacturing )?(?:mechanism|process|technology|material)|newly developed|redesigned (?:motor|mechanism|battery)|interactive installation|kinetic sculpture|world.record|recycled aluminum foam|simulated gear changes|нов\w*\s+(?:механізм\w*|технологі\w*|матеріал\w*))\b')
_TEASER = re.compile(r'(?iu)\b(?:teases?|teased|teaser|upcoming collab(?:oration)?|new collab(?:oration)?|teaming up|анонсу\w*\s+(?:співпрац\w*|колабораці\w*))\b')
_FAN = re.compile(r'(?iu)\b(?:fans? (?:are|want|asked|asking|calling)|lineup includes|names to reveal|remains to be seen|coming soon)\b')
_DONE = re.compile(r'(?iu)\b(?:released (?:a|the|its) (?:video|song|installation)|created (?:a|an) (?:interactive|kinetic|sculptural)|unveiled (?:a|an) (?:interactive|kinetic)|built (?:a|an|the|entire)|published (?:the|a) (?:video|song))\b')
def creative_reason(article):
    title=field(article,'title'); body=main_body(article)
    if _REISSUE.search(title) and _OLD.search(body) and _SALE.search(body) and not _NEW_MECHANISM.search(body):
        return 'CREATIVE_ROUTINE_REISSUE_2390'
    # A future teaser that offers no current creative work. Prior-year projects
    # are not evidence that the new collaboration has been delivered.
    if _TEASER.search(title) and _TEASER.search(body[:1000]) and _FAN.search(body[:2500]) and not (_NEW_MECHANISM.search(body[:1200]) or _DONE.search(body[:1000])):
        return 'CREATIVE_ROUTINE_COLLAB_TEASER_2390'
    return ''

# Source explicitly places the completed recognition before Dec 5. Do not
# infer a date merely from a Christmas/St Nicholas reference.
def regional_reason(article):
    body=main_body(article); stamp=_stamp(article)
    if not stamp:return ''
    day=stamp.astimezone(ZoneInfo('Europe/Kyiv')).date()
    if day.month!=12 or day.day<9:return ''
    if re.search(r'(?iu)напередодні\s+Міжнародного\s+дня\s+волонтера\s+(?:громада\s+)?(?:відзначил\w*|подякувал\w*)',body) and re.search(r'(?iu)\b(?:медал\w*|відзнак\w*|привітал\w*)\b',body):
        if not re.search(r'(?iu)\b(?:сьогодні|зараз|нов\w*\s+(?:рішенн\w*|програм\w*|послуг\w*)|затвердил\w*|розпочал\w*\s+видач\w*|передал\w*\s+\d+|виділил\w*\s+\d+)\b',body):
            return 'MONITORING_STALE_VOLUNTEER_CEREMONY_2390'
    return ''

_CONTRADICTION = re.compile(r'(?iu)\b(?:не\s+пояснено,?\s+що\s+стал[оа]ся|не\s+(?:розкрито|передано|збережено)\s+(?:головн\w*|центральн\w*|ключов\w*)\s+(?:факт\w*|результат\w*|гачок\w*)|бракує\s+(?:головн\w*|ключов\w*)\s+(?:факт\w*|контекст\w*)|не\s+відповідає\s+джерелу|вигадан\w*\s+(?:факт\w*|числ\w*)|лише\s+загальн\w*\s+фраз\w*)\b')
def contradiction(reason):
    return bool(_CONTRADICTION.search(reason) or reason.startswith(('NO_STORY:','LOST_HOOK:')))

_ONE_OF = re.compile(r'(?i)\b(?:one.of.a.kind|one.off)\s+(?:desk|table|piece|object|chair|sculpture)\b')
_BAD_ONE = re.compile(r'(?iu)\bодноразов(ий|а|е|ого|ої|ому|им|ою|у)\s+(стіл|стола|столу|предмет\w*|виріб|скульптур\w*|стілець)\b')
_ENDINGS={'ий':'ий','а':'а','е':'е','ого':'ого','ої':'ої','ому':'ому','им':'им','ою':'ою','у':'у'}
def repair_copy(article,text):
    raw=main_body(article)
    if _ONE_OF.search(raw) and not re.search(r'(?i)\b(?:disposable|single.use)\b',raw) and not any(c in text for c in ('«','»','“','”','"')):
        def fix(m):
            word='унікальн'+_ENDINGS[m[1].lower()]
            return (word.capitalize() if m[0][0].isupper() else word)+' '+m[2]
        text=_BAD_ONE.sub(fix,text)
    return text

def copy_issues(role,article,text):
    if role in ('science','creative'):
        if source_completeness_reason(article):return ('EDITORIAL_SOURCE_INTRO_ONLY_2390',)
        if _ONE_OF.search(main_body(article)) and _BAD_ONE.search(text) and not re.search(r'(?i)\b(?:disposable|single.use)\b',main_body(article)):
            return ('EDITORIAL_ONE_OF_A_KIND_2390: унікальний екземпляр, не одноразовий',)
        from .metric_2390 import conversion_issues
        return conversion_issues(article,text)
    return ()
