"""Regional source integrity. No new AI, no historical recovery, no media borrowing."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import json
import re
from urllib.parse import urlsplit

from .compilation_2375 import compilation_reason, field

_META = 'regional_fragments_2376'
_REFERENDUM = re.compile(r'(?iu)референдум\w*')
_INDEPENDENCE = re.compile(r'(?iu)незалежніст\w*|незалежност\w*')
_HISTORIC = re.compile(r'(?iu)\b1991\b|\b35\s*[-–]?\s*(?:річч\w*|рок\w*)|\b(?:голос\s+народу|єдність\s+країни|84[,.]18\s*%|90[,.]32\s*%)')
_NEW_EVENT = re.compile(r'(?iu)\b(?:відкрили|відкрито|презентували|презентовано|організували|провели|проведено|відбувся|відбулася|відбулося|відбулися)\s+(?:[\w’\-]+\s+){0,4}(?:виставк\w*|лекці\w*|експозиці\w*|зустріч\w*|урок\w*|конференці\w*|захід|заходи|дискусі\w*)|\b(?:оприлюднили|опублікували|розсекретили)\s+(?:[\w’\-]+\s+){0,3}(?:архів\w*|документ\w*|дослідженн\w*)')
_VAGUE_OUTAGE = re.compile(r'(?iu)^\W*(?:у\s+|в\s+)?(?:запоріжж\w*\s*[—–,:-]?\s*)?(?:перебої|проблеми)\s+(?:зі|з|із)\s+(?:світлом|електропостачанням)(?:\s+(?:у|в)\s+запоріжж\w*)?\s*[.!…]*\s*$')
_DANGLING = re.compile(r'(?iu)\b(?:обравши|оберіть|виберіть)\s+(?:актуальн\w*\s+)?(?:посад\w*|вакансі\w*)\s*:\s*(?:телефон\w*|контакт\w*|для\s+зв[’\']язку)\b|\b(?:за\s+такими\s+маршрутами|за\s+таким\s+графіком|наступні\s+посади|актуальні\s+вакансії)\s*:\s*(?:$|телефон\w*|контакт\w*)')
_TRANSPORT = re.compile(r'(?iu)\b(?:автобус\w*|тролейбус\w*|трамва\w*|маршрут\w*|транспорт\w*)\b')
_ACTION = {
    'suspended': re.compile(r'(?iu)\b(?:призупин\w*|скасован\w*|скасу\w*|не\s+курсуват\w*|не\s+працюват\w*)'),
    'rerouted': re.compile(r'(?iu)\b(?:об[’їі]їзд\w*|об[’їі]їждж\w*|через\s+вул\.?|через\s+проспект\w*|за\s+змінен\w*\s+маршрут\w*)'),
    'shortened': re.compile(r'(?iu)\b(?:скорочен\w*|до\s+зупинк\w*|до\s+станці\w*)'),
    'additional': re.compile(r'(?iu)\b(?:додатков\w*\s+(?:автобус\w*|рейс\w*|маршрут\w*)|додатково\s+курсуват\w*)'),
}
_ROUTE = re.compile(r'(?iu)\b(автобус\w*(?:\s+маршрут\w*)?|тролейбус\w*(?:\s+маршрут\w*)?|трамва\w*(?:\s+маршрут\w*)?|маршрут\w*)\s*(?:№\s*|номер\s+)(\d{1,3}[а-яa-z]?)(?P<rest>(?:\s*(?:,|та|і|й|або)\s*(?:№\s*)?\d{1,3}[а-яa-z]?)*)')
_ROUTE_SPLIT = re.compile(r'(?iu)[;\n]|(?<=[.!?])\s*|,\s*(?=(?:тимчасово\s+)?(?:змін\w*|призупин\w*|скасу\w*|скороч\w*|віднов\w*|не\s+курсуват\w*))')
_MONTH = r'січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня'
_DAY = re.compile(r'(?iu)\b(\d{1,2})\s+(' + _MONTH + r')\b')
_DETAIL_PROMISE = re.compile(r'(?iu)актуальн\w*\s+схем\w*\s+руху[^.!?\n]{0,160}перелік\w*\s+усіх\s+змін|детальн\w*\s+інформаці\w*[^.!?\n]{0,160}читайте\s+на\s+сайті|детальніше\s*:\s*https://')
_LINK = re.compile(r'https://[^\s<>"\'«»\]\[]+')
_GENERIC_CHANGE = re.compile(r'(?iu)\b(?:частин\w*\s+маршрут\w*\s+(?:скорот\w*|пустил\w*)|змін\w*\s+(?:на\s+)?(?:автобусн\w*\s+)?маршрут\w*|(?:маршрут\w*|транспорт\w*)[^.!?]{0,100}(?:змін\w*|обмеженн\w*))')

_PART = re.compile(r'(?iu)^\s*(.{8,130}?)\s*[:—–-]?\s*\(?частина\s+([12])\s*(?:/\s*2|з\s+2)\)?\s*[.:—–-]?(?:\n|$)')
_STUDY = re.compile(r'(?iu)\b(?:міноборони|міністерств\w*\s+оборон\w*)\b')
_STUDY_TOPIC = re.compile(r'(?iu)мілітаризац\w*|мілітариз\w*|військово-патріотичн\w*\s+вихован\w*')
_STUDY_OBJECT = re.compile(r'(?iu)молод\w*|дітей|дитин\w*')
_STUDY_TERRITORY = re.compile(r'(?iu)\b(?:тот|окупован\w*\s+територі\w*)\b')
_ORWELL = re.compile(r'(?iu)пророцтв\w*\s+орвел\w*')
_CORRECTION = re.compile(r'(?iu)\b(?:уточн\w*|спростува\w*|виправлен\w*|оновлен\w*|нові\s+результати|повторно)\b')

GUIDANCE = ('ГРОМАДИ 2.3.76: кожен текст самодостатній: хто, що, де та коли, якщо це істотно і є в джерелі. '
            'Історичні фрагменти без нової локальної події не є поточними новинами. '
            'Не публікуй загальний сигнал про перебої без конкретного підтвердженого факту. '
            'Для транспорту збережи тип/номер маршруту та конкретну зміну руху, час, кінцеву зупинку, якщо є. '
            'Не замінюй ці дані фразою «діятимуть зміни». Не залишай двокрапку перед відсутнім переліком. '
            'Коротка самодостатня підтверджена новина допустима; не дописуй факти і не збільшуй текст заради довжини.')


def _layout(row):
    try:
        obj = json.loads(field(row, 'article_layout_json') or '{}')
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError):
        return {}


def fragment_meta(row):
    value = _layout(row).get(_META)
    return value if isinstance(value, dict) else {}


def source_reason(row):
    meta = fragment_meta(row)
    if meta.get('role') == 'component':
        return 'MONITORING_FRAGMENT_CONSUMED_2376'
    raw = field(row, 'raw_text') or field(row, 'title')
    text = re.sub(r'https?://\S+', ' ', raw).strip()
    # No general historical-topic blacklist: a new local exhibition, lecture,
    # publication of archive documents etc. still enters normal selection.
    if len(text) <= 550 and _REFERENDUM.search(text) and _INDEPENDENCE.search(text) and _HISTORIC.search(text) and not _NEW_EVENT.search(text):
        return 'MONITORING_HISTORICAL_FRAGMENT_2376'
    if _VAGUE_OUTAGE.fullmatch(text):
        return 'MONITORING_VAGUE_OUTAGE_2376'
    if transport_target(row):
        return 'MONITORING_TRANSPORT_DETAILS_MISSING_2376'
    return ''


def _route_actions(text):
    found = set()
    # Never assign an action to all routes in a mixed-action sentence. Split
    # clear action clauses, then accept only one unambiguous action per clause.
    for clause in _ROUTE_SPLIT.split(re.sub(r'https?://\S+', ' ', text)):
        actions = [action for action, pattern in _ACTION.items() if pattern.search(clause)]
        if len(actions) != 1 or (actions == ['suspended'] and re.search(r'(?iu)змін\w*\s+маршрут\w*', clause)):
            continue
        for match in _ROUTE.finditer(clause):
            mode, number = match[1], match[2]
            kind = 'bus' if mode.casefold().startswith('автобус') else 'trolley' if mode.casefold().startswith('тролейбус') else 'tram' if mode.casefold().startswith('трамва') else 'route'
            numbers = [number, *re.findall(r'\d{1,3}[а-яa-z]?', match['rest'])]
            found.update((kind, n.casefold(), actions[0]) for n in numbers)
    return found


def transport_target(row):
    """Only the explicit inline article link of a dated regional service teaser."""
    raw = field(row, 'raw_text')
    if not (_TRANSPORT.search(raw) and _DETAIL_PROMISE.search(raw) and _GENERIC_CHANGE.search(raw) and _DAY.search(raw) and re.search(r'(?iu)запоріжж', raw)):
        return ''
    linked = _layout(row).get('explicit_linked_article_253')
    if isinstance(linked,dict) and linked.get('identity_check') == 'dated_regional_transport_with_new_route_action_2376':
        return ''
    links = []
    for url in _LINK.findall(raw):
        url = url.rstrip('.,;!?)»')
        try:
            h = urlsplit(url).hostname or ''
            if h.lower() not in ('t.me','telegram.me','telegram.org','www.t.me'):
                links.append(url)
        except ValueError:
            return ''
    links = list(dict.fromkeys(links))
    return links[0] if len(links) == 1 else ''


def transport_detail_verified(row, title, body):
    original = field(row, 'raw_text')
    days = {(int(d),m.casefold()) for d,m in _DAY.findall(original)}
    title_days = {(int(d),m.casefold()) for d,m in _DAY.findall(title)}
    # Same dated service notice, not merely a related article. The linked body
    # must actually add at least one concrete route/action association.
    return bool(days and title_days and days & title_days and _TRANSPORT.search(title)
                and re.search(r'(?iu)запоріжж', title)
                and _route_actions(body) - _route_actions(original))


def copy_issues(row, text):
    issues = []
    if _DANGLING.search(text):
        issues.append('MONITORING_DANGLING_LIST_2376: прибери незавершене посилання на відсутній перелік; не вигадуй його')
    raw = field(row, 'raw_text')
    if _TRANSPORT.search(raw):
        source_actions, final_actions = _route_actions(raw), _route_actions(text)
        missing = [f'{kind} №{num}: {action}' for kind, num, action in sorted(source_actions) if (kind, num, action) not in final_actions and ('route', num, action) not in final_actions and not (kind == 'route' and any(n == num and a == action for _, n, a in final_actions))]
        if missing:
            issues.append('MONITORING_ROUTE_ACTION_MISSING_2376: збережи конкретні зміни: ' + '; '.join(missing[:12]))
    return tuple(issues)


def _when(row):
    try:
        dt = datetime.fromisoformat((field(row, 'published_at') or field(row, 'source_published_at')).replace('Z', '+00:00'))
        return dt if dt.tzinfo else None
    except ValueError:
        return None


def _post(row):
    value = field(row, 'external_id')
    match = re.fullmatch(r'([A-Za-z0-9_]+)/([0-9]+)', value)
    return (match[1].casefold(), int(match[2])) if match else None


def _study(text):
    return all(p.search(text) for p in (_STUDY, _STUDY_TOPIC, _STUDY_OBJECT, _STUDY_TERRITORY)) and not _CORRECTION.search(text)


def _pair(a, b):
    ap, bp = _post(a), _post(b)
    at, bt = _when(a), _when(b)
    if not ap or not bp or ap[0] != bp[0] or bp[1] != ap[1] + 1 or not at or not bt or not timedelta(0) <= bt-at <= timedelta(minutes=5):
        return ''
    x, y = field(a, 'raw_text'), field(b, 'raw_text')
    if not x or not y or compilation_reason(a) or compilation_reason(b) or source_reason(a) or source_reason(b):
        return ''
    # Explicit common heading + 1/2, 2/2; no inference from adjacency alone.
    pa, pb = _PART.match(x), _PART.match(y)
    if pa and pb and pa[2] == '1' and pb[2] == '2' and pa[1].strip(' :—–-').casefold() == pb[1].strip(' :—–-').casefold() and len(pa[1].split()) >= 3 and not re.search(r'(?iu)^(?:новини|події|підсумки|огляд)\b',pa[1]):
        return 'explicit_two_part_heading'
    # Narrow actual incident lane: same authority, study subject, audience and
    # territory, adjacent source messages, specific named exhibition in one.
    # Independent presentations or corrections are not joined.
    if _study(x) and _study(y) and (_ORWELL.search(x) or _ORWELL.search(y)):
        return 'same_ministry_study_named_exhibition'
    return ''


def stitch_fresh(items, *, eligible, known):
    """Pair only *unseen*, separately eligible same-source widgets in one batch.

    Both original identities persist as rows. Only anchor owns its media and
    URL; separate source text is appended verbatim with provenance metadata.
    The component row is rejected before paid AI, not replayed on failure.
    No cross-poll borrowing or combining old/rejected/READY items.
    """
    order = sorted(items, key=lambda x: (_post(x) or ('~', 0)))
    pairs = {}
    used = set()
    for a, b in zip(order, order[1:]):
        if a.external_id in used or b.external_id in used or not eligible(a) or not eligible(b):
            continue
        reason = _pair(a, b)
        if not reason or known(a) or known(b):
            continue
        # Keep a source with the named concrete result as primary; otherwise
        # prefer the first explicit part. Do not import the other widget media.
        primary, other = (b, a) if reason == 'same_ministry_study_named_exhibition' and _ORWELL.search(b.raw_text) else (a, b)
        records = [{'external_id': t.external_id, 'url': t.url, 'published_at': t.published_at, 'text': t.raw_text} for t in (a,b)]
        pl, ol = _layout(primary), _layout(other)
        pl[_META] = {'role':'anchor','reason':reason,'records':records,'anchor':primary.external_id,'component':other.external_id,'media_owner':primary.external_id}
        ol[_META] = {'role':'component','reason':reason,'anchor':primary.external_id,'component':other.external_id}
        p = replace(primary, raw_text='\n\n'.join(t.raw_text for t in ((primary,other) if reason == 'same_ministry_study_named_exhibition' else (a,b))), article_layout_json=json.dumps(pl,ensure_ascii=False,separators=(',',':')))
        q = replace(other, article_layout_json=json.dumps(ol,ensure_ascii=False,separators=(',',':')))
        pairs[a.external_id] = [p,q]
        pairs[b.external_id] = []
        used.update((a.external_id,b.external_id))
    result=[]
    for item in items:
        result.extend(pairs.get(item.external_id, [item]))
    return result


def study_duplicate(current, prior):
    """Only redundant study recap following a richer committed/eligible report."""
    a, b = _when(current), _when(prior)
    if not a or not b or not timedelta(0) <= a-b <= timedelta(hours=6):
        return False
    x, y = field(current,'raw_text'), field(prior,'raw_text')
    if not (_study(x) and _study(y) and _ORWELL.search(y)):
        return False
    cp, pp = _post(current), _post(prior)
    if not cp or not pp or cp[0] != pp[0] or not 0 < cp[1]-pp[1] <= 2 or a-b > timedelta(minutes=5):
        return False
    if _NEW_EVENT.search(x):
        return False

    if set(re.findall(r'\b\d+\b',x)) - set(re.findall(r'\b\d+\b',y)):
        return False
    # Conservative only: explicit same named exhibition or same source recap,
    # never a whole category of youth or military reporting.
    return True


def recover_component(item, lookup):
    """Crash-safe between anchor insert and component insert; exact metadata only."""
    post = _post(item)
    if not post:
        return item
    candidates = lookup([f'{post[0]}/{i}' for i in range(max(1,post[1]-20),post[1]+21) if i!=post[1]])
    for row in candidates:
        meta = fragment_meta(row)
        if (meta.get('role') == 'anchor' and (meta.get('component') == item.external_id or item.external_id in meta.get('components',[]))
                and meta.get('anchor') == field(row,'external_id')):
            original = next((r for r in meta.get('records',[]) if r.get('external_id') == item.external_id), None)
            if not original or original.get('text') != item.raw_text or original.get('url') != item.url:
                continue
            layout = _layout(item)
            layout[_META] = {'role':'component','reason':meta.get('reason'),'anchor':meta['anchor'],'component':item.external_id}
            return replace(item, article_layout_json=json.dumps(layout,ensure_ascii=False,separators=(',',':')))
    return item
