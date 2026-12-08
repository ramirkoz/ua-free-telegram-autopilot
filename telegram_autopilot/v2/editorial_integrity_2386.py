"""Scoped factual integrity and same-community school roundup controls."""
from __future__ import annotations
import re,json
from datetime import timedelta
from dataclasses import replace
from zoneinfo import ZoneInfo
from .compilation_2375 import field
from .editorial_integrity_2377 import _stamp

_COMMUNITY = re.compile(r'(?iu)^([а-яіїєґ’ʼ\'-]+ська)\s+(?:міська\s+|селищна\s+|сільська\s+)?громада$')
_DNIPRO_SIGNATURE = re.compile(r'(?iu)Дніпрорудне\s*[-–—]\s*залізне\s+серце\s+України[^\w]*$')
_DNIPRO_CITY = re.compile(r'(?iu)\b(?:у|в|місті|м\.)\s+(?:місті\s+)?Дніпрорудному\b')
_DNIPRO_EXPLICIT = re.compile(r'(?iu)\b(?:у|в|місті|м\.)\s+(?:місті\s+)?Дніпрорудн(?:ому|е)\b')
_FRAGMENT = re.compile(r'(?iu)\bмости\s+теж\s+підуть\b')


def community_location_issue(row,text):
    raw=field(row,'raw_text')
    # Only a verified official source identity, not a substring in a headline.
    source=field(row,'source_root_url').rstrip('/').casefold()
    url=field(row,'canonical_source_url') or field(row,'source_url') or field(row,'url')
    official=(source=='https://t.me/dniprorudnevma' or (not source and re.fullmatch(r'https://t\.me/dniprorudnevma/\d+',url,re.I)))
    if official and _DNIPRO_CITY.search(text) and not _DNIPRO_EXPLICIT.search(_DNIPRO_SIGNATURE.sub('',raw)):
        return 'MONITORING_COMMUNITY_NOT_CITY_2386: у Дніпрорудненській громаді, не у Дніпрорудному без прямо підтвердженого місця'
    return ''


def regional_reason(row):
    raw=field(row,'raw_text') or field(row,'title')
    if len(raw)<180 and _FRAGMENT.search(raw) and not re.search(r'(?iu)\b(?:перекрит\w*|ремонт\w*|відновлен\w*|відкрит\w*|рух\s+заборонено)\b',raw):
        return 'MONITORING_UNRESOLVED_BRIDGE_FRAGMENT_2386'
    return ''

# Source-level totals and all four disjoint breakdown categories. No arithmetic
# on incomplete breakdowns; no silent choice of the allegedly correct number.
_NUM = r'(\d{1,5})'
_TOTAL=re.compile(r'(?iu)\b'+_NUM+r'\s+(?:ворож\w*\s+)?(?:удар\w*|атак\w*|обстріл\w*)\s+по\s+\d+\s+населен\w*\s+пункт\w*')
_AIR=re.compile(r'(?iu)\b'+_NUM+r'\s+авіаудар\w*')
_ART=re.compile(r'(?iu)\b'+_NUM+r'\s+арт(?:илерійськ\w*\s+)?удар\w*|\b'+_NUM+r'\s+артилерійськ\w*\s+обстріл\w*')
_DRONE=re.compile(r'(?iu)\b'+_NUM+r'\s+(?:атак\w*\s+)?(?:різних\s+)?бпла\b|\bбпла\s+[^.!?]{0,45}?'+_NUM+r'\s+раз\w*\s+атак\w*')
_MLRS=re.compile(r'(?iu)\b(\d+|один)\s+(?:обстріл\w*|удар\w*|атак\w*)\s+(?:із|з|з\s+використанням)\s+рсзв\b|\b(?:вдарив|вдарили)\s+по\s+[а-яіїєґ’\'-]+\s+з\s+рсзв\b')

def _unique(p,t):
    hits=[]
    for m in p.finditer(t):
        token=next((v for v in m.groups() if v),None)
        # Explicit singular strike phrase, not a plural report or assumed zero.
        if token is None and m.group().casefold().startswith('вдарив по '):hits.append(1)
        elif token=='один':hits.append(1)
        elif token and token.isdigit():hits.append(int(token))
    return hits[0] if len(hits)==1 else None

def incompatible_aggregate(text):
    if not re.search(r'(?iu)запорізьк\w*\s+област\w*',text):return False
    total,air,drone,art,mlrs=(_unique(p,text) for p in (_TOTAL,_AIR,_DRONE,_ART,_MLRS))
    return total is not None and all(x is not None for x in (air,drone,art,mlrs)) and total!=air+drone+art+mlrs

