"""Narrow owner feedback and source-owned regional recovery, no new AI calls."""
from __future__ import annotations
import re
from .compilation_2375 import field

_FAN = re.compile(r'(?iu)\b(?:fans?|fanbase|fandom|шанувальник\w*|фанат\w*)\b')
_PERSON = re.compile(r'(?iu)\b(?:creator|developer|streamer|youtuber|influencer|content creator|розробник\w*|творець|блогер\w*|стример\w*)\b')
_PRIVATE = re.compile(r'(?iu)\b(?:wife|husband|spouse|girlfriend|boyfriend|married|marriage|dating|personal life|private life|family|child|children|sexuality|дружин\w*|чоловік\w*|одруж\w*|особист\w*\s+житт\w*|сім[’ʼ\']\w*|дитин\w*|дітей)\b')
_DISCOVERY = re.compile(r'(?iu)\b(?:learn\w*|discover\w*|find\s+out|found\s+out|reveal\w*|stunned|shock\w*|surpris\w*|react\w*|respond\w*|дізнал\w*|з[’ʼ\']ясувал\w*|здив\w*|відреагувал\w*|розпові\w*)\b')
_EVENT = re.compile(r'(?iu)\b(?:wins?\s+\d+|winning\s+\d+|world record|fundrais\w*|donat\w*|lawsuit|court|launch\w*|release\w*\s+(?:a|new|his|her)\b|пожертв\w*|рекорд\w*|суд\w*|перемог\w*|запуст\w*)\b')

def creative_reason(article):
    title = field(article,'title')
    # Require the headline itself to identify the fandom/private-life hook.
    # Do not blacklist names, publishers, gaming or family-related research.
    if all(p.search(title) for p in (_FAN,_PERSON,_PRIVATE,_DISCOVERY)) and not _EVENT.search(title):
        return 'CREATIVE_NICHE_PRIVATE_LIFE_GOSSIP_2383'
    return ''

GUIDANCE = ('ПРОДАНО! 2.3.83: REJECT побутові подробиці приватного життя нішевих авторів, '
            'розробників, блогерів та реакції їхніх фанатів, якщо самостійна подія відсутня. '
            'Ім’я, відоме фанатам, не є гачком. Не забороняй ігри, культуру чи людські історії: '
            'незвичайне досягнення, наприклад 22 перемоги поспіль, що відкрили предмет усім гравцям, є допустимим.')

# Narrow participation-only gallery; preserve actual award, exhibition, results,
# new service, raised funds and other independently reported outcomes.
_GALLERY = re.compile(r'(?iu)\b(?:дитяч\w*\s+малюнк\w*|малюю\s+перемогу)\b')
_PRAISE = re.compile(r'(?iu)\b(?:дякуємо|цінуємо|вдячност\w*|творчіст\w*|мрі\w*)\b')
_RESULT = re.compile(r'(?iu)\b(?:переможц\w*|нагород\w*|виставк\w*|відкри\w*|зібра\w*\s+\d+|переда\w*\s+\d+|\d+\s+(?:дітей|робіт|малюнків|гривень|грн)|конкурс\w*\s+заверш\w*)\b')

def regional_reason(article):
    raw = field(article,'raw_text')
    if raw and _GALLERY.search(raw) and _PRAISE.search(raw) and not _RESULT.search(raw):
        return 'MONITORING_PARTICIPATION_GALLERY_NO_RESULT_2383'
    return ''

# Source-specific scope, not inferred geography. Distinguish civilian damage
# report explicitly located in Zaporizhzhia from an expressly occupied-city
# military-unit report in Berdiansk; other place combinations remain unchanged.
_CIVIL = re.compile(r'(?iu)\b(?:житлов\w*\s+(?:фонд\w*|будин\w*)|цивільн\w*\s+інфраструктур\w*)\b')
_OCCUPIED = re.compile(r'(?iu)\b(?:окупован\w*\s+бердянськ\w*|бердянськ\w*\s+[^.!?]{0,35}окупован\w*)\b')
_MILITARY = re.compile(r'(?iu)\b(?:підрозділ\w*|збройн\w*\s+сил\w*)\b')
_ZP = re.compile(r'(?iu)\b(?:запоріжжя|запоріжжі)\b|запоріжжя(?=[А-ЯІЇЄҐ])')

def distinct_scope(a,b):
    def civil(t): return bool(_CIVIL.search(t) and _ZP.search(t) and not _OCCUPIED.search(t))
    def military(t): return bool(_OCCUPIED.search(t) and _MILITARY.search(t) and not _CIVIL.search(t))
    return (civil(a) and military(b)) or (civil(b) and military(a))

# An official source-owned evidence submission service is not a request to
# return someone's lost documents. Require all independent evidence markers.
def evidence_service(text):
    return bool(re.search(r'(?iu)\b(?:реєстр\w*\s+збитків|комісі\w*\s+оон)\b',text)
        and re.search(r'(?iu)\b(?:додати\s+(?:докази|матеріали)|подати\s+(?:матеріали|свідчення)|приймає\s+свідчення)\b',text)
        and re.search(r'(?i)https://(?:ukraine\.un\.org|diia\.gov\.ua)/',text)
        and not re.search(r'(?iu)\b(?:поверніть|віддам|шукаємо\s+власник\w*|допоможіть\s+знайти|на\s+ім[’\']я)\b',text))

# Extract a complete, original, short official report. Remove only known
# donor boilerplate and format original bullet separators. Do not add facts.
_REPORT = re.compile(r'(?iu)^\s*муніципальна\s+варта\s+підбиває\s+підсумки\s+тижня\s*(?=інспектори\s+склали)')
_COUNT = re.compile(r'(?iu)^інспектори\s+склали\s+(\d+)\s+адміністративн\w*\s+протокол\w*\s*:')
_ROW = re.compile(r'(?iu)^([а-яіїєґ’\'-]+(?:\s+і\s+[а-яіїєґ’\'-]+)?\s+район(?:и)?)\s*[—–-]\s*(по\s+)?(\d+)$')

def exact_civic_report(article):
    raw=field(article,'raw_text')
    m=_REPORT.match(raw)
    if not m: return ''
    raw=raw[m.end():]
    # Require an explicit attribution boundary, not arbitrary truncation.
    tail=re.search(r'(?iu)~\s*запорізька\s+міська\s+рада\s*:',raw)
    if not tail: return ''
    body=raw[:tail.start()].strip()
    head=_COUNT.match(body)
    if not head or '▪' not in body: return ''
    parts=re.split(r'(?iu)(?=Також\s+інспектори\b)',body,maxsplit=1)
    if len(parts)!=2 or not parts[1].endswith('.'): return ''
    pieces=[p.strip() for p in parts[0][head.end():].split('▪️') if p.strip()]
    rows=[_ROW.fullmatch(p) for p in pieces]
    if len(rows)<2 or not all(rows): return ''
    if len({r[1].casefold() for r in rows})!=len(rows): return ''
    total=sum(int(r[3])*(2 if r[2] and ' і ' in r[1].casefold() else 1) for r in rows)
    if total!=int(head[1]): return ''
    if any(r[2] and ' і ' not in r[1].casefold() for r in rows): return ''
    # The source explicitly names the institution and attribution. No location
    # or period inferred from the channel. Original facts preserved verbatim.
    return ('Муніципальна варта підбиває підсумки тижня. '
            +body[:head.end()-1]+'.\n\n'+'.\n'.join(pieces)+'.\n\n'+parts[1].strip()
            +' Повідомляє Запорізька міська рада.')
