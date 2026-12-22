"""Owner copy boundary: only approved paid writers, diagnostics are not copy."""
from __future__ import annotations
import math
import re
import unicodedata
from .cost_quality_232 import COPY_MODELS

REVISION = 'writing-quality-2416'
COPY_PURPOSES = frozenset({'writer','final_editor','rewrite','complex_rewrite'})
WRITING_RULE = ('Розповідай новину, а не перекладай абзаци джерела. Спочатку конкретна подія '
 'і результат, далі пояснення та необхідні подробиці в логічному порядку. '
 'Не переосмислюй англійські складені означення як факти про людей: a father-and-son high school engineering project — шкільний інженерний проєкт батька й сина, а не твердження, що обоє школярі. Не приписуй професію, вік чи статус без доказу. ' 
 'Не губи підмети, сполучники, адреси та необхідні для дії посилання. '
 'Уникай кальок «чоловік у 60-х», «цеглинний двигун», «хвилевідна кавіті»: '
 'вживай природні українські відповідники й пояснюй незнайомий термін. '
 'Оновлення події має назвати саму подію та місце за джерелом. '
 'Не додавай службових коментарів, іншомовних уламків або зайвих пересторог; '
 'зберігай істотні факти, цифри, атрибуцію, невизначеність і хронологію. '
 'Без «Точну дату відкриття школи джерело не вказує». '
 'Істотну невизначеність, дату чи строк '
 'передай природно: «Дату запуску ще не оголосили», «Терміни виплат поки невідомі».')


def paid_copy_identity(provider, model):
    return provider == "openrouter" and model in COPY_MODELS


def paid_copy_slot(slot, row):
    """Exact model and positive known tariff, no free/manual fallback."""
    return (paid_copy_identity(slot.provider, slot.model) and row is not None
            and not row.free and all(math.isfinite(x) and x > 0 for x in
                                     (row.prompt_price, row.completion_price)))


# Standalone source-meta caveat, not material uncertainty or real attribution.
_META_DATE = re.compile(r'(?iu)(?:^|(?<=[.!?\n])\s*)точн\w*\s+дат\w*\s+(?:відкриття|створення|заснування|проведення|початку)\b[^.!?\n]{0,100}\b(?:джерело|стаття|матеріал)\s+не\s+(?:вказує|зазначає|уточнює|називає|повідомляє)\s*(?:[.!?]|$)')

def copy_issues(text, source=''):
    text = str(text or '')
    source = str(source or '')
    from .editorial_style_2421 import hard_issues, repeated_sentence_2422
    issues = list(hard_issues(text,source))
    if issue:=repeated_sentence_2422(text): issues.append(issue)
    unquoted = re.sub(r'«[^»]*»|“[^”]*”|"[^"\n]*"', '', text)
    if _META_DATE.search(unquoted):
        issues.append('COPY2417_INTERNAL_DATE_CAVEAT')
    # Allow Latin names/units and Cyrillic prose. Other scripts are allowed only
    # as an exact source-owned token (e.g. Japanese names or a quoted slogan).
    for word in re.findall(r'[^\W\d_]+', text, re.UNICODE):
        if any(c.isalpha() and not unicodedata.name(c,'').startswith(('LATIN','CYRILLIC','GREEK')) for c in word):
            if word not in source:
                issues.append('COPY2416_FOREIGN_SCRIPT')
                break
    if re.search(r'(?iu)\b(?:на|у|в|до|з|із|через|за)\s+(?:та|і|й|або)\s+(?:візьм\w*|перевір\w*|натисн\w*|зверн\w*|подай\w*|перейд\w*|отрима\w*)',text):
        issues.append('COPY2416_MISSING_LINK_OR_OBJECT')
    if re.search(r'(?iu)\b(?:чоловік|жінка|пацієнт|пацієнтка)\s+у\s+\d{2}[-–]х\b',text):
        issues.append('COPY2416_AGE_CALQUE')
    if re.search(r'(?iu)\b(?:хвилевідн\w*\s+кавіті|цеглинн\w*\s+V\d|вологість\s+імітація\s+поту)\b',text):
        issues.append('COPY2416_LITERAL_CALQUE')
    return tuple(issues)


def diagnostics(review):
    """Never transmit the reviewer's replacement prose to the writer."""
    return {'reason': review['reason_uk'], 'checks': review['checks'],
            'issues': [{k: i[k] for k in ('type','quote','evidence') if k in i} for i in review['issues']]}