def copy_issues(role,row,text):
    if role!='regional':return ()
    out=[]
    if issue:=community_location_issue(row,text):out.append(issue)
    if incompatible_aggregate(text) or (incompatible_aggregate(field(row,'raw_text')) and _TOTAL.search(text) and any(p.search(text) for p in (_AIR,_DRONE,_ART,_MLRS))):
        out.append('MONITORING_CONFLICTING_AGGREGATE_2386: не поєднуй суперечливу суму і деталізацію; передай інші підтверджені факти без спірного розкладу ударів')
    from .regional_integrity_2376 import fragment_meta
    meta=fragment_meta(row)
    if meta.get('reason')=='community_school_batch_2386' and meta.get('role')=='anchor':
        for record in meta.get('records',[]):
            day=_school_date(record.get('text',''))
            if not day or not re.search(r'(?iu)(?<!\d)'+re.escape(day)+r'(?!\w)',text):
                out.append('MONITORING_SCHOOL_ROUNDUP_DATE_MISSING_2386: збережи кожну дату і окрему тему заходу');break
        for record in meta.get('records',[]):
            markers=_school_topic(record.get('text',''))
            if markers and not any(re.search(p,text,re.I) for p in markers):
                out.append('MONITORING_SCHOOL_ROUNDUP_TOPIC_MISSING_2386: збережи тему кожного заходу');break
    return tuple(out)

_MONTH=r'січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня'
_DAY=re.compile(r'(?iu)^\s*[^\w]*([0-3]?\d\s+(?:'+_MONTH+r'))\b')
_SCHOOL=re.compile(r'(?iu)\b(?:учні|учнів|учням|школяр\w*|старшокласник\w*|клас\w*\s+керівник\w*|педагог\w*|практичн\w*\s+психолог\w*)\b')
_EVENT=re.compile(r'(?iu)\b(?:урок\w*|бесід\w*|практикум\w*|онлайн-заход\w*|інформаційн\w*\s+годин\w*|тематичн\w*\s+зустріч\w*)\b')
_TOPICS=((r'\bвіл\b',r'снід'),(r'торгівл\w*\s+людьми',r'безпечн\w*\s+інтернет'),(r'безбар[’ʼ\']?єр',r'інвалідніст'),(r'збройн\w*\s+сил',r'миколая'))

def _school_date(text):
    m=_DAY.search(text);return ' '.join(m[1].casefold().split()) if m else ''

def _school_topic(text):
    return next((p for p in _TOPICS if any(re.search(x,text,re.I) for x in p)),())

def school_batch(items, *, source_name, eligible, known):
    """Same official community, one collection batch, close publication times.
    Keep primary media only. All source identities and original bodies persist.
    Do not group unrelated or already stored posts, or unrecognized topics.
    """
    from .regional_integrity_2376 import _layout,_post,_when,fragment_meta
    if not _COMMUNITY.fullmatch(source_name.strip()):return items
    candidates=[a for a in items if _post(a) and _when(a) and _school_date(a.raw_text) and _SCHOOL.search(a.raw_text) and _EVENT.search(a.raw_text) and _school_topic(a.raw_text) and not fragment_meta(a) and eligible(a) and not known(a)]
    candidates.sort(key=lambda a: (_when(a),_post(a)))
    groups=[]
    for a in candidates:
        if not groups or _post(a)[0]!=_post(groups[-1][0])[0] or _when(a)-_when(groups[-1][0])>timedelta(minutes=10) or abs(_post(a)[1]-_post(groups[-1][0])[1])>20 or len(groups[-1])>=6:
            groups.append([a])
        else:groups[-1].append(a)
    out={}
    for g in groups:
        if len(g)<2 or len({_school_date(a.raw_text) for a in g})!=len(g):continue
        primary=g[0];records=[{'external_id':a.external_id,'url':a.url,'published_at':a.published_at,'text':a.raw_text} for a in g]
        components=[a.external_id for a in g[1:]]
        meta={'role':'anchor','reason':'community_school_batch_2386','anchor':primary.external_id,'component':components[0],'components':components,'records':records,'media_owner':primary.external_id}
        layout=_layout(primary);layout['regional_fragments_2376']=meta
        # Each event retains its original date and factual source text. Source
        # links remain in provenance metadata; no cross-post attachment borrowing.
        title=source_name+' — шкільні заходи'
        out[primary.external_id]=[replace(primary,title=title,raw_text='\n\n'.join(a.raw_text for a in g),article_layout_json=json.dumps(layout,ensure_ascii=False,separators=(',',':')))]
        for a in g[1:]:
            layout=_layout(a);layout['regional_fragments_2376']={'role':'component','reason':meta['reason'],'anchor':primary.external_id,'component':a.external_id}
            out[primary.external_id].append(replace(a,article_layout_json=json.dumps(layout,ensure_ascii=False,separators=(',',':'))));out[a.external_id]=[]
    return [x for a in items for x in out.get(a.external_id,[a])]

GUIDANCE=' 2.3.86: Назва громади не є назвою місця події. Для Дніпрорудненської громади без явно підтвердженого міста пиши «у Дніпрорудненській громаді», не «у Дніпрорудному». Для явно об’єднаних джерельних шкільних заходів однієї громади зроби один тематичний матеріал, збережи кожну дату і тему, не вигадуй спільну подію. Це не новинний дайджест. Не повторюй суперечливу загальну кількість ударів разом із несумісною деталізацією; не виправляй цифри навмання.'
