"""Owner-calibrated popular-science and creative editorial policy, 09 Dec 2026.
Source-owned hard stops are deliberately narrow; positive topics still need QA.
"""
import re
from decimal import Decimal

SCIENCE_RULE = ('2.3.88 CTRL+UA: наука, технології, інженерія, космос, природа, медицина, '
    'психологія з дослідницьким ядром. Тематичність є обов’язковою ПЕРЕД оцінкою широкого інтересу. '
    'REJECT новини про акції активістів, марші, протести, політичні/культурні конфлікти, '
    'скандали та світські події, якщо центральна історія не про науку чи технології. '
    'Технологічне видання, згадка соцмережі чи поліції не робить таку новину технологічною. '
    'Реальні наукові дослідження суспільства та технологічні наслідки політики залишаються допустимими. '
    'SlutWalk Miami cancelled — REJECT; заяви математика про результати Claude — допустима тема.')
CREATIVE_RULE = ('2.3.88 ПРОДАНО!: автомобілі, прототипи, промисловий дизайн, цікаві продукти, '
    'споживчі технології, інженерні рішення та випробування — повноцінні теми. '
    'Конкретні виміряні характеристики, незвичайна конструкція або нова функція можуть самі бути гачком; '
    'не вимагай сенсації, вірусності, кампанії або продажу. Електричний Porsche Boxster з даними заряджання '
    'та конструкцією — позитивний приклад. Звичайна ціна, каталог, дрібний рестайлінг без цікавої особливості — ні. '
    'Якщо джерело має конкретну ціну чи інший центральний числовий гачок, збережи його точне значення й масштаб.')
COPY_RULE = ('ПРІОРИТЕТ ВЛАСНИКА 2.3.88: це короткий научпоп, не академічна рецензія. '
    'Не додавай шаблонних фінальних застережень, моралей, фраз «потрібні подальші дослідження», '
    '«це лише гіпотеза», «кореляція не означає причинності» або «час покаже». '
    'Передавай статус твердження природно в самому реченні: «дослідники виявили», «припускають», '
    '«автор заявив», «в експерименті на ...». Не перетворюй заяву на доведений факт, '
    'зв’язок на причинність чи прототип на серійний виріб. Лише якщо конкретна умова істотно змінює '
    'зміст результату, передай її коротко один раз; не повторюй її в кінці. '
    'Пріоритет обсягу — результат, механізм, цікаві факти. Не вимагай розміру вибірки чи методики, '
    'коли вони не є центральними; якщо методику наведено, не губи її результат. '
    'Не додавай дисклеймерів заради QA; не посилюй факт поза SOURCE.')
READER_RULE = ('ПРІОРИТЕТ 2.3.88: не вимагай окремих загальних застережень або академічних дисклеймерів. '
    'Природна атрибуція, правильна модальність і конкретні суттєві умови достатні. '
    'complete=false через обмеження лише якщо його пропуск реально змінює центральний факт; '
    'назви саме спотворення, не вимагай шаблонного речення. Не знижуй оцінку за цікаві автомобілі, '
    'дизайн або прототип із конкретними даними лише через відсутність сенсації.')

_EVENT = re.compile(r'(?i)\b(?:slut[ -]?walk|(?:activists?|advocacy groups?)\s+(?:march|rally|protest)|(?:activist|political|rights)\s+(?:march|rally|protest))\b')
_EVENT_STATUS = re.compile(r'(?i)\b(?:cancel(?:l?ed|lation)|halted|called off|police hostility|protest|march|rally)\b')
_TECH_RESEARCH_TITLE = re.compile(r'(?i)\b(?:study|research|scientists?|algorithm|facial recognition|surveillance technology|ai model|artificial intelligence|software|data breach|scientific)\b')

def science_source_reason(article):
    from .editorial_owner_2368 import field
    title=field(article,'title')
    # Exact central event category, not a ban on a population or a publisher.
    # Studies/technology articles about a demonstration remain eligible.
    if _EVENT.search(title) and _EVENT_STATUS.search(title) and not _TECH_RESEARCH_TITLE.search(title):
        return 'SCIENCE_NONSCIENCE_ACTIVISM_2388'
    return ''

