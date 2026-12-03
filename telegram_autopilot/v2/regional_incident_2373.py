"""Bounded city incident follow-ups, source facts only; no paid calls."""
import re
from urllib.parse import urlsplit
from datetime import timedelta
from .event_memory import _v, _date, _regional_local_day, _regional_source, _SEPARATE

WORDS = {"одна":1,"один":1,"дві":2,"двоє":2,"два":2,"три":3,"троє":3,
         "чотири":4,"четверо":4,"п'ять":5,"п'ятьох":5,"п'ятеро":5,
         "шість":6,"шістьох":6,"шестеро":6,"сім":7,"семеро":7,
         "вісім":8,"восьмеро":8,"дев'ять":9,"дев'ятеро":9,
         "десять":10,"десятьох":10,"десятеро":10}
NUM = r"(?:\d{1,3}|" + "|".join(sorted(WORDS,key=len,reverse=True)) + r")"
def number(s):
    return int(s) if s.isdigit() else WORDS.get(s,0)
def story_urls(row):
    out=set()
    for u in re.findall(r'https?://[^\s<>"]+',_v(row,'raw_text')):
        p=urlsplit(u.rstrip('.,;!?)'))
        if p.hostname and p.hostname.removeprefix('www.')=='inform.zp.ua' and re.match(r'/\d{4}/\d{2}/\d{2}/\d+_',p.path):
            out.add(p.hostname.removeprefix('www.')+p.path.rstrip('/'))
    return out

def facts(row):
    if _v(row,'channel_id')!='3' or not _regional_local_day(row):
        return None
    t=_regional_source(row)
    urls=story_urls(row)
    if not ('запоріжж' in t or any('zaporizhzhya' in u for u in urls)):
        return None
    if not (re.search(r'атак|удар|обстріл|вдарил',t) or urls):
        return None
    if re.search(r'за (?:минулу |попередню )?добу|(?:упродовж|протягом|впродовж) доби|запоріжжя та запорізький район|населених пунктів|навчальн|тренуван',t):
        return None
    if _SEPARATE.search(t) or re.search(r'вдень|ввечері|увечері|вчора|попередньої ночі',t):
        return None
    counts=[]
    for pattern in (rf'(?:кількість\s+(?:поранен|постраждал|травмован)\w*[^.!?]{{0,100}}?\s+зросла\s+до\s+)({NUM})\b',
                    rf'\b({NUM})\s+(?:люд(?:ей|ина|ини)\s+)?(?:поранен\w*|постраждал\w*|травмован\w*|дістал\w*\s+поранен\w*)',
                    rf'(?:постраждал\w*|поранень\s+дістал\w*)\s+({NUM})\b'):
        counts += [number(x) for x in re.findall(pattern,t)]
    tags=set()
    if re.search(r'діт(?:ей|и|ина|ьми)|хлопчик',t):
        tags.add('children')
        for a in re.findall(r'\b(\d{1,2})\s*(?:та|і|й)\s*(\d{1,2})\s+рок',t):
            tags.update('age:'+x for x in a)
    if re.search(r'деблокув|врятув|витягнул',t): tags.add('rescue')
    if 'уламков' in t: tags.add('fragment_injury')
    if 'реакці' in t and 'стрес' in t: tags.add('stress')
    if re.search(r'зруйновано\s+(?:житловий\s+)?будинок|зруйнованого будинку',t): tags.add('house_destroyed')
    if re.search(r'загинул|загибл|вбито',t): tags.add('fatality')
    if re.search(r'розпочат\w*\s+розслідуван|відкрит\w*\s+проваджен',t): tags.add('investigation')
    districts={x for x in ('дніпровськ','шевченківськ','вознесенівськ','комунарськ','заводськ','хортицьк','олександрівськ') if x in t}
    # Single district report is separate; aggregate counts are not compared to district counts.
    scope=next(iter(districts)) if len(districts)==1 and 'зросла до' not in t and 'нічної атаки на запоріжжя' not in t else 'city'
    if not (counts or tags): return None
    if re.search(r'\b(?:вулиц\w*|провул\w*|проспект\w*|вул\.|адрес\w*|пожеж\w*|госпіталіз\w*|прокуратур\w*|евакую\w*|пошкоджен\w*|комунальн\w*)',t):
        return None  # unmodeled substantive facts: use existing conservative route
    return {'count':max(counts,default=0),'tags':tags,'scope':scope,'urls':urls,
            'districts':districts,'night':bool(re.search(r'нічн|вночі|уночі',t) or any('nichna-ataka' in u for u in urls)),
            'update':bool(re.search(r'наслідк|зросла|наразі|відомо|постраждал|поранен|травмован',t)),
            'correction':bool(re.search(r'спростув|помилково|виправил|уточнен\w*\s+дан',t))}
def same_group(a,b):
    fa,fb=facts(a),facts(b)
    if not fa or not fb: return False
    da,db=_date(a),_date(b)
    if not da or not db or abs(da-db)>timedelta(hours=4) or _regional_local_day(a)!=_regional_local_day(b): return False
    if fa['urls'] & fb['urls']: return True
    # Restrict generic city cluster to early morning follow-up; explicit night anchor or same local date/time.
    # Do not infer identity from a photograph alone.
    from datetime import datetime
    ha=datetime.fromisoformat(_v(a,'source_published_at').replace('Z','+00:00')).hour
    hb=datetime.fromisoformat(_v(b,'source_published_at').replace('Z','+00:00')).hour
    return bool(fa['update'] and fb['update'] and ha<9 and hb<9 and (fa['night'] or fb['night']))
def cumulative(current, candidates):
    f=facts(current)
    if not f: return '',None
    from .regional_integrity_2378 import distinct_event_reason
    same=[r for r in candidates if same_group(current,r) and not distinct_event_reason(current,r)]
    if not same: return '',None
    scoped=[r for r in same if facts(r)['scope']==f['scope']]
    if not scoped: return '',None
    prior=max(scoped,key=lambda r:(_date(r),int(_v(r,'id') or 0)))
    # For delivered candidates, only count facts visible in the actual published text;
    # original source establishes identity, not proof of which facts were sent.
    known=[]
    for r in scoped:
        final=_v(r,'final_text')
        if final:
            rd={'channel_id':'3','source_published_at':_v(r,'source_published_at'),
                'raw_text':final}
            rf=facts(rd)
            if rf: known.append(rf)
        elif _v(r,'stage')!='PUBLISHED': known.append(facts(r))
        # archived history has source only: don't assume omitted facts delivered
    if not known: return '',None
    highest=max(x['count'] for x in known)
    tags=set().union(*(x['tags'] for x in known))
    # New district specificity in a city-wide report is useful only with a new substantive fact.
    if f['correction'] or f['count']>highest or f['tags']-tags:
        return 'UPDATE',prior
    # Restrict new hard duplicate verdict to well-understood casualty-count
    # recaps. Longer incident narratives can contain unmodeled new facts.
    t=_regional_source(current)
    if f['tags'] or len(t)>280 or not f['count']:
        return '',None
    if re.search(r'\b(?:медичн\w*|лікарн\w*|стан\w*|важк\w*|тяжк\w*|допомог\w*|збитк\w*|віднов\w*|рятувальник\w*|без\s+світла|загроз\w*)',t):
        return '',None
    if f['districts']:
        covered=set()
        for r in same:
            text=_v(r,'final_text') or (_v(r,'raw_text') if _v(r,'stage')=='READY' else '')
            if text:
                covered.update(x for x in f['districts'] if x in text.casefold())
        if f['districts']-covered:
            return '',None
    return 'DUPLICATE',prior
