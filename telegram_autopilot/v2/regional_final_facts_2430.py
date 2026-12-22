"""High-precision source-only final-result admission for channel 3.

No status of a queue or meeting alone makes a local news item. Do not infer
an outcome from generated text, a date, a plan or an invitation.
"""
import re
from .editorial_core_24 import field

FLAGS = re.I | re.U
NOTICE = re.compile(r"\b(?:оголошення|запрошу(?:ємо|ють|є)|реєстраці\w*\s+(?:відкрита|триває|розпочалася|за\s+посиланням)|"
    r"зареєструй\w*|реєструй\w*|реєстрація\s+на|оголош\w*\s+(?:про\s+)?(?:набір|конкурс|прийом|реєстраці\w*)|"
    r"відбудеть\w*|відбудут\w*|пройде|пройдуть|анонс\w*|(?:відкриють|відкриється|проведуть|проведуться|проведено\s+буде)\s+(?:виставк\w*|захід|заход\w*|концерт\w*|фестивал\w*|зустріч\w*|конференці\w*)|(?:завтра|сьогодні)\s+буде\s+(?:змінено|обмежено|перекрито)\s+(?:маршрут\w*|рух\w*)|запланован\w*\s+(?:захід|зустріч|виставк\w*|концерт|вебінар))\b", FLAGS)
ONLINE = re.compile(r"\b(?:вебінар\w*|онлайн[-– ]?(?:захід|зустріч|конференці\w*|нарад\w*|урок\w*|лекці\w*|семінар\w*|тренінг\w*|форум\w*|засідан\w*)|"
    r"(?:захід|зустріч|конференці\w*|нарад\w*|урок\w*|лекці\w*|семінар\w*|тренінг\w*|форум\w*|засідан\w*)\s+(?:в\s+|у\s+)?(?:форматі\s+)?онлайн)\b", FLAGS)
BRIDGE = re.compile(r"\b(?:міст(?:и)?|мост(?:а|у|ом|і|ів|ами|ах|ові)?|гребл\w*|переправ\w*)\b", FLAGS)
STATUS = re.compile(r"\b(?:відкри\w*|відкрит\w*|закри\w*|закрит\w*|перекри\w*|перекрит\w*|віднов\w*\s+(?:рух|проїзд)|"
    r"рух\s+(?:віднов\w*|зупин\w*|обмеж\w*|перекри\w*)|реверс\w*|затор\w*|проїзд\s+(?:дозвол\w*|заборон\w*))\b", FLAGS)
DURABLE = re.compile(r"\b(?:(?:завершили|завершено|завершив|завершила|закінчили|закінчено)\s+(?:капітальн\w*\s+)?(?:ремонт\w*|реконструкці\w*|будівництв\w*)|"
    r"(?:ремонт\w*|реконструкці\w*|будівництв\w*)\s+(?:завершено|завершили|закінчено|закінчили)|відбудували|відбудовано|відремонтували|відремонтовано|збудували|збудовано|"
    r"ввели\s+в\s+експлуатаці\w*)\b", FLAGS)
# Material implemented/adopted outcome, not 'discussed', 'planned', or
# 'will be delivered'. Scope to a sentence so an announcement cannot itself
# constitute the result. Existing source/locality/verification gates still run.
RESULT = re.compile(r"\b(?:ухвалил\w*|ухвалено|затвердил\w*|затверджено|прийнял\w*\s+рішення|"
    r"підписал\w*\s+(?:угод\w*|договір)|підписано\s+(?:угод\w*|договір)|виділил\w*|виділено|"
    r"передал\w*|передано|отримал\w*|отримано|виплатил\w*|виплачено|"
    r"відкрили\s+(?:центр|школ\w*|лікарн\w*|амбулаторі\w*|музей|виставк\w*)|виборол\w*|здобул\w*|"
    r"відновили\s+(?:водопостачан\w*|електропостачан\w*|опален\w*)|"
    r"ліквідувал\w*|ліквідовано|підтвердил\w*\s+наслідк\w*)\b", FLAGS)
OBJECT = re.compile(r"\b(?:бюджет\w*|програм\w*|фінансуван\w*|кошт\w*|грив\w*|угод\w*|договір|"
    r"житл\w*|будин\w*|ремонт\w*|реконструкці\w*|допомог\w*|обладнан\w*|транспорт\w*|"
    r"школ\w*|центр\w*|лікарн\w*|амбулаторі\w*|укритт\w*|пільг\w*|виплат\w*|"
    r"медал\w*|водопостачан\w*|електропостачан\w*|опален\w*|наслідк\w*|пожеж\w*|компенсаці\w*|\d+)\b", FLAGS)