# Only whole standalone boilerplate sentences, never a concrete source limitation.
_BOILERPLATE = re.compile(r'(?iu)(?<!\S)(?:Потрібні подальші дослідження\.|Необхідні подальші дослідження\.|Це лише перше дослідження\.|Це лише гіпотеза, а не відкриття\.|Кореляція не означає причинності\.|Результати потребують додаткової перевірки\.)(?=\s|$)')

def clean_popular_copy(text):
    value=str(text or '')
    # Preserve text in quotes and do not delete the only content of a draft.
    if any(x in value for x in ('«','»','“','”','"')):
        return value
    # Require an actual sentence boundary and remove only boilerplate after
    # substantive content, not the first assertion of a report.
    def replace(m):
        prefix=value[:m.start()].rstrip()
        if len(prefix)<120 or prefix[-1:] not in '.!?':
            return m.group()
        # Never remove the only qualification of a speculative/claimed result.
        if not re.search(r'(?iu)\b(?:припуска\w*|заявив|заявила|заявили|за\s+словами|може|можуть|пов’яза\w*|пов.яза\w*|зв’язок|зв.язок|гіпотез\w*)\b',prefix) and not re.match(r'(?iu)(?:Потрібні|Необхідні) подальші',m.group()):
            return m.group()
        return ''
    cleaned=_BOILERPLATE.sub(replace,value)
    return re.sub(r'\n{3,}','\n\n',re.sub(r' {2,}',' ',cleaned)).strip() if cleaned != value else value

# Source-owned explicit scaled USD price, not the rounded headline or a card.
_PRICE = re.compile(r'(?i)\b(?:priced at|retails? for|price(?:d)?\s*[:=]|costs?)\s*(?:USD\s*|US\$\s*|\$\s*)(\d+(?:\.\d+)?)\s*(million|billion)\b')
_HEAD_PRICE = re.compile(r'(?i)\$\s*\d+(?:\.\d+)?\s*(?:million|billion)\b')
_MONEY = re.compile(r'(?iu)(?:\$\s*|USD\s*)?(\d+(?:[.,]\d+)?)[ \u00a0]*(млн|мільйон\w*|млрд|мільярд\w*|million|billion)(?:\s*(?:USD|долар\w*(?:\s+США)?|\$))?')
_FULL_USD = re.compile(r'(?iu)(?:\$\s*|USD\s*)(\d{1,3}(?:[ ,\u00a0\u202f]\d{3})+|\d{7,})(?!\d)|(?<!\d)(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d{7,})\s*(?:USD|долар\w*)')

def _scale(v, unit):
    return Decimal(v.replace(',','.')) * (1000000000 if unit.casefold().startswith(('billion','млрд','мільярд')) else 1000000)

def price_issue(article, text):
    from .editorial_owner_2368 import field
    if not _HEAD_PRICE.search(field(article,'title')): return ''
    raw=re.split(r'(?i)Read Full Article|What to Read Next|Related Stories',field(article,'raw_text'),maxsplit=1)[0]
    amounts={_scale(v,u) for v,u in _PRICE.findall(raw)}
    if len(amounts)!=1: return ''
    # Require a currency in the matched output span, never a bare number.
    actual={_scale(m[1],m[2]) for m in _MONEY.finditer(text) if re.search(r'(?iu)\$|USD|долар',m[0])}
    actual.update(Decimal(re.sub(r'\D','',a or b)) for a,b in _FULL_USD.findall(text))
    if amounts <= actual: return ''
    return 'CREATIVE_HEADLINE_PRICE_MISSING_2388: збережи точну підтверджену ціну USD та масштаб із SOURCE, не округлюй за заголовком'


def regional_reason(article):
    from .editorial_owner_2368 import field, clean
    raw=clean(field(article,'raw_text')).strip()
    # Actual vague damage bulletin: no district, count, or other consequence.
    if re.fullmatch(r'(?iu)\W*(?:відомо,?\s+що\s+)?в\s+одному\s+з\s+районів\s+Запоріжжя\s+(?:є\s+)?пошкодженн?і\s+житлові\s+будинки[.!…\s]*',raw):
        return 'MONITORING_UNLOCATED_DAMAGE_2388'
    return ''
