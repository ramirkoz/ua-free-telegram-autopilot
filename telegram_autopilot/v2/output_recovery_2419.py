"""Bounded editorial continuity and exact-media candidate admission.
No source timestamp rewrite, no delivery retry, no text-only or player bypass.
"""
from __future__ import annotations
import json
import re
from .freshness_fence_241 import strict_runtime_source_rejection_2367, _aware

_STRONG_IMAGE = frozenset(('ARTICLE_SCHEMA_IMAGE','RSS_ITEM_IMAGE','ARTICLE_OG_ASSET'))

def scope_media(layout_json, fallback, evidence, *, source_url=""):
    """Prefer independently verified renditions BEFORE lexical/binary deduplication.

    Preserve source context on every retained block. Never re-create a block
    explicitly rejected as a widget or foreign article via a bare proof URL.
    Only explicit article metadata or RSS-item images may add missing blocks;
    a DOM/player receipt alone cannot manufacture a new candidate here.
    """
    from ..media_provenance_2414 import asset_key
    from ..media import decode_media, media_identity
    from ..media_pipeline import _layout_items, _site_widget_media_2330, _foreign_story_image_reason
    try:
        layout=json.loads(layout_json or '{}')
    except (ValueError,TypeError):
        return layout_json,fallback
    if not isinstance(layout,dict) or layout.get('source_kind')=='telegram': return layout_json,fallback
    keys={(k,u) for k,u,_ in evidence}
    strong={u for k,u,p in evidence if k=='image' and p in _STRONG_IMAGE}
    blocks=layout.get('blocks') or []
    if not isinstance(blocks,list): return layout_json,fallback
    featured,body=_layout_items(layout_json,[])
    veto={media_identity(x.kind,x.url) for x in body if _site_widget_media_2330(x) or _foreign_story_image_reason(x,source_url=source_url)}
    strong={u for u in strong if media_identity("image",u) not in veto}
    keys={key for key in keys if media_identity(*key) not in veto}
    existing=set()
    kept=[]
    for b in blocks:
        if not isinstance(b,dict) or b.get('type')!='media':
            kept.append(b);continue
        key=asset_key(b.get('kind','image'),b.get('url',''))
        if key: existing.add(key)
        if key not in keys: continue
        # Existing context/link, dimensions and caption are kept. Hard vetoes
        # continue to run in the ordinary media classifier.
        if key[0]=='image' and key[1] in strong:
            b=dict(b,schema_verified=True)
        kept.append(b)
    for field in ('featured','featured_video'):
        value=layout.get(field)
        if not value: continue
        key=asset_key(*decode_media(value))
        if key: existing.add(key)
        if key not in keys:
            layout.pop(field,None)
            if field=='featured': layout.pop('featured_meta',None)
        elif field=='featured' and key[0]=='image' and key[1] in strong:
            meta=layout.get('featured_meta') or {}
            if isinstance(meta,dict): layout['featured_meta']=dict(meta,provenance='exact_item_image_2419')
    # Stable receipt order, at most eight independent additions per article.
    added=0
    for k,u,p in evidence:
        if k!='image' or p not in _STRONG_IMAGE or u not in strong or (k,u) in existing: continue
        kept.append({'type':'media','kind':'image','url':u,'index':len(kept)+1,
                     'position':0.12,'schema_verified':True,'context':'exact article image receipt'})
        existing.add((k,u));added+=1
        if added>=8: break
    layout['blocks']=kept
    return json.dumps(layout,ensure_ascii=False),[x for x in fallback if asset_key(*decode_media(x)) in keys]


