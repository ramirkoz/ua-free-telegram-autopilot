"""Bounded creative recovery: evidence for a second opinion, never auto-publish."""
import re
from .compilation_2375 import field
from .editorial_integrity_2384 import _ADDRESS, _body

GUIDANCE = ('ПРОДАНО! 2.3.85: сам твір може бути інформаційним приводом. '
    'Незвичайний візуальний світ, конкретна авторська техніка, рухома інсталяція, '
    'предмет, який створює ілюзію руху, алгоритмічно змінні рукописні цифри, '
    'фотореалістична 3D-графіка без генеративного ШІ можуть бути цікавими '
    'широкій аудиторії самі по собі. Не вимагай від них окремої події, відкриття, '
    'рекорду, практичної користі, відомого автора чи продажу. Одна авторська '
    'серія з виразною спільною ідеєю не є добіркою незалежних товарів. '
    'Поясни конкретний візуальний ефект, механізм або задум на підставі джерела. '
    'Звичайний профіль без такої ідеї, каталог, прайс, корпоративна угода '
    'і фанатські плітки залишаються REJECT. Не вигадуй вау-факт.')

# Title/body evidence jointly identify a work, not mere adjective or brand.
# Ignore downstream recommendation cards. Only a second selector can approve.
_TAIL = re.compile(r'(?i)\b(?:more inspiring stories|what to read next|related stories|if you want more awesome content|click here to view full gallery)\b')
_CASES = (
    (r'biomechanical|move to music|reactive visuals', r'visuals that react to (?:live )?music|react to music and change in real time'),
    (r'\b(?:cgi|3d)\b', r'(?:without (?:the assistance of )?generative (?:ai|artificial intelligence)|without using ai)'),
    (r'watch face|clock face|hand.drawn', r'redraws? the digits|digit[s]? built from points|points around at random'),
    (r'miniature|die.cast|highway|toy car', r'(?:motorized|motorised) (?:conveyor )?belt.{0,150}(?:illusion|simulate|driv)|(?:illusion|simulate).{0,100}(?:speeding|driving|tunnel)'),
    (r'digital art|digital sculpture|3d art|surreal|sculpture', r'(?:digital sculptures|3d artworks).{0,100}(?:combine|resemble|merge).{0,110}(?:anatomy|bones|organic|roots|skeletal|creatures)'),
    (r'\b(?:installation|sculpture|artwork|design|lamp|chair|clock)\b', r'(?:optical illusion|reacts? to (?:sound|music|motion)|changes? shape|kinetic sculpture|interactive installation|motion.activated|transforms? into)'),
)

def creative_evidence(article):
    from .editorial_policy_2389 import creative_reason
    from .editorial_policy_2390 import creative_reason as veto_2390
    if creative_reason(article) or veto_2390(article): return ''
    title=field(article,'title')
    body=_TAIL.split(field(article,'raw_text'),maxsplit=1)[0][:12000]
    if len(body)<250 or len(re.findall(r'[.!?](?:\s|$)',body))<2: return ''
    for t,b in _CASES:
        if re.search(t,title,re.I):
            match=re.search(b,body,re.I)
            if match:
                # A contiguous passage (not constructed claims).
                start=max(0,match.start()-35)
                return body[start:min(len(body),start+175)].strip()
    return ''

_SERVICE=re.compile(r'(?iu)логопедичн\w*\s+та\s+психологічн\w*\s+підтримк\w*|психологічн\w*\s+та\s+логопедичн\w*\s+підтримк\w*')
_ACCESS=re.compile(r'(?iu)\b(?:телефон\w*|запис\w*|реєстраці\w*|звернутися|відкрили|відкрито|розпочав\w*|запрацював\w*|безоплат\w*|безкоштов\w*|графік\w*|прийма\w*)\b|(?:\+?380|0)\s*\d{2}[\s-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}')
_GREET=re.compile(r'(?iu)\b(?:привітал\w*|привітали|привітан\w*|солодкі\s+сюрпризи|солодкі\s+подарунки)\b')
_HOLIDAY=re.compile(r'(?iu)\b(?:миколая|свят\w*)\b')
_PUBLIC_OFFICIAL=re.compile(r'(?iu)\b(?:міського\s+голови|міський\s+голова|депутат\w*|посадов\w*)\b')
_CLUB_RESULT=re.compile(r'(?iu)\b(?:тренують\w*|тренування|вікових\s+груп|майданчик\w*|змаган\w*|чемпіонат\w*)\b')

def regional_reason(article):
    raw=_body(field(article,'raw_text') or field(article,'title'))
    if len(raw)<230 and _SERVICE.search(raw) and not (_ACCESS.search(raw) or _ADDRESS.search(raw)):
        return 'MONITORING_SERVICE_SLOGAN_2385'
    return ''

def regional_copy_issues(article,text):
    if regional_reason(article): return ('MONITORING_SERVICE_SLOGAN_2385: немає умов доступу або підтвердженої події',)
    raw=field(article,'raw_text')
    if (_GREET.search(raw) and _HOLIDAY.search(raw) and _PUBLIC_OFFICIAL.search(raw)
            and _CLUB_RESULT.search(raw) and _GREET.search(text) and _PUBLIC_OFFICIAL.search(text)
            and not re.search(r'(?iu)\b(?:вікових\s+груп|тренуються|змаган\w*|чемпіонат\w*|\d+\s+майданчик\w*|команд\w*\s+дівчат)\b',text)):
        return ('MONITORING_CEREMONY_COPY_2385: збережи підтверджені результати роботи клубу, а не привітання посадовців',)
    return ()
