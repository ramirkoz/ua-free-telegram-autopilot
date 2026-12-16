"""Owner rule: editorial value is independent of celebrity recognition.
High-precision local negatives plus source-grounded existing text review.
No person/publisher blacklist, new provider, or visual AI.
"""
import re
from urllib.parse import urlsplit
from .editorial_core_24 import field

REVISION = 'creative-value-2422-v1'
RULE = ('ПРОДАНО!: назви підтверджену SOURCE ідею чи результат, цікаві поза компанією, містом або фан-клубом. '
        'Ні: особисті плітки, розлучення, H3 Podcast після скандалу; рутинні відкриття, найм, HR/CSR, школа для персоналу Shunraku. '
        'Не вигадуй ширший ефект із намірів чи слави героя. '
        'Так: оригінальні дизайн, реклама, творчість, дослідження, незвичайна бізнес-механіка, трейлери, відкликання авто, атрибутовані витоки GTA 6. '
        'Ні: банальний навчальний ролик про ходіння, довідка без нового факту; наявність відео не є цінністю. '
        'Так: Piaget з незвичайною емаллю і метеоритом; нове дослідження впливу забруднення на легені. Не вимагай вірусності, слави чи продажів.')
REVIEW_RULE = RULE + (' Незалежно від BRIEF встанови головну тему SOURCE. '
                     'Без підтвердженої самостійної цінності — NO_STORY: відхилити, не ремонтувати і не вигадувати інший кут.')
# The legacy boolean reader has a separate instruction budget. Keep the same
# owner exclusions and positive calibration, without repeating the selector text.
LEGACY_REVIEW_RULE = (
    'ПРОДАНО!: підтверджена SOURCE ідея чи результат, цікаві поза компанією, містом або фан-клубом. '
    'Ні: особисті плітки, розлучення, H3 Podcast після скандалу, рутинні відкриття, найм, HR/CSR, школа Shunraku, '
    'банальний урок про ходіння, довідка без нового факту. '
    'Так: оригінальний дизайн, реклама, творчість, дослідження, незвичайна бізнес-механіка, трейлери, відкликання авто, '
    'атрибутовані витоки GTA 6, Piaget (емаль і метеорит), нове дослідження впливу забруднення на легені. '
    'Не вигадуй ефекту з намірів чи слави. Відео не критерій; не вимагай вірусності, слави, продажів. '
    'Незалежно від BRIEF звір тему SOURCE; без самостійної цінності complete=false, reason=NO_STORY:. Не ремонтуй тему, не вигадуй кут.'
)
EXACT_SLUG = 'ethan-klein-returns-to-h3-podcast-channel-with-plans-to-run-the-show-himself-3435931'
EXACT_TITLE = 'ethan klein returns to h3 podcast channel with plans to run the show himself'
SCHOOL_SLUG = 'conveyor-belt-sushi-restaurant-in-japan-is-hiring-more-foreign-workers-so-it-opened-its-own-language-school'
SCHOOL_TITLE = 'conveyor belt sushi restaurant in japan is hiring more foreign workers so it opened its own language school'
# Narrow class: explicit employer-only routine language training headline.
# Broader social innovation/design/research is judged by source-aware review.
_EMPLOYER_SCHOOL = re.compile(r'(?iu)\b(?:restaurant|company|employer|business|chain)\b.{0,160}\b(?:open\w*|launch\w*|start\w*)\b.{0,100}\b(?:language school|language classes|language training)\b.{0,70}\b(?:for (?:its |their )?(?:foreign |new )?(?:workers|employees|staff))\b')
_WIDER_HOOK = re.compile(r'(?iu)\b(?:first(?: ever)?|world.?s first|patent\w*|breakthrough|award\w*|research|study|experiment\w*|campaign|design|free for all|open to (?:the public|everyone)|public school|community-wide|nationwide|industry-wide|million|thousand)\b')

def school_reason(article):
    title = ' '.join(re.findall(r'[^\W_]+', str(field(article,'title')).casefold()))
    if title == SCHOOL_TITLE:
        return 'CREATIVE_OWNER_REJECTED_ROUTINE_HR_2417'
    for k in ('canonical_source_url','source_url'):
        try:
            url=urlsplit(str(field(article,k)))
            if (url.hostname or '').lower().removeprefix('www.')=='soranews24.com' and url.path.rstrip('/').endswith('/'+SCHOOL_SLUG):
                return 'CREATIVE_OWNER_REJECTED_ROUTINE_HR_2417'
        except ValueError: pass
    # No blanket ban on training/education: only direct routine headline +
    # absence of explicit wider signals in source. Other cases use AI review.
    raw=str(field(article,'raw_text'))
    if _EMPLOYER_SCHOOL.search(title) and not _WIDER_HOOK.search(title+' '+raw):
        return 'CREATIVE_ROUTINE_EMPLOYER_TRAINING_2417'
    return ''
