"""Owner policy 2.4.4. Source-only vetoes and final-copy checks; no network."""
import re
from .editorial_core_24 import field

REGIONAL = ("ГРОМАДИ не є сервісом оперативних сповіщень. REJECT усі миттєві статуси навіть від офіційного джерела: "
 "тривога/відбій, рух загроз, перші повідомлення про вибухи, затори, реверс, відкриття/перекриття/відновлення руху, "
 "короткочасні відключення й щоденні оперативні графіки. Дозволено підтверджені наслідки, завершені події, "
 "довгострокові інфраструктурні зміни та ухвалені рішення; не публікуй анонси, запрошення, онлайн-заходи як подію. Результат ремонту, а не поточна проїзність мосту.")
from .editorial_policy_2420 import RULE as SCIENCE
CREATIVE = ("Для ПРОДАНО! потрібен конкретний цікавий неспеціалісту факт, оригінальна ідея або виразний сюжет. "
 "Невдалий жарт журналіста в інтерв’ю з 13 журналістами про наукову комунікацію — REJECT: це вузька професійна довідка. "
 "Не відсікай психологію, цікаві дослідження поведінки, дизайн, справді незвичайні продукти, історичні рекорди, трейлери або автомобільні розслідування як жанри.")
VOICE = ("Пиши самостійним голосом редакції. Без загальних посилань «за матеріалом», «у матеріалі йдеться», «як зазначається у статті», "
 "«за інформацією джерела», «автор статті повідомляє». Посилання на першоджерело вже є у футері. "
 "Збережи змістовну атрибуцію конкретних заявників, дослідників, оцінок та непідтверджених тверджень; не видавай їх за доведені факти. "
 "Не перетворюй пост на реферат методології: залиш істотні для висновку обмеження, центральний факт та його контекст.")

def guidance(role):
    return {'regional':REGIONAL,'science':SCIENCE,'creative':CREATIVE}.get(role,'')

_ROAD = r'(?:міст(?:ом|а|у|і|и|ів|ами)?|мост\w*|дорог\w*|автошлях\w*|вулиц\w*|проїзд\w*|транспорт\w*|трас\w*|перехрест\w*)'
_MOVE = r'(?:рух\w*|проїзд\w*)'
_STATUS = r'(?:відкр\w*|закри\w*|перекри\w*|віднов\w*|обмеж\w*|зупин\w*|розпоч\w*|припин\w*)'
_TRAFFIC = re.compile(rf'(?iu)\b(?:реверсивн\w*\s+рух\w*|реверс\w*|затор\w*|тягнучк\w*)\b|\b{_STATUS}\b[^.!?\n]{{0,45}}\b{_MOVE}\b|\b{_MOVE}\b[^.!?\n]{{0,75}}\b{_STATUS}\b|\b(?:відкр\w*|закри\w*|перекри\w*)\s+(?:для\s+руху\s+)?(?:міст(?:а|ом|у|и|ів|ами)?|мост\w*|дорог\w*|автошлях\w*|трас\w*|вулиц\w*)\b|\b(?:міст(?:а|ом|у|и|ів|ами)?|мост\w*|дорог\w*|автошлях\w*|трас\w*|вулиц\w*)\s+(?:було\s+)?(?:відкрито|закрито|перекрито)\b')
_DURABLE = re.compile(r'(?iu)\b(?:капітальн\w*\s+ремонт\w*|реконструкці\w*|будівництв\w*|збудува\w*|нов\w*\s+міст\w*|на\s+постійній\s+основі|постійн\w*\s+(?:маршрут\w*|схем\w*)|до\s+кінця\s+(?:місяця|року)|на\s+(?:кілька\s+)?(?:тижн\w*|місяц\w*)|на\s+\d+\s+(?:тижн\w*|місяц\w*)|щонайменше\s+\d+\s+дн\w*)\b')
_NOW = re.compile(r'(?iu)\b(?:реверсивн\w*|реверс\w*|затор\w*|тягнучк\w*|щойно|наразі|зараз|тимчасово|до\s+\d{1,2}[:.]\d{2}|на\s+(?:\d+\s+)?(?:годин\w*|хвилин\w*))\b')
_UTILITY = re.compile(r'(?iu)\b(?:відключ\w*|знеструм\w*|без\s+(?:світла|води|газу|тепла|опалення|електропостачання|водопостачання)|відсутн\w*\s+(?:вод\w*|світл\w*|електро\w*)|віднов\w*\s+(?:подач\w*|електро\w*|водопостачан\w*|газопостачан\w*))\b')
_SCHEDULE = re.compile(r'(?iu)\b(?:графік\w*|черг\w*|годин\w*|сьогодні|завтра|аварійн\w*|погодинн\w*|стабілізаційн\w*|до\s+\d{1,2}[:.]\d{2})\b')
_DAILY_SCHEDULE = re.compile(r'(?iu)\b(?:графік\w*\s+(?:погодинн\w*\s+)?відключ\w*|гпв|графік\w*\s+(?:світла|електропостачання|знеструмлень))\b')
_ALERT = re.compile(r'(?iu)^\W*(?:(?:повітрян\w*\s+)?тривога|відбій(?:\s+тривоги)?|(?:чути|чутно|пролунал\w*)\s+вибух\w*|(?:бпла|шахед\w*|ракет\w*|каб\w*|дрон\w*)\s+(?:на|над|у\s+бік|в\s+бік|курс\w*|летить|рухаєть\w*))\b')
_ACTIVE = re.compile(r'(?iu)\b(?:оголошено|оголосил\w*|триває|скасовано)\s+(?:повітрян\w*\s+)?тривог\w*|\b(?:повітрян\w*\s+)?тривог\w*\s+(?:оголошено|триває|скасовано)|\b(?:бпла|дрон\w*|ракет\w*|шахед\w*|каб\w*)\b[^.!?\n]{0,60}\b(?:летить|летять|рухаєть\w*|рухають\w*|курс\w*)\b|\b(?:чути|чутно|щойно\s+пролунав\w*)\s+вибух\w*')
# Allow an actual completed consequence; NOT a claim of traffic status by itself.
_RESULT = re.compile(r'(?iu)\b(?:загинул\w*|поранен\w*|травмован\w*|зруйнован\w*|пошкоджен\w*|ліквідован\w*|завершил\w*\s+(?:ремонт\w*|будівництв\w*|реконструкці\w*)|відремонтувал\w*)\b')

