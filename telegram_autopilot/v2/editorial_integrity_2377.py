"""Narrow source/READY safeguards from 2.3.76 live review; no extra AI.

Short factual dispatches, new designs, and substantive updates remain eligible.
No replay, media substitution, source mutation, or length floor.
"""
from __future__ import annotations
import re
from datetime import datetime, timedelta
from .compilation_2375 import field


def clean(s):
    s = re.sub(r'https?://\S+|(?:t\.me/|www\.)\S+', ' ', s, flags=re.I)
    s = re.split(r'(?iu)\bми\s+в\s*[📲:]|\bпідписатись\b', s, maxsplit=1)[0]
    return re.sub(r'(?<=[а-яіїєґ])(?=[А-ЯІЇЄҐ][а-яіїєґ])', ' ', s).strip()


_TRANSPORT = re.compile(r'(?iu)\b(?:транспорт\w*|автобус\w*|тролейбус\w*|трамва\w*|маршрут\w*)\b')
_CHANGES = re.compile(r'(?iu)\b(?:змін\w*|скороти\w*|скорочен\w*|об[’їі]їзд\w*|не\s+курсуват\w*|призупин\w*)\b')
_DETAIL = re.compile(r'(?iu)(?:№\s*\d+|\b(?:(?:маршрут\w*|автобус\w*|трамва\w*|тролейбус\w*)\s+\d{1,3}\b|(?:з|до|о)\s+\d{1,2}:\d{2}|(?:від|до)\s+зупинк\w*|(?:через|на|по)\s+вул\.))')
_TARIFF = re.compile(r'(?iu)\b(?:тариф\w*|вартіст\w*\s+комунальн\w*)')
_AMOUNT = re.compile(r'(?iu)\d[\d\s,.]*\s*(?:грн\b|грив\w*|копій\w*|%)')
_PROTOCOL = re.compile(r'(?iu)\b(?:долучився|долучилася|взял\w*\s+участь|брав\w*\s+участь|взяв\s+участь|брала\s+участь)\s+(?:у|в|до)\s+(?:[\w«»’\-]+\s+){0,5}(?:кругл\w*\s+стол\w*|форум\w*|семінар\w*|конференці\w*|тренінг\w*)')
_RESULT = re.compile(r'(?iu)\b(?:підписал\w*\s+(?:угод\w*|меморандум\w*)|ухвалил\w*|затвердил\w*|прийнял\w*\s+рішенн\w*|отримал\w*\s+(?:фінансуван\w*|грант\w*|обладнан\w*)|виділил\w*\s+(?:кошт\w*|\d)|передал\w*\s+(?:допомог\w*|обладнан\w*|\d)|запрацювал\w*|відкрили|відновил\w*|оновил\w*\s+\w+\s+амбулаторі\w*|завершил\w*\s+ремонт\w*|реєстраці\w*\s+(?:до|триває)|подати\s+заяв\w*)')


def transport_incomplete(text):
    text = clean(text)
    # A general road closure is not a missing route table. Require a notice
    # explicitly about changed public-transport routes, not a single road.
    return bool(re.search(r'(?iu)\b(?:маршрут\w*|громадськ\w*\s+транспорт\w*)', text)
                and _TRANSPORT.search(text) and _CHANGES.search(text)
                and re.search(r'(?iu)\b(?:курсуват\w*|маршрут\w*\s+(?:скороти\w*|змін\w*)|частин\w*\s+маршрут\w*|рух\w*\s+транспорт\w*)', text)
                and not _DETAIL.search(text))


