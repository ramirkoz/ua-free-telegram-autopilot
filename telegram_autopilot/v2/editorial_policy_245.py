"""2.4.5 narrow copy/temporal guard; no inference of dates or new topic exclusions."""
from __future__ import annotations
import re
from datetime import date
from .editorial_core_24 import field

TIME_RULE = ("Дата публікації джерела не є датою події. Визнач, що нового відбулося саме зараз: "
 "нова подія, результат, рішення, річниця, повторне оприлюднення або новий контекст. "
 "Історичні матеріали допустимі; стару реставрацію, реліз або дослідження не подавай як щойно здійснені. "
 "Якщо актуальний привід — річниця, почни з неї, збережи число і дату; стару подію датуй окремо. "
 "Не вигадуй дати: event_signature.date лише точна календарна дата події YYYY-MM-DD, інакше порожній рядок. "
 "Не підмінюй дату події датою публікації. Перевір імена, назви ігор/моделей, суми, одиниці, роки та статус; "
 "чутку, витік, прогноз і результат дослідження не перетворюй на підтверджений реліз або причинний висновок.")
VOICE_RULE = ("Не використовуй службові гачки «Незвичне тут», «Цікаве тут», «Цікавий момент», "
 "«Головне тут», «Особливість тут» на початку речення. Назви сам факт, а не пояснюй читачеві, що він цікавий. "
 "Не роздувай текст заради обсягу; збережи факти, імена, невизначеність і потрібну атрибуцію.")
POSITIVE = {
 'science': 'Схвалений власником приклад: конкретні фінансові проблеми будівництва AI-датацентрів, якщо є новий факт про технологічну інфраструктуру.',
 'creative': 'Схвалені власником приклади: можливий ремейк The Simpsons: Hit & Run (із невизначеністю), дослідження порожнечі думок під час неспання, дослідження ефекту канабісу на стрес (із результатом і обмеженнями). Це приклади тем, а не автоматичний дозвіл будь-якому тексту.'}
_HOOK = re.compile(r'(?iu)(?:^|(?<=[.!?\n])\s*)(?:незвичне тут|цікаве тут|цікавий момент|головне тут|особливість тут)\s*(?:[:—–-]|це\b)')
_ANNIV = re.compile(r'(?i)\b(?:marked|marks|celebrated|celebrates)\s+(?:its|the)\s+(\d{1,3})(?:st|nd|rd|th)\s+anniversary\s+on\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+(20\d{2})\b')
_RESTORED = re.compile(r'(?i)\b(?:cartoon|animated short|film)\b.*\brestor(?:ed|ation)\b')
_OLD_RESTORE = re.compile(r'(?i)\b(?:restoration|restored version)\b[^.!?\n]{0,260}\b(?:premiered|released|completed)\s+in\s+(?:[A-Za-z]+\s+)?(19\d{2}|20\d{2})\b')

def _unquoted(text):
    return re.sub(r'«[^»]*»|“[^”]*”|"[^"\n]*"', '', str(text or '')).strip()

def copy_issue(article, text):
    # Narrow guard for a confirmed current anniversary omitted from historical
    # restoration coverage. Do not require arbitrary historical dates or reject genre.
    from .editorial_policy_247 import copy_issue as copy_247
    if issue := copy_247(text): return issue
    value = _unquoted(text)
    raw = str(field(article,'raw_text'))[:8000]
    title = str(field(article,'title'))
    published = str(field(article,'source_published_at'))[:10]
    try: current_year = date.fromisoformat(published).year
    except ValueError: current_year = 0
    if current_year and _RESTORED.search(title):
        old = _OLD_RESTORE.search(raw)
        ann = _ANNIV.search(raw)
        if old and ann and int(old.group(1)) < current_year == int(ann.group(2)):
            # The anniversary number must be present with a natural anniversary phrase.
            n = re.escape(ann.group(1))
            if not re.search(rf'(?iu)\b{n}\s*(?:[-– ]?річч\w*|рок\w*)\b|\bрічниц\w*[^.!?]{{0,45}}\b{n}\b', value):
                return 'EDITORIAL_CURRENT_ANNIVERSARY_MISSING_245'
            lead = value.split('\n',1)[0][:240]
            if re.match(r'(?iu)^\s*(?:відновили|відреставрували|відреставровано|відновлено)\b', lead) and old.group(1) not in lead:
                return 'EDITORIAL_HISTORICAL_LEAD_245'
    if re.search(r'(?u)\b(?:перевірити|знайти|подивитися|переглянути|зареєструватися|прочитати|дізнатися)\s+(?:на|за|у|в)\s+(?:(?:Попросіть|Перевірте|Зверніться|Зазначте|Знайдіть|Обирайте|Збережіть|Поліція|Далі)\b|[.!?]|$)', value):
        return 'EDITORIAL_DANGLING_URL_246'
    if _HOOK.search(value): return 'EDITORIAL_ARTIFICIAL_HOOK_245'
    return ''

def selector_output_budget(wire_contract, provider, model, requested):
    # Only routes actually observed exhausting 1800 tokens without a complete
    # result. Direct support admission stays at its existing 1800 ceiling.
    if wire_contract == 'story_brief_24' and provider == 'openrouter' and str(model).casefold() in {
        'inclusionai/ling-3.0-flash','thinkingmachines/inkling-2-mini:tee','nvidia/nemotron-3.5-lightning'}:
        return max(int(requested), 3072)
    return requested
