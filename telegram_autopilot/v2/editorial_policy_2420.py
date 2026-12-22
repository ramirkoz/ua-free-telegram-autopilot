"""CTRL+UA owner scope: genuine technological novelty or substantive science.

Exact rejected source identities and narrow headline classes fail closed before
paid work and publication. All other stories are judged on source evidence by
the existing selector and independent reader, not by keyword allowlists.
"""
from __future__ import annotations
import re
from urllib.parse import urlsplit
from .editorial_core_24 import field

REVISION = 'science-masspop-2431-v1'
RULE = (
    'CTRL+UA, актуальний вибір власника 2.4.28: технології без шуму. Допустимі ШІ, продукти та інженерія, '
    'кібербезпека й витоки, наука (також медицина, природа, археологія), космос, енергетика, '
    'технологічний бізнес, регулювання, наслідки для людей та індустрії, цікаві пояснення й тематичні культурні матеріали. '
    'Наукпоп для всіх: у reason_uk одним реченням назви конкретний факт і чому він цікавий неспеціалісту (відкриття, пояснення, застосування). Не вимагай сенсації чи прориву. '
    'Рутинні квартальні прибутки, закупівля чипів, експортні дозволи, аматорські збірки та звичайні оновлення гаджетів без конкретного нового знання, незвичайного застосування чи наслідку для людей — не сюжет. Навіть відомий бренд не замінює цікавий факт. ' 
    'Відсій порожню рекламу, каталог, політику без технологічного зв’язку, повтор без розвитку, застарілу довідку без приводу. '
    'Не домислюй новизну, подію чи достовірність. Оцінки власника — орієнтир тематики, а не доказ. '
    'Вибір теми відділи від якості чернетки, медіа й дублів.'
)

_REVIEW_TOPIC = ('CTRL+UA: незалежно звір факт і ракурс за SOURCE. Допустимі конкретні технологічні продукти, '
    'галузевий бізнес/регулювання, кіберінциденти, наукові результати, пояснення, вплив технологій на суспільство. '
    'Для широкого читача потрібен конкретний цікавий результат, пояснення або застосування; не вимагай прориву. Без цінності чи за підміни теми — відмова. '
    'Рутинний фінансовий звіт, поставка, дозвіл або hobby-проєкт без самостійної цінності для неспеціаліста — reject, а не новина через відомий бренд. Зберігай доступні наукові пояснення і справжні цікаві застосування. ' 
    'За недоліку лише подачі поверни fix, не reject.')
REVIEW_RULE = _REVIEW_TOPIC + (' Без самостійної цінності SOURCE: verdict=reject, lead=false, reason_uk почни NO_STORY:, issues містить точну унікальну цитату POST. Не ремонтуй тему.')
LEGACY_REVIEW_RULE = _REVIEW_TOPIC + ' Без самостійної цінності SOURCE: complete=false, reason починай NO_STORY:.'

# Owner-rejected #2589 and #2591. URL host AND path bound; not a source ban.
_EXACT = {
    ('hackaday.com', '/2026/12/18/trilithon-magi-cluster-is-the-adoration-of-the-raspberry'): 'SCIENCE_OWNER_REJECTED_HOBBY_CLUSTER_2429',
    ('newatlas.com', '/biology/world-oldest-wild-bird-wisdom'): 'SCIENCE_OWNER_REJECTED_ANIMAL_MILESTONE_2420',
    ('bgr.com', '/2341530/ssd-usable-capacity-vs-total-differences-explained'): 'SCIENCE_OWNER_REJECTED_EVERGREEN_SSD_2420',
}
_TITLES = {
    'trilithon magi cluster is the adoration of the raspberry': 'SCIENCE_OWNER_REJECTED_HOBBY_CLUSTER_2429',
    'world s oldest wild bird and prolific mother is back on the nest at age 75': 'SCIENCE_OWNER_REJECTED_ANIMAL_MILESTONE_2420',
    'your ssd will always have a lower capacity then you paid for here s why': 'SCIENCE_OWNER_REJECTED_EVERGREEN_SSD_2420',
    'your ssd will always have a lower capacity than you paid for here s why': 'SCIENCE_OWNER_REJECTED_EVERGREEN_SSD_2420',
}
# Only unambiguous headline patterns; ambiguous nature/science topics go to AI.
_ANIMAL_MILESTONE = re.compile(r'(?i)\b(?:oldest (?:known |living )?(?:wild )?(?:bird|albatross|turtle|tortoise|animal)|(?:\d{2,3})[- ]year[- ]old (?:albatross|bird|tortoise|turtle))\b.{0,120}\b(?:back on (?:the |its )?nest|return\w* to (?:its |the )?nest|lays? (?:another |an? )?egg|celebrates? (?:its |a )?birthday|turns \d{2,3})\b')
_SSD_BASICS = re.compile(r'(?i)\b(?:ssd|solid.state drive)s?\b.{0,100}\b(?:lower|less|smaller|missing|usable|available|actual|real)\b.{0,45}\b(?:capacity|storage|space)\b|\b(?:usable|available|actual|real) (?:capacity|storage|space)\b.{0,60}\b(?:ssd|solid.state drive)s?\b')
_EXPLAIN = re.compile(r'(?i)\b(?:here.s why|why|explained|how (?:to|much)|vs\.?|versus|difference\w*)\b')
# In ambiguous classes only the headline's explicit new mechanism/product is
# an exception. Navigation links, scientist names, unrelated body keywords do
# not make an evergreen story new.
_NOVEL = re.compile(r'(?i)\b(?:new|novel|prototype|breakthrough|discover\w*|reveals?|uncover\w*|develop\w*|invent\w*|first.ever|first (?:study|measurement|evidence)|mechanism|architecture|research\w*|study|experiment\w*)\b')


def source_reason(role, article):
    if role != 'science':
        return ''
    title = str(field(article, 'title'))
    normalized = ' '.join(re.findall(r'[^\W_]+', title.casefold()))
    if normalized in _TITLES:
        return _TITLES[normalized]
    for key in ('canonical_source_url', 'source_url'):
        try:
            u = urlsplit(str(field(article, key)))
            identity = ((u.hostname or '').casefold().removeprefix('www.'), u.path.rstrip('/'))
            if identity in _EXACT:
                return _EXACT[identity]
        except ValueError:
            pass
    if not _NOVEL.search(title):
        if _ANIMAL_MILESTONE.search(title):
            return 'SCIENCE_ROUTINE_ANIMAL_MILESTONE_2420'
        if _SSD_BASICS.search(title) and _EXPLAIN.search(title):
            return 'SCIENCE_EVERGREEN_STORAGE_EXPLAINER_2420'
    return ''