def regional_reason(article, text=''):
    from .regional_final_facts_2430 import source_reason as final_facts
    if issue := final_facts(article, text): return issue
    from .regional_context_2410 import source_reason as context_reason, copy_issue as context_copy
    if issue := (context_copy(article,text) if text else context_reason(article)): return issue
    title=str(field(article,'title')).strip()
    raw=str(field(article,'raw_text')).strip()
    # Use the source lead for durable context, but never let it exempt a live alert.
    source=title+'\n'+raw[:1000]
    # Explicit electricity schedules are operational even when Telegram
    # concatenates GPV with the first numbered group or omits "відключення".
    from .editorial_integrity_2382 import operational_power_table_signal
    if operational_power_table_signal(article): return 'MONITORING_OPERATIONAL_UTILITY_244'
    durable=bool(_DURABLE.search(source))
    result=bool(_RESULT.search(source))
    consequential_energy = bool(re.search(r'(?iu)\b(?:МАГАТЕ|ЗАЕС|атомн\w*\s+станці\w*)\b',source) and re.search(r'(?iu)\b(?:переговор\w*|домов\w*|угод\w*|заяв\w*|місія|інспекц\w*|співпрац\w*)\b',source))
    for value in (title, raw[:700], str(text or '')[:500]):
        if not value: continue
        if _ALERT.search(value) or _ACTIVE.search(value): return 'MONITORING_OPERATIONAL_ALERT_244'
        if _TRAFFIC.search(value) and (re.search(rf'(?iu)\b{_ROAD}\b', value) or _NOW.search(value)):
            if _NOW.search(value) or not (durable or result):
                return 'MONITORING_OPERATIONAL_TRAFFIC_244'
        if _DAILY_SCHEDULE.search(value) and not durable:
            return 'MONITORING_OPERATIONAL_UTILITY_244'
        if _UTILITY.search(value):
            if _SCHEDULE.search(value) and not (consequential_energy or (durable and not _NOW.search(value))):
                return 'MONITORING_OPERATIONAL_UTILITY_244'
            if not (durable or result or consequential_energy): return 'MONITORING_OPERATIONAL_UTILITY_244'
    return ''

def source_reason(role, article):
    from .editorial_policy_2420 import source_reason as owner_2420
    if reason := owner_2420(role, article): return reason
    from .editorial_policy_2415 import source_reason as owner_2415
    if reason := owner_2415(role, article): return reason
    from .editorial_policy_247 import source_reason as owner_247
    if reason := owner_247(role, article): return reason
    if role=='regional':
        from .newsdesk_2429 import source_issue
        return regional_reason(article) or source_issue(role,article)
    title=str(field(article,'title'))
    # Concrete observed false positives, not publisher- or genre-wide exclusions.
    if role=='creative' and re.search(r'(?iu)journalist.{0,40}joke.{0,100}predicting the future.{0,100}(?:backfired|science reporting)',title):
        return 'CREATIVE_NICHE_NO_STORY_244'
    if role=='science' and re.search(r'(?iu)\b(?:uber|lyft)\b.{0,100}\b(?:charg\w*|pay\w*)\b.{0,100}\b(?:app|application)\b',title) and not re.search(r'(?iu)\b(?:new battery|charging technology|breakthrough|prototype|wireless charging)\b', title):
        return 'SCIENCE_ROUTINE_SERVICE_244'
    return ''

_META = re.compile(r"(?iu)(?:^|(?<=[.!?\n])\s*|(?<=,)\s*)(?:за\s+(?:матеріалом|інформацією\s+джерела|даними\s+(?:матеріалу|статті|джерела))\s*,|(?:у|в)\s+(?:матеріалі|статті)\s+(?:йдеться|ідеться|зазначається|повідомляється|описано)\b|як\s+(?:зазначається|повідомляється|пишуть)\s+(?:у|в)\s+(?:статті|матеріалі|джерелі)\s*,|автор\w*\s+(?:статті|матеріалу)\s+(?:повідомля\w*|зазнача\w*|пиш\w*)\b)")

def voice_issue(text):
    # Do not blindly strip attribution; preserve quotations and meaning. Block or repair through existing gate.
    value=re.sub(r'«[^»]*»|“[^”]*”|"[^"\n]*"', '', str(text or '')).strip()
    return 'EDITORIAL_META_ATTRIBUTION_244' if _META.search(value) else ''
