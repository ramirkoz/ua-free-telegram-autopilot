"""Owner 2.3.89: reader value before commerce, narrow regional fixes."""
from __future__ import annotations
import re
from datetime import timedelta
from zoneinfo import ZoneInfo
from .editorial_owner_2368 import field
from .editorial_integrity_2377 import _stamp
from .regional_daily_event_231 import _MONTHS, _DATE

CREATIVE_RULE = ('ПРІОРИТЕТ ВЛАСНИКА 2.3.89: ПРОДАНО! не є стрічкою корпоративних анонсів. '
 'REJECT звичайне відкриття магазину, флагмана, бутика, вихід бренду на ринок, новий асортимент, '
 'колекцію, колаборацію або PR-реліз, якщо новина цікава тільки покупцям, фанатам бренду чи місцевим відвідувачам. '
 'Перший магазин у країні, адреса, площа, оформлення інтер’єру, ювілей або історія бренду самі по собі не гачок. '
 'BEAMS PLUS Los Angeles store — REJECT. Електричний Porsche Boxster та британська пряникова вулиця Schwartz — позитивні приклади. '
 'Незвичайний самостійний твір, справді цікава конструкція, механізм або людська історія залишаються допустимими. '
 'Не вимагай купівлі, поїздки, локальної доступності, світового рекорду або сенсації. '
 'Підтверджений факт має бути цікавим українському читачеві сам по собі; не вигадуй гачок із рекламних прикметників.')
COPY_CREATIVE_RULE = ('2.3.89: рутинний анонс магазину, колекції, виходу бренду на ринок — не новина. '
 'Пиши лише самостійну цікаву ідею, механізм або факт для українського читача без наміру купити чи відвідати магазин; не вигадуй його.')
REGIONAL_RULE = ('2.3.89: не публікуй підпис, який лише називає авторів матеріалів/кампанію без теми чи корисного факту. '
 'Для уточнення вже опублікованого добового зведення починай зі зміни; не повторюй весь попередній звіт. '
 'Зберігай підтверджені номери лікарень, маршрути та час; не вигадуй даних. Не добирай обсяг водою.')
_STORE = re.compile(r'(?iu)\b(?:store|shop|flagship|boutique|retail\s+space|магазин\w*|бутик\w*)\b')
_OPEN = re.compile(r'(?iu)\b(?:open\w*|launch\w*|debut\w*|unveil\w*|plants? permanent roots|first permanent|відкри\w*|відкриття|запуск\w*)\b')
_MARKET = re.compile(r'(?iu)\b(?:first\s+(?:permanent|standalone|flagship|physical|retail)|expands?\s+(?:into|to)|(?:new|first)\s+(?:store|shop|flagship|boutique)|permanent roots|перш\w*\s+(?:постійн\w*\s+)?магазин\w*|вихід\s+на\s+нов\w*\s+ринок)\b')
# Positive evidence must be in the article body itself, not related cards or marketing adjectives.
_MECHANISM = re.compile(r'(?iu)\b(?:kinetic sculpture|interactive installation|optical illusion|reacts? to (?:sound|music|motion)|changes? shape|rotating (?:building|walls?)|built (?:entirely|wholly) (?:from|of)|world.record|record.breaking|robot(?:s|ic)?\s+(?:serve|deliver|assemble|build)|перетворюється\s+на|реагує\s+на\s+(?:рух|звук)|кінетичн\w*\s+скульптур\w*)\b')
_COLLECTION = re.compile(r'(?iu)\b(?:unveils?|drops?|launches?|introduces?|releases?|debuts?|announces?|представи\w*|випусти\w*)\b[^.!?]{0,100}\b(?:collection|capsule|collab(?:oration)?|колекці\w*|колабораці\w*)\b')
_ROUTINE_PRODUCT = re.compile(r'(?iu)\b(?:apparel|clothing|menswear|wardrobe|sneakers?|shoes?|shirts?|fashion|hoodies?|jackets?|одяг\w*|взутт\w*|сороч\w*|футбол\w*)\b')
_FOOTER = re.compile(r'(?i)Read Full Article|What to Read Next|Related Stories|More inspiring stories')