def source_reason(role, row):
    raw = field(row,'raw_text') or field(row,'title')
    t = clean(raw)
    if role == 'regional':
        if transport_incomplete(raw):
            return 'MONITORING_TRANSPORT_INCOMPLETE_2377'
        if _TARIFF.search(t) and not _AMOUNT.search(t) and re.search(r'(?iu)скільки\s+(?:доведеться|платитим\w*)|якими\s+будуть\s+тариф\w*|актуальн\w*\s+інформаці\w*\s+про\s+комунальн\w*\s+тариф\w*',t):
            return 'MONITORING_TARIFF_TEASER_2377'
        if re.search(r'(?iu)\bдопомогл\w*\s+(?:дезорієнтован\w*\s+бабус\w*|літн\w*\s+жінц\w*)',t) and re.search(r'(?iu)\bтакож\s+патрульн\w*[^.!?]{0,90}розшукал\w*\s+\d{1,2}[-–]річн\w*\s+хлопчик\w*',t):
            return 'MONITORING_INDEPENDENT_INCIDENTS_2377'
        if _PROTOCOL.search(t[:1800]) and not _RESULT.search(t):
            return 'MONITORING_PROTOCOL_NO_RESULT_2377'
        if re.search(r'(?iu)чи\s+варто\s+цього\s+року\s+встановлювати\s+головн\w*\s+ялинк\w*',t) and not re.search(r'(?iu)\b(?:прикрасил\w*|відкриття|на\s+маяку|площ\w*|вул\.)',t):
            return 'MONITORING_POLL_WITHOUT_RESULT_2377'
        if re.fullmatch(r'(?isu)\W*(?:новорічн\w*\s+локаці\w*\s+з[’ʼ\']явилася\s+біля\s+[^.!?]{2,65})[.!?\s]*',t):
            return 'MONITORING_VAGUE_LOCATION_2377'
        if len(t) < 180 and re.search(r'(?iu)\b(?:удари(?:в|ли|ла|ло)\w*|завдал\w*\s+удар\w*)\s+по\s+будинк\w*',t) and not re.search(r'(?iu)запоріж|район\w*|громад\w*|вул\.|поран\w*|пошкоджен\w*|зруйнован\w*',t):
            return 'MONITORING_UNLOCATED_INCIDENT_2377'
    elif role in ('science','creative'):
        if len(t) < 380 and re.search(r'(?iu)(?:^|\n)\s*more\s*[.…]*\s*$',t):
            return 'EDITORIAL_RSS_TEASER_2377'
        # A dated concept is not a new design just because it was republished.
        if role == 'creative':
            stamp = _stamp(row)
            old = re.search(r'(?i)\b(?:presented|unveiled|introduced) in (20\d{2})\b[^.!?]{0,65}\bnever built\b',t[:2400])
            if stamp and old and int(old[1]) <= stamp.year-2 and not re.search(r'(?i)\b(?:revived|reintroduced|new prototype|new version|now under construction|finally built|new exhibition|newly released)\b',t):
                return 'CREATIVE_ARCHIVAL_UNBUILT_CONCEPT_2377'
            prize=re.search(r'(?i)\bwon\b[^.!?]{0,160}\bin (20\d{2})\b',t[:2500])
            expires=re.search(r'(?i)\b(?:redeemed|used) before the end of (20\d{2})\b',t[:3500])
            if stamp and prize and expires and max(int(prize[1]),int(expires[1]))<=stamp.year-2 and not re.search(r'(?i)\b(?:new interview|this week|this month|this year|new ruling|new lawsuit|new settlement|recently announced)\b',t[:3500]):
                return 'CREATIVE_ARCHIVAL_PRIZE_RECAP_2377'
            if re.search(r'(?i)\blatest timepieces come as a pair\b',t[:1200]) and re.search(r'(?i)\b(?:introduce both|two limited-edition executions)\b',t):
                return 'CREATIVE_MULTI_PRODUCT_CATALOG_2377'
    return ''


def copy_issues(role, row, text):
    t = clean(text)
    raw = clean(field(row,'raw_text'))
    issues = []
    if role == 'regional':
        if transport_incomplete(text) and _TRANSPORT.search(raw) and _DETAIL.search(raw):
            issues.append('MONITORING_TRANSPORT_COPY_INCOMPLETE_2377: збережи конкретний маршрут і зміну руху')
        if _TARIFF.search(t) and _AMOUNT.search(raw) and not _AMOUNT.search(t):
            issues.append('MONITORING_TARIFF_COPY_INCOMPLETE_2377: збережи підтверджену вартість та одиницю')
    if role in ('science','creative') and re.search(r'(?iu)(?:^|[.!?]\s+)\s*(?:[^.!?\n]{0,60}\s)?(?:мають|має)\s+(?:і\s+|також\s+)?практичн\w*\s+функці\w*[.!]?\s*$',t):
        issues.append('EDITORIAL_DANGLING_EXPLANATION_2377: поясни функцію за джерелом або прибери порожню обіцянку')
    return tuple(issues)


def _stamp(row):
    try:
        x=datetime.fromisoformat(field(row,'source_published_at').replace('Z','+00:00'))
        return x if x.tzinfo else None
    except ValueError:
        return None


def _daily(row, text=None):
    from .regional_daily_event_231 import _MONTHS, _DATE
    s=clean(text if text is not None else field(row,'raw_text')).casefold()
    ts=_stamp(row)
    if not ts or not (re.search(r'запорізьк\w*\s+област\w*',s) or (re.search(r'запоріжж',s) and re.search(r'\bобласт\w*',s))): return None
    m=re.search(r'\b(\d{2,4})\s+(?:ворож\w*\s+)?(?:удар\w*|атак\w*|обстріл\w*)\s+по\s+(\d{1,3})\s+(?:населен\w*\s+пункт\w*|міст\w*\s+(?:і|та)\s+сел\w*)',s)
    if not m: return None
    days={(int(d),_MONTHS[mo]) for d,mo in _DATE.findall(s)}
    if len(days)>1: return None
    if days:
        d,mo=next(iter(days))
        try: day=ts.date().replace(day=d,month=mo)
        except ValueError: return None
    elif re.search(r'\b(?:за\s+добу|(?:упродовж|впродовж|протягом)\s+(?:минулої\s+)?доби|вчора)\b',s): day=ts.date()-timedelta(days=1)
    else: return None
    return (day,int(m[1]),int(m[2]))


