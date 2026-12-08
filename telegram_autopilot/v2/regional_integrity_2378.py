"""Source-owned regional incident scope, completed results and civic milestones.

A negative identity is pair-local, never permission to publish. Original source
text, not an AI caption or publication time, establishes event facts. The only
new positive duplicate lane requires an actual committed prior tree installation.
No extra model call, replay, global length threshold or channel policy change.
"""
from __future__ import annotations
import re
from datetime import timedelta
from .editorial_integrity_2377 import clean, _stamp, _daily, _RESULT
from .compilation_2375 import field
from .monitoring_event_update_237 import clean_event_boilerplate_237
from .regional_daily_event_231 import _DATE, _MONTHS, regional_daily_facts


def source(row):
    return clean(clean_event_boilerplate_237(field(row, 'raw_text') or field(row, 'title')))

_ATTACK = re.compile(r'(?iu)\b(?:атак\w*|удар\w*|обстріл\w*|обстріля\w*|влучан\w*|вдарил\w*|бпла|дрон\w*|безпілотник\w*)\b')
_DAMAGE = re.compile(r'(?iu)\b(?:пошкодив|пошкодила|пошкодили|пошкодило|зруйнував|зруйнувала|зруйнували|знищив|знищила|знищили|пошкоджено|зруйновано|знищено|зазнал\w*\s+пошкоджен\w*)\b')
_OUTCOME = re.compile(r'(?iu)\b(?:загину\w*|загибл\w*|вби[вл]\w*|поранен\w*|постраждал\w*|травмован\w*)\b')
_OBJECT = re.compile(r'(?iu)\b(?:будин\w*|будівл\w*|осел\w*|житл\w*|квартир\w*|автів\w*|автомобіл\w*|інфраструктур\w*|підприємств\w*|заклад\w*|споруд\w*)\b')
_UNSETTLED = re.compile(r'(?iu)\b(?:летить|летять|рухається|рухаються|курс(?:ом)?\s+на|щойно|тільки\s+що|прямо\s+зараз|наслідки\s+уточню\w*|попередньо|ймовірно|можливо|непідтверджен\w*|загроза\s+удару|повітряна\s+тривога|на\s+місці\s+працю\w*)\b')
_PLACE = re.compile(r'(?iu)\b(?:запоріжж\w*|[а-яіїєґ-]{4,}(?:ськ|цьк|чн|ічн)\w*\s+район\w*|(?:сел(?:о|і|а|у|ом)|селищ\w*|міст(?:о|і|а|у|ом))\s+[а-яіїєґ’ʼ\'-]{4,}|вул(?:иц\w*|\.)\s*[а-яіїєґ’ʼ\'-]{3,})\b')
_REGION = re.compile(r'(?iu)запорі(?:жж|зьк)')


def confirmed_local_damage(row):
    """Permit completed local damage, not live movement or inferred impacts."""
    t=source(row)
    return bool(_ATTACK.search(t) and _DAMAGE.search(t) and _OBJECT.search(t)
                and _PLACE.search(t) and not _UNSETTLED.search(t))

# A named transport stop plus route number is only a caption, not an event.
# Strip donor navigation first; no length floor for substantive dispatches.
_BARE_STOP = re.compile(r'(?iu)^\W*зупинк[аи]\s+[«"“][^»"”]{2,100}[»"”]\s*[,;:\-–—]?\s*(?:(?:№\s*)?\d{1,3}\s+маршрут\w*|маршрут\w*\s*№?\s*\d{1,3})[.!?\s]*$')
_FORUM = re.compile(r'(?iu)\b(?:конференці\w*|форум\w*|кругл\w*\s+стол\w*)\b')
_REPRESENT = re.compile(r'(?iu)\b(?:представив|представила|представили)\s+[^.!?]{0,90}\bгромад\w*\s+на\b')
_COOP = re.compile(r'(?iu)\b(?:подальш\w*\s+співпрац\w*|розширенн\w*\s+(?:міжнародн\w*\s+|муніципальн\w*\s+)?партнерств\w*|налагоджен\w*\s+співпрац\w*|обговорил\w*\s+можливост\w*|міжнародн\w*\s+співробітництв\w*)')
_CONCRETE_RESULT = re.compile(r'(?iu)\b(?:підписа(?:в|ла|ли|но)|укла(?:в|ла|ли|дено))\s+[^.!?]{0,55}\b(?:угод\w*|меморандум\w*|договір|договор\w*)|\b(?:зобов[’ʼ\']язал\w*|погодил\w*\s+фінансуван\w*|профінансу\w*|отрима\w*\s+\d[\d\s,.]*\s*(?:грн|євро|долар\w*)|передад\w*\s+\d+|передасть\s+\d+|запуст\w*\s+[^.!?]{0,65}\b\d{1,2}\s+(?:січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня))\b')


