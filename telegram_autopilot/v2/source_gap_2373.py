"""Reader-facing source-gap boilerplate is not news."""
import re
GAP=re.compile(r'(?iu)\b(?:у\s+(?:наведеній\s+інформації|повідомленні|матеріалі|статті|джерелі)\s+не\s+(?:вказан\w*|уточнен\w*|уточню\w*|зазначен\w*|повідомл\w*|наведен\w*)|(?:джерело|матеріал)\s+не\s+містить\s+(?:подробиць|деталей|інформації))')
GUIDANCE="Не описуй відсутні у джерелі деталі («у повідомленні не вказано», «у наведеній інформації не уточнюють»). Передай лише змістовні підтверджені факти. Зберігай важливу реальну невизначеність та атрибуцію; не вигадуй відсутні факти."
from .editorial_integrity_2380 import GUIDANCE as PLACEHOLDER_GUIDANCE
GUIDANCE += " " + PLACEHOLDER_GUIDANCE
def issue(text):
    from .editorial_integrity_2380 import placeholder_issue
    if reason := placeholder_issue(text): return reason
    return 'SOURCE_GAP_2373: службовий коментар про відсутні дані' if GAP.search(text or '') else ''
def clean_tail(text,minimum):
    # Only remove a complete terminal sentence with no factual assertion.
    # Leave quoted content and sentences with numbers or substantive uncertainty intact.
    from .editorial_integrity_2380 import remove_empty_attribute_tail
    s=str(text or '').strip()
    repaired=remove_empty_attribute_tail(s)
    if repaired!=s and len(repaired)>=minimum: s=repaired
    m=re.search(r'(?:[.!?]\s+)([^.!?]+[.!?])$',s)
    if not m or not GAP.search(m.group(1)): return s
    tail=m.group(1)
    if re.search(r'\d|[«»"]|підозр|розслідуван|підтвердж|попередн',tail,re.I): return s
    if not re.search(r'(?iu)^(?:у\s+(?:наведеній інформації|повідомленні|матеріалі|статті|джерелі)\s+не\s+|хто саме |хто\s+|чи\s+|коли\s+|де\s+)',tail.strip()): return s
    rest=s[:m.start(1)].rstrip()
    return rest if len(rest)>=minimum else s
def missing_local_context(article):
    from .event_memory import _v
    if _v(article,'channel_id')!='3': return ''
    t=_v(article,'raw_text').split('Ми в')[0]
    if re.search(r'(?iu)\b(?:хтось|невідомі)\s+(?:поріза[вл]\w*|пошкоди[вл]\w*|знищи[вл]\w*|розби[вл]\w*)',t) and re.search(r'(?iu)стенд\w*\s+пам',t):
        if not (re.search(r'(?iu)запорі|\b(?:громад\w*|район\w*|вулиц\w*|вул\.)',t) or re.search(r'\b(?i:у|в|біля|поблизу)\s+[А-ЯІЇЄҐ][а-яіїєґ-]{3,}',t)):
            return 'SOURCE_CONTEXT_2373: не встановлено місце події'
    return ''
