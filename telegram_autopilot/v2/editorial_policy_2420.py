"""CTRL+UA owner scope: genuine technological novelty or substantive science.

Exact rejected source identities and narrow headline classes fail closed before
paid work and publication. All other stories are judged on source evidence by
the existing selector and independent reader, not by keyword allowlists.
"""
from __future__ import annotations
import re
from urllib.parse import urlsplit
from .editorial_core_24 import field

REVISION = 'ctrl-technology-value-2420-v1'
RULE = (
    'ОБОВ’ЯЗКОВИЙ НОВИЙ ПРІОРИТЕТ CTRL+UA (2.4.20), вище старих ширших правил: '
    'Тематичність є обов’язковою: це канал про технології та суттєві нові наукові результати, а не загальнопізнавальні цікавинки. SlutWalk Miami без технологічного ядра — reject. '
    'PUBLISH лише коли центральний факт SOURCE — нова технологія, інженерне рішення, ШІ, робототехніка, '
    'автоматизація, космічна технологія, енергетика, нові матеріали, обчислення, кібербезпека '
    'з конкретним новим наслідком/механізмом, технологічна інфраструктура або справді нове змістовне '
    'наукове відкриття (новий результат, механізм чи вимірювання, що змінює знання). '
    'Назви, що саме стало новим, у lead_fact_uk, reason_uk і точному lead_evidence. '
    'Сама тема, бренд, вік тварини, рекорд довголіття, повернення птаха до гнізда, '
    'цікавий природний факт, звичайні спостереження, регулярне астрономічне явище, '
    'побутове здоров’я без нової науки, комп’ютерна довідка або порада, '
    'різниця між номінальною та доступною місткістю SSD, старий принцип роботи, '
    'дрібна функція чи типовий товар не є достатніми. REJECT off_topic/no_new_fact. '
    'Не вигадуй технологічну користь або новизну зі згадки про науковців, прилад чи комп’ютер. '
    'Не забороняй біологію, медицину, фізику, астрономію як галузі: справжні нові результати '
    'допустимі без вимоги світового прориву, сенсації, комерціалізації чи готового продукту. '
    'Позитивні приклади: відкриття давньої вулканічної системи, нова архітектура SSD, роботизоване дослідження, новий механізм старіння, '
    'нові дані космічної обсерваторії, запуск суперкомп’ютера для моделювання плазми. '
    'Не вимагай сенсації. За відсутності змістовної новизни відхиляй; графік публікацій не є причиною схвалювати слабку тему.'
)
_REVIEW_TOPIC = ('CTRL+UA: перевір центральний факт SOURCE незалежно від BRIEF/ANGLE. '
    'Допустима конкретна технологічна новизна, інженерний результат, інфраструктурна подія або суттєве нове наукове відкриття (зокрема геологія, біологія, медицина, астрономія). '
    'Не вимагай сенсації чи комерційного застосування. Ні: рекорд віку тварини, повернення до гнізда, побутова довідка, SSD місткість, звичайне явище або рутинний товар. '
    'Не вигадуй новизну. Втрата реального нового факту в POST — недолік копії, не теми.')
REVIEW_RULE = _REVIEW_TOPIC + (' Без новизни SOURCE: verdict=reject, lead=false, reason_uk почни NO_STORY:, issues містить точну унікальну цитату POST. Не ремонтуй тему.')
LEGACY_REVIEW_RULE = _REVIEW_TOPIC + ' Без новизни SOURCE: complete=false, reason починай NO_STORY:.'

# Owner-rejected #2589 and #2591. URL host AND path bound; not a source ban.
_EXACT = {
    ('newatlas.com', '/biology/world-oldest-wild-bird-wisdom'): 'SCIENCE_OWNER_REJECTED_ANIMAL_MILESTONE_2420',
    ('bgr.com', '/2341530/ssd-usable-capacity-vs-total-differences-explained'): 'SCIENCE_OWNER_REJECTED_EVERGREEN_SSD_2420',
}
_TITLES = {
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