TRAFFIC = re.compile(r"\b(?:рух\w*|проїзд\w*|автотранспорт\w*|воді\w*|затор\w*|реверс\w*|транспорт\w*|перекрит\w*)\b",FLAGS)
# Exact adjacent bridge-status phrase, or same sentence explicit traffic.
BRIDGE_TOGGLE = re.compile(r"\b(?:міст|мости|мост\w*|гребл\w*|переправ\w*)\s+(?:щойно\s+|тимчасово\s+|повністю\s+|було\s+)?(?:відкри\w*|закри\w*|перекри\w*)\b|"
    r"\b(?:відкри\w*|закри\w*|перекри\w*)\s+(?:щойно\s+|тимчасово\s+|повністю\s+)?(?:міст|мости|мост\w*|гребл\w*|переправ\w*)\b", FLAGS)
OFFLINE_RESULT = re.compile(r"\b(?:провели|проведено|відбулася|відбувся|відбулися|завершився|завершилася)\b[^.!?\n]{0,100}\b(?:виставк\w*|концерт\w*|інтенсив\w*|фестивал\w*|змаган\w*|екскурсі\w*)\b", FLAGS)
def bridge_status(value):
    return bool(BRIDGE_TOGGLE.search(value) or any(BRIDGE.search(part) and STATUS.search(part) and TRAFFIC.search(part)
        for part in re.split(r"[.!?\n;]+",value)))

def _result(source):
    return any((RESULT.search(part) and OBJECT.search(part) or DURABLE.search(part))
               and not NOTICE.search(part)
               for part in re.split(r"[.!?\n;]+", source))

# Narrow contradiction: completed event explicitly set in the evening of the
# source publication day, while trusted timezone-aware source timestamp is morning.
# Do not infer dates from delivery time, repair dates or flag unrelated schedules.
_EVENING = re.compile(r"(?iu)\b(?:ввечері|увечері|надвечір|ввечорі|у вечірні години)\s+(\d{1,2})\s+(січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)\b|\b(\d{1,2})\s+(січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня)\s+(?:ввечері|увечері|надвечір|ввечорі|у вечірні години)\b")
_PAST = re.compile(r"(?iu)\b(?:відбул[аои]ся|відбувся|сталося|стався|сталася|зафіксували|зафіксовано|завершили|завершено|провели|проведено|передали|отримали|відкрили|підписали|ухвалили|затвердили)\b")

def future_completion(article, value):
    from .editorial_integrity_2377 import _stamp
    from .regional_daily_event_231 import _MONTHS
    from zoneinfo import ZoneInfo
    stamp = _stamp(article)
    if stamp is None:
        return False
    local = stamp.astimezone(ZoneInfo("Europe/Kyiv"))
    # A morning cutoff avoids ambiguity about what exactly counts as evening.
    if local.hour >= 12:
        return False
    for sentence in re.split(r"[.!?\n;]+", str(value or "")[:4000]):
        if not _PAST.search(sentence):
            continue
        for m in _EVENING.finditer(sentence):
            day, month = (m[1], m[2]) if m[1] else (m[3], m[4])
            if int(day) == local.day and _MONTHS.get(month.casefold()) == local.month:
                return True
    return False


def source_reason(article, text=""):
    title = str(field(article, "title")).strip()
    raw = str(field(article, "raw_text")).strip()
    source = title + "\n" + raw[:4000]
    lead = title + "\n" + raw[:900]
    if future_completion(article, source):
        return "MONITORING_SOURCE_CHRONOLOGY_2430"
    if text and future_completion(article, text):
        return "MONITORING_COPY_CHRONOLOGY_2430"
    durable = bool(DURABLE.search(source))
    if bridge_status(lead) and not durable:
        return "MONITORING_TRANSIENT_BRIDGE_2430"
    has_result = _result(source)
    if ONLINE.search(lead) and not has_result:
        return "MONITORING_ONLINE_EVENT_2430"
    if NOTICE.search(lead) and not (has_result or (OFFLINE_RESULT.search(source) and not ONLINE.search(lead))):
        return "MONITORING_ANNOUNCEMENT_2430"
    # A confirmed decision is eligible but an AI-generated invitation as the
    # actual story is not. Incidental details do not suppress a real outcome.
    final_lead = str(text or "").strip().split("\n", 1)[0][:600]
    if final_lead:
        if bridge_status(final_lead) and not durable:
            return "MONITORING_TRANSIENT_BRIDGE_2430"
        if (NOTICE.search(final_lead) or ONLINE.search(final_lead)) and not _result(final_lead):
            return "MONITORING_ANNOUNCEMENT_COPY_2430"
    return ""