def source_reason(row):
    # raw_text has priority. For a title-only row this can reject a bare
    # caption, but don't infer missing conference results from a clipped title.
    t=source(row)
    if _BARE_STOP.fullmatch(t):
        return 'MONITORING_LOCATION_CAPTION_NO_EVENT_2378'
    if field(row,'raw_text') and _FORUM.search(t) and _REPRESENT.search(t) and _COOP.search(t) and not (_RESULT.search(t) or _CONCRETE_RESULT.search(t)):
        return 'MONITORING_CONFERENCE_NO_CONCRETE_RESULT_2378'
    return ''


def copy_issues(row,text):
    t=clean(text)
    if _BARE_STOP.fullmatch(t) or re.fullmatch(r'(?iu)\W*у\s+запоріжжі\s+повідомили\s+про\s+зупинку\s+[«"“][^»"”]+[»"”]\s+на\s+маршруті\s+№?\s*\d{1,3}[.!?\s]*',t):
        return ("MONITORING_LOCATION_CAPTION_NO_EVENT_2378: передай підтверджену подію, а не лише місце",)
    return ()


_AGGREGATE = re.compile(r'(?iu)\b\d{2,4}\s+(?:ворож\w*\s+)?(?:удар\w*|атак\w*|обстріл\w*)\s+по\s+\d{1,3}\s+(?:населен\w*\s+пункт\w*|міст\w*\s+(?:і|та|й)\s+сел\w*)')
_PERIOD = re.compile(r'(?iu)\b(?:за\s+(?:минул\w*\s+)?добу|(?:упродовж|протягом|впродовж)\s+(?:минулої\s+)?доби|вчора|(?:за|упродовж|протягом|впродовж)\s+\d{1,2}\s+(?:'+'|'.join(_MONTHS)+r'))\b')
_SITE = re.compile(r'(?iu)\b(?:(?:сел(?:о|і|а|у|ом)|селищ\w*|міст(?:о|і|а|у|ом))\s+([а-яіїєґ’ʼ\'-]{4,})|([а-яіїєґ-]{4,}(?:ськ|цьк|чн|ічн)\w*)\s+район\w*|вул(?:иц\w*|\.)\s*([а-яіїєґ’ʼ\'-]{3,}))\b')
# Only compare named sites of the same kind; a street and a district can
# describe the same incident. Generic administrative region is not a site.
def _sites(text):
    result=[set(),set(),set()]
    for match in _SITE.finditer(text.casefold()):
        for i,v in enumerate(match.groups()):
            if v and not v.startswith(('запорізьк','населен','обласн')):
                # Conservative common prefix for Ukrainian case endings.
                result[i].add(v[:max(4,len(v)-3)])
    # A coordinated district list is a multi-site report, not proof that the
    # first district differs from the second. Include every explicit member.
    for m in re.finditer(r"(?iu)\b([а-яіїєґ-]{4,}(?:ськ|цьк|чн|ічн)\w*)\s+(?:та|і|й|,)\s+([а-яіїєґ-]{4,}(?:ськ|цьк|чн|ічн)\w*)\s+район\w*",text.casefold()):
        for v in m.groups():
            if not v.startswith('запорізьк'):
                result[1].add(v[:max(4,len(v)-3)])
    return result


def _separate_sites(a,b):
    for x,y in zip(_sites(a),_sites(b)):
        if x and y and not any(u.startswith(v) or v.startswith(u) for u in x for v in y):
            return True
    return False


def _scope(row,t):
    if regional_daily_facts(row) or (_REGION.search(t) and _AGGREGATE.search(t) and _PERIOD.search(t)):
        return 'daily'
    if _ATTACK.search(t) and (_OUTCOME.search(t) or _DAMAGE.search(t)) and _PLACE.search(t):
        return 'incident'
    return ''


def _explicit_day(row,t,scope):
    ts=_stamp(row)
    if not ts: return None
    if scope=='daily':
        f=regional_daily_facts(row)
        if f: return f['report_day']
        k=_daily(row)
        if k: return k[0].isoformat()
    # The source can also contain dates of other events. Only a leading
    # event-date marker or unambiguous dated incident is accepted.
    matches={(int(d),_MONTHS[m.casefold()]) for d,m in _DATE.findall(t[:450])}
    if len(matches)==1:
        d,m=next(iter(matches))
        try:
            x=ts.date().replace(day=d,month=m)
            if x>ts.date()+timedelta(days=2): x=x.replace(year=x.year-1)
            return x.isoformat()
        except ValueError: return None
    if not matches and re.search(r'(?iu)\b(?:вчора|учора)\b',t[:180]): return (ts.date()-timedelta(days=1)).isoformat()
    return None


