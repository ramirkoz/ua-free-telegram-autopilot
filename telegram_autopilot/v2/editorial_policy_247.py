"""Explicit owner judgments. No network, learned-model authority or private corpus."""
import re
from urllib.parse import urlsplit
from .editorial_core_24 import field

CREATIVE_SELECTION = ('Незвичайність сама не є цінністю. Ні: рибалка пив піт після нападу бджіл; приватне життя автора Undertale. '
    'Так: 22 перемоги Fortnite заради молота Тора, перший трейлер Vought Rising. Не забороняй людські історії, ігри чи психологію як жанри.')
CREATIVE_REVIEW = ('Незвичайність сама не є цінністю: рибалка пив піт після нападу бджіл — reject; '
    'цікава ідея, результат, культурна подія — допустимі.')
COPY_GUIDANCE = ('Не вставляй службові застереження «це його твердження, не незалежне вимірювання». '
    'Передавай невизначеність природно: «За словами X, ...», «X оцінює ...». '
    'Не повторюй атрибуцію, не перелічуй зайві віки та імена. Зберігай істотні обмеження досліджень.')
_REJECT_TITLE = re.compile(r'(?iu)\b(?:man|fisherman|angler)\b.*\b(?:mountain\w*|stranded|lost)\b.*\b(?:sweat|perspiration)\b.*\b(?:bees?|bee.attack)\b')
_REJECT_SLUG = 'man-lost-in-mountains-for-three-days-drinks-his-own-sweat-to-survive-after-being-attacked-by-bees-3435746'
_CAVEAT = re.compile(r'(?iu)\bце\s+(?:його|її|їхнє|їхнє власне|власне)\s+твердження\s*[,;—–-]\s*(?:а\s+)?не\s+(?:незалежн\w*\s+)?(?:вимірювання|перевірка|підтвердження)\b')
_AGE = re.compile(r'(?u)\b[А-ЯІЇЄҐ][а-яіїєґ’\-]+(?:\s+[А-ЯІЇЄҐ][а-яіїєґ’\-]+){1,2},\s*\d{1,3}\s*(?:рік|роки|років),\s*(?:відокремилися|вирушили|пішли|звернулися|знайшли|повідомили|розповіли)\b')

def source_reason(role, article):
    if role != 'creative': return ''
    for k in ('canonical_source_url','source_url'):
        try:
            url = urlsplit(str(field(article,k)))
            if (url.hostname or '').lower().removeprefix('www.') == 'dexerto.com' and url.path.rstrip('/').endswith('/'+_REJECT_SLUG):
                return 'CREATIVE_OWNER_REJECTED_SURVIVAL_CURIOSITY_247'
        except ValueError: pass
    if _REJECT_TITLE.search(str(field(article,'title'))): return 'CREATIVE_OWNER_REJECTED_SURVIVAL_CURIOSITY_247'
    return ''

def copy_issue(text):
    value = re.sub(r'«[^»]*»|“[^”]*”|"[^"\n]*"','',str(text or ''))
    if _CAVEAT.search(value): return 'EDITORIAL_INTERNAL_CAVEAT_247'
    if _AGE.search(value): return 'EDITORIAL_AGE_APPOSITION_247'
    return ''