def recover_science(store, started_at, *, midnight=False):
    """One-time re-admission of untouched start or calendar rejects.
    All actual selection/QA/provenance and final delivery gates still run.
    """
    from .editorial_owner_2368 import role, source_reason
    from datetime import datetime
    channel=store.get_channel(1)
    now=_aware(started_at)
    if now is None or channel is None or not channel.enabled or role(channel)!='science':return 0
    local=datetime.fromisoformat(started_at.replace('Z','+00:00'))
    hours=min(24,max(1,int(channel.max_age_hours or 24)))
    with store.transaction() as con:
        con.execute('BEGIN IMMEDIATE')
        key='science_midnight_2425' if midnight else 'science_continuation_2419'
        reason='SOURCE_FRESHNESS:' + ('SOURCE_NOT_CURRENT_DAY' if midnight else 'SOURCE_PREDATES_RUNTIME_START')
        if con.execute('SELECT 1 FROM meta WHERE key=?',(key,)).fetchone():return 0
        rows=con.execute("""SELECT a.*,j.id AS restore_job_id FROM articles a
          JOIN jobs j ON j.article_id=a.id AND j.job_type='process' AND j.state='DONE'
          JOIN sources s ON s.id=a.source_id AND s.enabled=1
          WHERE a.channel_id=1 AND a.stage='ARCHIVED' AND a.decision='REJECT'
          AND a.reject_reason=? AND COALESCE(a.duplicate_of,0)=0
          AND a.last_error_code='EDITORIAL_HARD_REJECT'
          AND COALESCE(a.published_at,'')='' AND COALESCE(a.telegram_message_id,'')=''
          AND ((COALESCE(a.ready_at,'')='' AND COALESCE(a.draft_text,'')='' AND COALESCE(a.final_text,'')='' AND j.attempts=0)
            OR (COALESCE(a.ready_at,'')<>'' AND COALESCE(a.final_text,'')<>''))
          AND COALESCE(a.article_layout_json,'') NOT LIKE '%telegram_delivery%'
          AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal d WHERE d.article_id=a.id)
          AND NOT EXISTS(SELECT 1 FROM delivery_receipt_archive d WHERE d.article_id=a.id)
          AND NOT EXISTS(SELECT 1 FROM editorial_actions e WHERE e.article_id=a.id)
          AND NOT EXISTS(SELECT 1 FROM jobs k WHERE k.article_id=a.id AND k.state<>'DONE')
          AND NOT EXISTS(SELECT 1 FROM articles p WHERE p.channel_id=1 AND p.id<>a.id AND p.canonical_source_url=a.canonical_source_url AND p.stage='PUBLISHED')
          ORDER BY CASE WHEN a.ready_at<>'' THEN 0 ELSE 1 END, julianday(a.source_published_at) DESC,a.id DESC LIMIT 100""",(reason,)).fetchall()
        count=0
        for row in rows:
            if count>=8:break
            if strict_runtime_source_rejection_2367(row['source_published_at'],started_at,discovered_at=row['discovered_at'],now=local,rolling_window_hours=hours,allow_prestart=True,current_day_only=not midnight):continue
            if midnight:
                from .science_slots_2425 import fits, next_slot
                if not fits(channel,row['source_published_at'],next_slot(channel,now=local)):continue
            if source_reason(channel,row):continue
            if row['ready_at'] and row['final_text']:
                con.execute("UPDATE articles SET stage='READY',decision='PUBLISH',blocked_by='NONE',reject_reason='',status_detail='RESTORED_FRESH_SCIENCE',last_error_code='',last_error_detail='',next_retry_at='' WHERE id=?",(row['id'],))
                count+=1
                continue
            con.execute("UPDATE articles SET stage='COLLECTED',decision='PENDING',blocked_by='NONE',reject_reason='',status_detail='RESTORED_FRESH_SCIENCE',last_error_code='',last_error_detail='',next_retry_at='' WHERE id=?",(row['id'],))
            con.execute("UPDATE jobs SET state='QUEUED',lease_owner='',lease_until='',error_code='',error_detail='',available_at=?,updated_at=? WHERE id=?",(started_at,started_at,row['restore_job_id']))
            count+=1
        con.execute('INSERT INTO meta(key,value) VALUES(?,?)',(key,started_at))
        return count


def prewrite_retry(store,job,article_id,detail,base):
    """Separate media retries from AI quality budgets; cap at four actual misses."""
    old=str(job['error_detail'] or '') if job['error_code']=='MEDIA_PREWRITE' else ''
    match=re.search(r'\[media_attempt_2419=(\d+)\]$',old)
    attempt=min(4,int(match.group(1))+1) if match else 1
    if attempt>=4:
        with store.transaction() as con:
            con.execute('BEGIN IMMEDIATE')
            count=con.execute("""UPDATE articles SET stage='ARCHIVED',decision='REJECT',blocked_by='MEDIA',
              reject_reason='MEDIA_PREWRITE_EXHAUSTED_2419',last_error_code='MEDIA_PREWRITE_EXHAUSTED_2419',last_error_detail=?,next_retry_at=''
              WHERE id=? AND stage NOT IN ('READY','PUBLISHED') AND decision='PENDING'
              AND COALESCE(published_at,'')='' AND COALESCE(telegram_message_id,'')=''
              AND COALESCE(article_layout_json,'') NOT LIKE '%telegram_delivery%'
              AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal WHERE article_id=articles.id)
              AND NOT EXISTS(SELECT 1 FROM delivery_receipt_archive WHERE article_id=articles.id)
              AND NOT EXISTS(SELECT 1 FROM editorial_actions WHERE article_id=articles.id)""",(detail[:1500],article_id)).rowcount
            if count:
                con.execute("UPDATE jobs SET state='DONE',lease_owner='',lease_until='',error_code='MEDIA_PREWRITE_EXHAUSTED_2419',error_detail=? WHERE id=? AND article_id=?",(detail[:1500],int(job['id']),article_id))
                return None
    from .domain import BlockedBy
    delay=min(7200,max(600,int(base))*2**(attempt-1))
    store.defer_job(int(job['id']),blocked_by=BlockedBy.MEDIA,error_code='MEDIA_PREWRITE',detail=f'{detail[:1500]} [media_attempt_2419={attempt}]',retry_seconds=delay,count_attempt=False)
    return delay