_TREE = re.compile(r'(?iu)\bноворічн\w*\s+ялинк\w*|\b(?:головн\w*|центральн\w*)\s+ялинк\w*')
_TREE_SITE = re.compile(r'(?iu)\b(?:майдан\w*\s+митців|площ\w*\s+маяковськ\w*)\b')
_INSTALL = re.compile(r'(?iu)\b(?:встановил\w*|встановлено|розмістил\w*|з[’ʼ\']явилася|з[’ʼ\']явилась|повернен\w*)\b')
_TREE_PROGRESS = re.compile(r'(?iu)\b(?:прикрасил\w*|прикрасили|прикрашено|засвіти\w*|запалил\w*|увімкнул\w*\s+(?:гірлянд\w*|ілюмінаці\w*)|відкриття\s+ялинк\w*|відкрили\s+ялинк\w*|демонтувал\w*|перенесл\w*|пошкодил\w*|зруйнувал\w*|скасувал\w*)\b')
_TREE_SCHEDULE = re.compile(r'(?iu)\b(?:відкриття|запалення|засвічення)\b[^.!?]{0,90}\b(?:\d{1,2}\s+(?:грудня|січня)|\d{1,2}:\d{2})\b')


def _tree(t):
    return bool(_REGION.search(t) and _TREE.search(t) and _TREE_SITE.search(t))


def _tree_progress(t):
    return {m.group().casefold()[:6] for m in _TREE_PROGRESS.finditer(t)} | {m.group().casefold() for m in _TREE_SCHEDULE.finditer(t)}


def distinct_event_reason(current,prior):
    """Pair-local veto to approximate matching, not a publication bypass."""
    if field(current,'channel_id')!='3' or field(prior,'channel_id')!='3': return ''
    # Immutable exact content remains duplicate. URLs alone may be updated.
    h=field(current,'content_hash')
    if h and h==field(prior,'content_hash'): return ''
    a,b=source(current),source(prior)
    if not a or not b or a==b: return ''
    from .editorial_integrity_2383 import distinct_scope
    if distinct_scope(a,b): return '2383 distinct explicitly located civilian and occupied-city incident scopes'
    from .editorial_integrity_2379 import distinct_aid_reason
    if distinct := distinct_aid_reason(current, prior):
        return distinct
    if _tree(a) and _tree(b) and _tree_progress(a)-_tree_progress(b):
        return '2378 new confirmed civic milestone'
    sa,sb=_scope(current,a),_scope(prior,b)
    if not sa or not sb: return ''
    if sa!=sb: return '2378 individual incident versus regional daily aggregate'
    da,db=_explicit_day(current,a,sa),_explicit_day(prior,b,sb)
    if da and db and da!=db: return '2378 distinct source-owned event dates'
    if sa=='incident' and _separate_sites(a,b): return '2378 different explicitly named incident sites'
    if sa=='daily':
        ka,kb=_daily(current),_daily(prior)
        if ka and kb and ka!=kb: return '2378 changed daily report date or aggregate tally'
    return ''


def tree_duplicate_reason(current,prior):
    """Only same named site + installation milestone already actually sent."""
    if field(current,'channel_id')!='3' or field(prior,'channel_id')!='3': return ''
    if field(prior,'stage')!='PUBLISHED' or field(prior,'decision')!='PUBLISH': return ''
    a,b=_stamp(current),_stamp(prior)
    if not a or not b or a<b or a-b>timedelta(hours=36): return ''
    x,y,z=source(current),source(prior),clean(field(prior,'final_text'))
    if not all(_tree(t) and _INSTALL.search(t) for t in (x,y,z)): return ''
    if _tree_progress(x)-_tree_progress(y+' '+z): return ''
    if re.search(r'(?iu)\b(?:спростув\w*|виправил\w*|інш\w*\s+місц\w*|нов\w*\s+адрес\w*|друг\w*\s+ялинк\w*)\b',x): return ''
    # Preserve newly named locations, concrete times and quantities, not
    # generic historical framing ('after four years') as a new installation.
    if re.search(r'(?iu)\b\d{1,2}:\d{2}\b|\b\d+\s+(?:метр\w*|грн|грив\w*)\b',x) and not re.search(r'(?iu)\b\d{1,2}:\d{2}\b|\b\d+\s+(?:метр\w*|грн|грив\w*)\b',y+' '+z): return ''
    return '2378 same committed central tree installation'