_CREATOR = re.compile(r'(?iu)\b(?:streamer\w*|youtuber\w*|influencer\w*|tiktoker\w*|podcast host|content creator|celebrity|celebrities|блогер\w*|стример\w*|ютубер\w*|інфлюенсер\w*|тіктокер\w*|знаменит\w*|ведуч\w* подкаст\w*)\b')
_PERSONAL = re.compile(r'(?iu)\b(?:cheat(?:ed|ing|s)? on|cheating scandal|extramarital affair|admit\w* (?:to )?(?:an |his |her )?affair|(?:his|her|their) affair|file\w* for divorce|divorce from|breaks? up with|relationship drama|розлученн\w*|зрад[аиуі]\b|зрадив|зрадила|роман зі співробіт\w*|особист\w* скандал\w*|плітк\w*)\b')
_RETURN = re.compile(r'(?iu)\b(?:return\w* to (?:his |her |the )?(?:channel|stream\w*|podcast)|returns? to .{0,60}podcast|fired from|went live for the first time since|повернувся на канал|повернулася на канал|повернен\w* до ефір\w*|звільнили з компанії)\b')
# Protect creative work, reporting on the phenomenon itself, and research.
_WORK = re.compile(r'(?iu)\b(?:trailer|film|movie|documentary|novel|research|study|campaign|design|exhibition|artwork|game|album|music video|трейлер\w*|фільм\w*|дослідженн\w*|кампані\w*|дизайн\w*|виставк\w*|альбом\w*)\b')

def source_reason(role, article, text=''):
    if role != 'creative': return ''
    title_key=' '.join(re.findall(r'[^\W_]+',str(field(article,'title')).casefold()))
    if title_key=='the wide variety of factors that affect how humans walk':
        return 'CREATIVE_OWNER_REJECTED_EVERGREEN_WALK_2422'
    for k in ('canonical_source_url','source_url'):
        try:
            u=urlsplit(str(field(article,k)))
            if (u.hostname or '').lower().removeprefix('www.')=='laughingsquid.com' and u.path.rstrip('/')=='/how-humans-walk':
                return 'CREATIVE_OWNER_REJECTED_EVERGREEN_WALK_2422'
        except ValueError: pass
    if reason := school_reason(article): return reason
    title = ' '.join(str(field(article,'title')).casefold().split())
    if title == EXACT_TITLE:
        return 'CREATIVE_OWNER_REJECTED_H3_GOSSIP_2415'
    for key in ('canonical_source_url','source_url'):
        try:
            url=urlsplit(str(field(article,key)))
            if (url.hostname or '').lower().removeprefix('www.')=='dexerto.com' and url.path.rstrip('/').endswith('/'+EXACT_SLUG):
                return 'CREATIVE_OWNER_REJECTED_H3_GOSSIP_2415'
        except ValueError: pass
    # Only direct, unambiguous personal-news headline. A keyword elsewhere in
    # the story, or a work whose plot involves relationships, is not a veto.
    if _CREATOR.search(title) and _PERSONAL.search(title) and not _WORK.search(title):
        return 'CREATIVE_PERSONAL_GOSSIP_2415'
    lead='\n'.join(str(field(article,'raw_text')).splitlines()[:5])[:1800]
    if (_CREATOR.search(title) or _RETURN.search(title)) and not _WORK.search(title):
        if _RETURN.search(lead) and _PERSONAL.search(lead) and len({m.group().casefold() for m in _PERSONAL.finditer(lead)})>=2:
            return 'CREATIVE_PERSONAL_GOSSIP_2415'
    # Reject an explicitly gossip-led generated post when the source headline
    # itself signals a creator's personal news, not a creative product.
    if text and _CREATOR.search(title) and not _WORK.search(title) and _PERSONAL.search(str(text)[:700]) and _PERSONAL.search(lead):
        return 'CREATIVE_PERSONAL_GOSSIP_2415'
    return ''