def _new_details(s, old):
    # Only suppress if every explicitly numbered detail in the candidate is
    # already visible in the delivered copy. Novel named details/corrections
    # take the existing editorial route instead of being silently lost.
    from .regional_daily_event_231 import _DATE
    nums=lambda t:set(re.findall(r'\b\d+\b',_DATE.sub(' ',t.casefold())))
    if nums(s)-nums(old): return True
    if re.search(r'(?iu)\b(?:спростув\w*|виправил\w*|помилков\w*|уточнен\w*\s+дан\w*)',s): return True
    return False


def _city_counts(text):
    # Only a compact aggregate, not a district-specific single-event report.
    from .regional_daily_event_231 import _COUNT_WORDS as base_words
    _COUNT_WORDS={**base_words,'одного':1,'однієї':1,'двох':2,'трьох':3,'чотирьох':4,'п’яти':5,'шістьох':6,'шести':6,'семи':7,'восьми':8,'дев’яти':9,'десяти':10}
    t=clean(text).casefold().replace('ʼ','’')
    if not re.search(r'запоріжж',t): return None
    nums=r'(?:\d{1,3}|'+ '|'.join(sorted(map(re.escape,_COUNT_WORDS),key=len,reverse=True))+r')'
    def extract(patterns):
        found=set()
        for pat in patterns:
            for v in re.findall(pat,t):
                found.add(int(v) if v.isdigit() else _COUNT_WORDS[v])
        return next(iter(found)) if len(found)==1 else None
    dead=extract([rf'\b({nums})\s+(?:люд\w*\s+)?загибл\w*',rf'\bзагинул\w*\s+({nums})\b',rf'кількість загиблих[^.!?]{{0,90}}(?:зросла|збільшилася)\s+до\s+({nums})\b'])
    hurt=extract([rf'\b({nums})\s+(?:люд\w*\s*)?[-—–]?\s*(?:постраждал\w*|поранен\w*|дістал\w*\s+поранен\w*)',rf'\b(?:постраждал\w*|поранен\w*)\s+({nums})\b'])
    return (dead,hurt) if dead is not None and hurt is not None else None


