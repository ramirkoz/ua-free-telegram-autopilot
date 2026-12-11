"""Owner rule: editorial value is independent of celebrity recognition.
High-precision local negatives plus source-grounded existing text review.
No person/publisher blacklist, new provider, or visual AI.
"""
import re
from urllib.parse import urlsplit
from .editorial_core_24 import field

REVISION = 'creative-value-2415-v1'
RULE = ('ПРОДАНО!: самостійна цікава ідея чи результат, навіть без відомого імені. '
        'REJECT плітки, розлучення, зради, сварки блогерів, повернення до ефіру після скандалу без нового творчого результату. '
        'Згадка ChatGPT, бренду, платформи чи популярності не робить плітку новиною. '
        'Так: оригінальний дизайн, реклама, трейлер, творча робота, змістовне дослідження чи бізнесовий результат. '
        'Ні: H3 Podcast — повернення ведучого після особистого скандалу.')
REVIEW_RULE = RULE + (' Незалежно від попереднього схвалення встанови головну тему за SOURCE; '
                     'якщо цінність тільки в особистому конфлікті або славі героя, відмовляй, не вигадуй інший кут.')
LEGACY_REVIEW_RULE = REVIEW_RULE + ' У такому разі complete=false, reason=NO_STORY: немає самостійної редакційної цінності.'
EXACT_SLUG = 'ethan-klein-returns-to-h3-podcast-channel-with-plans-to-run-the-show-himself-3435931'
EXACT_TITLE = 'ethan klein returns to h3 podcast channel with plans to run the show himself'
_CREATOR = re.compile(r'(?iu)\b(?:streamer\w*|youtuber\w*|influencer\w*|tiktoker\w*|podcast host|content creator|celebrity|celebrities|блогер\w*|стример\w*|ютубер\w*|інфлюенсер\w*|тіктокер\w*|знаменит\w*|ведуч\w* подкаст\w*)\b')
_PERSONAL = re.compile(r'(?iu)\b(?:cheat(?:ed|ing|s)? on|cheating scandal|extramarital affair|admit\w* (?:to )?(?:an |his |her )?affair|(?:his|her|their) affair|file\w* for divorce|divorce from|breaks? up with|relationship drama|розлученн\w*|зрад[аиуі]\b|зрадив|зрадила|роман зі співробіт\w*|особист\w* скандал\w*|плітк\w*)\b')
_RETURN = re.compile(r'(?iu)\b(?:return\w* to (?:his |her |the )?(?:channel|stream\w*|podcast)|returns? to .{0,60}podcast|fired from|went live for the first time since|повернувся на канал|повернулася на канал|повернен\w* до ефір\w*|звільнили з компанії)\b')
# Protect creative work, reporting on the phenomenon itself, and research.
_WORK = re.compile(r'(?iu)\b(?:trailer|film|movie|documentary|novel|research|study|campaign|design|exhibition|artwork|game|album|music video|трейлер\w*|фільм\w*|дослідженн\w*|кампані\w*|дизайн\w*|виставк\w*|альбом\w*)\b')

def source_reason(role, article, text=''):
    if role != 'creative': return ''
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