def creative_reason(article):
    title=field(article,'title')
    body=_FOOTER.split(field(article,'raw_text'),maxsplit=1)[0][:12000]
    if _STORE.search(title) and _OPEN.search(title) and (_MARKET.search(title+' '+body[:1800]) or re.search(r'(?iu)\b(?:store|shop|flagship|boutique)\s+(?:in|at)\b',title)):
        if not _MECHANISM.search(body): return 'CREATIVE_ROUTINE_RETAIL_ANNOUNCEMENT_2389'
    if _COLLECTION.search(title) and _ROUTINE_PRODUCT.search(title+' '+body[:1600]) and not _MECHANISM.search(body):
        # Only a conventional assortment/brand release with explicit purchase or catalog cues.
        if re.search(r'(?iu)\b(?:available (?:now|on|at)|retail price|shopping|on shelves|shop the collection|colorways?|sizes? range|надійде у продаж|доступн\w*\s+для\s+купівл\w*)\b',body):
            # A concrete unusual product or visual idea may be judged by the selector.
            if not re.search(r'(?iu)\b(?:transforms? into|glows? in the dark|3d.printed|recycled from|made from|built from|inflatable|reversible|механізм\w*|перероблен\w*)\b',body):
                return 'CREATIVE_ROUTINE_COLLECTION_2389'
    return ''

_CREDIT = re.compile(r'(?iu)\b(?:матеріал\w*|відео|ролик\w*|інформаційні\s+матеріали)\s+(?:підготувал\w*|створил\w*)\b|\b(?:підготувал\w*|створил\w*)\s+(?:інформаційн\w*\s+)?(?:матеріал\w*|відео|ролик\w*)\b')
_CAMPAIGN = re.compile(r'(?iu)\b(?:у|в)\s+межах\s+(?:урядов\w*\s+)?(?:кампані\w*|проєкт\w*|програм\w*)\b')

def empty_credit(text):
    # A single credit line, not an announcement with concrete advice, topic or access.
    s=re.sub(r'https?://\S+',' ',str(text or '')).strip()
    if len(s)>250 or not _CREDIT.search(s) or not _CAMPAIGN.search(s):return False
    if re.search(r'(?iu)\b(?:як\s+|про\s+|щодо\s+|для\s+|правил\w*|порад\w*|безпек\w*|інструкці\w*|реєстраці\w*|заяв\w*|виплат\w*|графік\w*|телефон\w*|допомог\w*|адрес\w*)',s):return False
    return len(re.findall(r'[.!?](?:\s|$)',s))<=1

def regional_reason(article):
    if empty_credit(field(article,'raw_text') or field(article,'title')):return 'MONITORING_CONTEXTLESS_CAMPAIGN_CREDIT_2389'
    return ''

# Narrow daily aggregate correction: same region, date, complete four-way attack
# breakdown and deceased tally. No inference about a single attack; no replay.
_TOTAL=re.compile(r'(?iu)\b(\d{2,4})\s+удар\w*\s+по\s+(\d{1,3})\s+населен\w*\s+пункт\w*|\bпо\s+(\d{1,3})\s+населен\w*\s+пункт\w*\s+Запорізьк\w*\s+област\w*\s+(\d{2,4})\s+удар\w*')
_ROCKET=re.compile(r'(?iu)\b(\d+|шість)\s+(?:ракет\w*|ракетн\w*\s+удар\w*)\b')
_AIR=re.compile(r'(?iu)\b(\d+)\s+авіаудар\w*')
_ART=re.compile(r'(?iu)\b(\d+)\s+(?:артудар\w*|артилерійськ\w*\s+удар\w*)')
_DRONE=re.compile(r'(?iu)\b(\d+)\s+(?:різних\s+)?(?:бпла|атак\w*\s+(?:здійснил\w*\s+)?безпілотник\w*)|\bбпла\s+росіяни\s+(\d+)\s+раз\w*|\b(\d+)\s+раз\w*\s+росіяни\s+атакувал\w*\s+безпілотник\w*')
_HURT=re.compile(r'(?iu)\bще\s+(\d+)\s*[-–—]?\s*(?:поранен\w*|отримал\w*\s+поранен\w*|дістал\w*\s+поранен\w*)')
_DEAD=re.compile(r'(?iu)\bодна\s+людина\s+загинул\w*|\bзагинул\w*\s+одна\s+людина')

