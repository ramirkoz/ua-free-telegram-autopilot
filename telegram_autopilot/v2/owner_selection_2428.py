"""Latest owner labels are private, advisory and bounded; never publication proof."""
from __future__ import annotations
import hashlib
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from .editorial_core_24 import field
from .editorial_engine_248 import _norm, _vec
from ..paths import tools_dir, _reject_reparse_chain

REVISION='owner-selection-20261219-v1'
LEGACY_REVISION='owner-selection-20261218-v1'
ROLES={'science':1,'creative':2}
MAX_ASSET=250_000

@lru_cache(maxsize=4)
def read_asset(path, mtime_ns, size):
    if not 0<size<=MAX_ASSET: raise ValueError('OWNER_SELECTION_SIZE')
    raw=Path(path).read_bytes()
    data=json.loads(raw)
    if data.get('revision') not in (REVISION,LEGACY_REVISION) or set(data.get('channels',{}))!={'1','2'}:
        raise ValueError('OWNER_SELECTION_SCHEMA')
    result={}
    for key,rows in data['channels'].items():
        if not isinstance(rows,list) or not 1<=len(rows)<=300:raise ValueError('OWNER_SELECTION_ROWS')
        seen=set();df=Counter()
        for row in rows:
            if set(row)!={'title','label'} or not isinstance(row['title'],str) or not 1<=len(row['title'])<=500 or type(row['label']) is not int or row['label'] not in (0,1):raise ValueError('OWNER_SELECTION_LABEL')
            norm=_norm(row['title'])
            if not norm or norm in seen:raise ValueError('OWNER_SELECTION_DUPLICATE')
            seen.add(norm)
            words=norm.split();df.update(set(words+[a+' '+b for a,b in zip(words,words[1:])]))
        idf={k:1+math.log((1+len(rows))/(1+n)) for k,n in df.items()}
        result[int(key)]=(idf,tuple((r['title'],r['label'],_vec(r['title'],idf)) for r in rows))
    return result,hashlib.sha256(raw).hexdigest()

def load_asset():
    for name in ('owner_selection_2429.json','owner_selection_2428.json'):
        try:
            p=tools_dir()/'EditorialEngine'/name
            _reject_reparse_chain(p);st=p.stat()
            return read_asset(str(p),st.st_mtime_ns,st.st_size)
        except (OSError,ValueError,KeyError,TypeError,RuntimeError,AttributeError,OverflowError):
            continue
    return {},''

def match(asset, channel_id, title):
    row=asset.get(int(channel_id))
    if not row:return [],0
    idf,items=row;v=_vec(title,idf)
    if not v:return [],0
    ranked=sorted(((sum(x*other.get(k,0) for k,x in v.items()),t,lab) for t,lab,other in items),reverse=True)
    # Exact normalized title is an explicit owner choice, still not an approval.
    exact=next(((t,lab) for _,t,lab in ranked if _norm(t)==_norm(title)),None)
    if exact:
        t,lab=exact
        return [{'title':t,'owner_topic':'consider' if lab else 'reject','match':'exact_title'}], (1 if lab else -1)
    examples=[]
    for lab in (0,1):
        item=next((x for x in ranked if x[2]==lab and x[0]>=.20),None)
        if item:
            sim,t,_=item
            examples.append({'title':t,'owner_topic':'consider' if lab else 'reject','match':'related_title'})
    # Similarity is noisy. Only a small work-order preference, and only with
    # meaningful support; neither resemblance nor lack of it may reject a row.
    near=[(sim,lab) for sim,_,lab in ranked[:5] if sim>=.20]
    score=sum(sim*(2*lab-1) for sim,lab in near)/sum(sim for sim,_ in near) if near else 0
    return examples, max(-.6,min(.6,score))

def context(role,article):
    if role not in ROLES:return {},{}
    asset,sha=load_asset()
    samples,score=match(asset,ROLES[role],field(article,'title'))
    if not sha:return {},{'state':'UNAVAILABLE'}
    return ({'examples':samples,'meaning':'Оцінки власника 18–19.12; Так = тема допустима, не автоматична публікація. Схожість не доказ факту, дати чи дозволу.'} if samples else {},
            {'state':'ADVISORY_ONLY','sha256':sha,'example_count':len(samples),'rank_signal':round(score,3)})

def order(rows,channel_id):
    if len(rows)<2 or channel_id not in (1,2):return rows
    asset,_=load_asset()
    if not asset:return rows
    return [row for _,row in sorted(enumerate(rows),key=lambda pair:pair[0]-2.0*match(asset,channel_id,field(pair[1],'rank_title',field(pair[1],'title')))[1])]

def can_repair_reject(review,role):
    """Allow one normal paid repair of a copy-only rejection. Factual/topic
    rejection, missing evidence and safety failures remain manual/reject."""
    if role not in ROLES or review.get('verdict')!='reject':return False
    reason=str(review.get('reason_uk','')).strip().upper()
    if 'NO_STORY' in reason or re.search(r'НЕБЕЗПЕЧ|НЕПІДТВЕРДЖ|НЕ ВІДПОВІДАЄ|НЕМАЄ НОВИЗНИ|НЕ ВАРТА УВАГИ',reason):return False
    checks=review.get('checks',{})
    issues=review.get('issues',[])
    return bool(checks.get('grounded') is True and checks.get('complete') is True and checks.get('lead') is True
                and issues and all(i.get('type') in ('calque','padding') for i in issues))