def duplicate_reason(current, prior):
    if field(current,'channel_id')!='3' or field(prior,'channel_id')!='3': return ''
    if field(prior,'stage')!='PUBLISHED' or field(prior,'decision')!='PUBLISH': return ''
    a,b=_stamp(current),_stamp(prior)
    if not a or not b or abs(a-b)>timedelta(hours=36): return ''
    x=clean(field(current,'raw_text')); y=clean(field(prior,'raw_text')); sent=clean(field(prior,'final_text'))
    if not x or not y or not sent: return ''
    # A bare attributed city-wide recap immediately following a verified
    # source-owned city total: no distinct district, new detail, or correction.
    if abs(a-b)<=timedelta(minutes=30) and len(x)<=180 and re.search(r'(?iu)\b(?:зова|ова)\b',x) and not re.search(r'(?iu)район|вул\.|нов\w*\s+удар|ще\s+один\s+удар|спростув|уточнен\w*\s+дан',x):
        xc,yc,sc=_city_counts(x),_city_counts(y),_city_counts(sent)
        if xc and xc==yc==sc and re.search(r'(?iu)кількість\s+загиблих[^.!?]{0,100}зросла\s+до',sent):
            return '2377 repeated attributed city aggregate'
    # Daily report identity must also be visible in sent copy. Preserve a
    # changed tally, newly reported detail, or correction for ordinary review.
    k=_daily(current); p=_daily(prior); delivered=_daily(prior,sent)
    # A repeated daily tally can contain a different breakdown or a report count.
    # Do not discard a correction, different total, or concrete new outcome.
    strip_report_counts=lambda t:re.sub(r'(?iu)\b\d+\s+повідомлень\s+про\s+пошкоджен\w*', ' ', t)
    if k and k==p==delivered and not _new_details(strip_report_counts(x),y+' '+sent):
        # Restrict to ordinary recap; explicit victim ages or new rescue,
        # location-specific injury/repair facts follow the prior update gates.
        from .regional_daily_event_231 import _casualty_number
        def reports(t):
            return set(re.findall(r'(?iu)\b(\d+)\s+повідомлень\s+про\s+пошкоджен\w*',t))
        xr,yr=reports(x),reports(y+' '+sent)
        if xr and yr and not xr<=yr: return ''
        xc,yc=_casualty_number(x.casefold().replace('ʼ','’')),_casualty_number(y.casefold().replace('ʼ','’'))
        if (xc is None or yc is None or xc==yc) and not re.search(r'(?iu)\b\d{1,2}[-–]річн\w*|\b(?:деблокув\w*|госпіталіз\w*|відновил\w*|евакую\w*)',x):
            return '2377 same dated regional aggregate'
    # Three concrete public-service/commercial identity lanes. Require source
    # evidence AND prior delivered evidence. No general keyword-only match.
    coffee=lambda s: bool(re.search(r'(?iu)запорі(?:жж|зьк)',s) and re.search(r'(?iu)кав[’ʼ\']ярн\w*',s) and re.search(r'(?iu)стаканчик\w*',s) and re.search(r'(?iu)символ\w*|краєвид\w*|впізнаван\w*\s+місц\w*',s))
    transit=lambda s: bool(re.search(r'(?iu)транзитн\w*\s+центр\w*',s) and re.search(r'(?iu)\b13\s+тисяч\w*',s) and re.search(r'(?iu)\b(?:за\s+(?:перший\s+)?рік|рік\s+робот\w*)',s) and re.search(r'(?iu)запорі(?:жж|зьк)',s))
    fraud=lambda s: bool(re.search(r'(?iu)\b(?:7500|7[ ,.]5\s*тисяч\w*|7\s+500)\s*(?:грн|грив\w*)',s) and re.search(r'(?iu)\bдруг\w*',s) and re.search(r'(?iu)\b(?:дтп|аварі\w*)',s) and re.search(r'(?iu)запорі(?:жж|зьк)',s) and re.search(r'(?iu)38[-–]річн\w*',s))
    if not re.search(r'(?iu)\b(?:спростув\w*|виправил\w*|затримал\w*|вирок\w*|засудил\w*|відшкодувал\w*|повернул\w*\s+кошти)',x):
        for name,fn in [('coffee design',coffee),('annual transit report',transit),('fraud case',fraud)]:
            if all(fn(s) for s in (x,y,sent)):
                if name=='coffee design' and (re.search(r'(?iu)\b(?:інш\w*\s+кав[’ʼ\']ярн\w*|друг\w*\s+кав[’ʼ\']ярн\w*)',x) or _new_details(x,y+' '+sent)): continue
                if name=='annual transit report' and _new_details(x,y+' '+sent): continue
                if name=='fraud case' and re.search(r'(?iu)\b(?:оголосил\w*|повідомил\w*)\s+(?:про\s+)?підозр\w*',x) and not re.search(r'(?iu)підозр\w*',sent): continue
                return '2377 repeated '+name
    return ''


def find_committed_duplicate(store, current):
    """Read-only, bounded candidate query; no shortening of the existing ledger.

    No source-only or UNKNOWN receipt can become an anchor.
    """
    from .regional_integrity_2378 import tree_duplicate_reason, distinct_event_reason, _tree, source
    raw = field(current,'raw_text') or field(current,'title')
    if not (_tree(source(current)) or re.search(r'(?iu)стаканчик|транзитн\w*\s+центр|\bдтп\b|\b\d{2,4}\s+(?:удар\w*|атак\w*|обстріл\w*)\s+по',raw) or (len(clean(raw))<=180 and _city_counts(raw))):
        return None
    with store.connect() as con:
        rows=con.execute("""SELECT a.id,a.channel_id,a.title,a.raw_text,a.final_text,
                    a.source_published_at,a.stage,a.decision
                FROM articles a WHERE a.channel_id=3 AND a.id<>?
                AND a.stage='PUBLISHED' AND a.decision='PUBLISH'
                AND datetime(a.published_at)>=datetime('now','-36 hours')
                AND (EXISTS(SELECT 1 FROM publication_delivery_journal d
                    WHERE d.article_id=a.id AND d.channel_id=a.channel_id AND d.state='COMMITTED')
                OR EXISTS(SELECT 1 FROM delivery_receipt_archive d
                    WHERE d.article_id=a.id AND d.channel_id=a.channel_id AND d.state='COMMITTED'))
                ORDER BY datetime(a.published_at) DESC LIMIT 300""",(int(field(current,'id')),)).fetchall()
    for row in rows:
        if distinct_event_reason(current,row):
            continue
        if reason:=tree_duplicate_reason(current,row) or duplicate_reason(current,row):
            return int(row['id']),reason
    return None