def _report(row, text=None):
    s=field(row,'raw_text') if text is None else text
    s=re.split(r'(?iu)ми\s+в\s*📲|підписатись|надіслати новину',s,maxsplit=1)[0]
    s=re.sub(r'https?://\S+',' ',s)
    ts=_stamp(row)
    if not ts or not re.search(r'(?iu)Запорізьк\w*\s+област\w*',s) or not _DEAD.search(s):return None
    day=ts.astimezone(ZoneInfo('Europe/Kyiv')).date()
    dates={(int(d),_MONTHS[m.casefold()]) for d,m in _DATE.findall(s.casefold())}
    if len(dates)==1:
        d,m=next(iter(dates))
        try: day=day.replace(day=d,month=m)
        except ValueError:return None
    elif not dates and re.search(r'(?iu)\b(?:упродовж|впродовж|протягом|за)\s+доби\b',s):day-=timedelta(days=1)
    else:return None
    total=_TOTAL.search(s)
    if not total:return None
    n,places=(int(total[1]),int(total[2])) if total[1] else (int(total[4]),int(total[3]))
    def one(p):
        vals={6 if v.casefold()=='шість' else int(v) for m in p.finditer(s) for v in m.groups() if v}
        return next(iter(vals)) if len(vals)==1 else None
    counts=tuple(one(p) for p in (_ROCKET,_AIR,_ART,_DRONE))
    hurt=one(_HURT)
    if None in counts or sum(counts)!=n or hurt is None:return None
    return (day,n,places,*counts,1),hurt,s

def correction(current,prior):
    if field(current,'channel_id')!='3' or field(prior,'channel_id')!='3':return ''
    a,b=_stamp(current),_stamp(prior)
    if not a or not b or not 0<(a-b).total_seconds()<=43200:return ''
    x,y,z=_report(current),_report(prior),_report(prior,field(prior,'final_text'))
    if not x or not y or not z or x[0]!=y[0] or y[:2]!=z[:2] or x[1]==y[1]:return ''
    # Only explicit-date current reports, and only the same attack geography.
    if not _DATE.search(x[2].casefold()) or not re.search(r'(?iu)атак\w*\s+на\s+Запоріжжя\s+та\s+Запорізький\s+район',x[2]):return ''
    # Preserve novel facts: refuse deterministic reduction if other numbers or
    # outcome verbs appear, or new named settlements are present.
    if re.search(r'(?iu)\b(?:евакую\w*|госпіталіз\w*|деблокув\w*|врятув\w*|пошкоджен\w*|зруйнован\w*|спростув\w*|відновил\w*|діт\w*|річн\w*)\b',x[2]):return ''
    if set(re.findall(r'\b\d+\b',x[2]))-set(re.findall(r'\b\d+\b',y[2]))-{str(x[1]),str(x[0][0].day)}:return ''
    # Explicit lists in the current story must not introduce a new place.
    names=lambda s:{v.casefold()[:5] for v in re.findall(r'\b[А-ЯІЇЄҐ][а-яіїєґ’\-]{3,}\b',s)}
    if names(x[2])-names(y[2])-{'впрод','одна','ворог','по','запор','бпла','загал','упрод','росія'}:return ''
    day=x[0][0]; month=next(k for k,v in _MONTHS.items() if v==day.month)
    return f'Оновлення даних за {day.day} {month}. Внаслідок атак на Запоріжжя та Запорізький район одна людина загинула, ще {x[1]} отримали поранення.'

def _committed_reports(store,article):
    if not _report(article):return ()
    with store.connect() as con:
        rows=con.execute('''SELECT a.* FROM articles a WHERE a.channel_id=3 AND a.id<>? AND a.stage='PUBLISHED' AND a.decision='PUBLISH'
          AND datetime(a.published_at)>=datetime(?, '-12 hours') AND datetime(a.published_at)<=datetime(?)
          AND (EXISTS(SELECT 1 FROM publication_delivery_journal j WHERE j.article_id=a.id AND j.channel_id=a.channel_id AND j.state='COMMITTED')
          OR EXISTS(SELECT 1 FROM delivery_receipt_archive j WHERE j.article_id=a.id AND j.channel_id=a.channel_id AND j.state='COMMITTED'))
          ORDER BY datetime(a.published_at) DESC LIMIT 200''',(int(field(article,'id') or 0),field(article,'source_published_at'),field(article,'source_published_at'))).fetchall()
    return rows

def recent_correction(store,article):
    for prior in _committed_reports(store,article):
        if text:=correction(article,prior):return text
    return ''

def recent_correction_duplicate(store,article):
    x=_report(article)
    if not x:return None
    for prior in _committed_reports(store,article):
        y=_report(prior)
        if not y or x[:2]!=y[:2]:continue
        day=x[0][0];month=next(k for k,v in _MONTHS.items() if v==day.month)
        exact=f'Оновлення даних за {day.day} {month}. Внаслідок атак на Запоріжжя та Запорізький район одна людина загинула, ще {x[1]} отримали поранення.'
        if field(prior,'final_text')==exact and ' '.join(x[2].split())==' '.join(y[2].split()):return int(field(prior,'id'))
    return None
