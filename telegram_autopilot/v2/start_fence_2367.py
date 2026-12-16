"""Retire unsent pre-start work before workers and collectors start."""
from .freshness_fence_241 import _aware
from datetime import datetime

def retire_prestart_unattempted_2367(store, started_at: str) -> int:
    started = _aware(started_at)
    if started is None:
        raise ValueError("RUNTIME_START_UNVERIFIED")
    retired = 0
    with store.transaction() as con:
        con.execute("BEGIN IMMEDIATE")
        rows = con.execute("""SELECT id,channel_id,source_published_at,discovered_at FROM articles
            WHERE stage IN ('COLLECTED','EXTRACTED','SELECTED','WRITTEN','QA_PASSED','READY')
            AND decision IN ('PENDING','PUBLISH')
            AND COALESCE(published_at,'')='' AND COALESCE(telegram_message_id,'')=''
            AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal d WHERE d.article_id=articles.id)
            AND NOT EXISTS(SELECT 1 FROM delivery_receipt_archive d WHERE d.article_id=articles.id)
            AND NOT EXISTS(SELECT 1 FROM editorial_actions e WHERE e.article_id=articles.id AND e.action IN ('publish_attempt','publish_now'))
            AND COALESCE(article_layout_json,'') NOT LIKE '%telegram_delivery%'""").fetchall()
        for row in rows:
            if int(row['channel_id']) in (1, 2):
                from .freshness_fence_241 import strict_runtime_source_rejection_2367
                cfg = con.execute('SELECT channel_mode,max_age_hours FROM channels WHERE id=?',(int(row['channel_id']),)).fetchone()
                if cfg and cfg['channel_mode']=='editorial' and not strict_runtime_source_rejection_2367(
                    row['source_published_at'],started_at,discovered_at=row['discovered_at'],now=datetime.fromisoformat(started_at.replace("Z","+00:00")),
                    rolling_window_hours=min(24,max(1,int(cfg['max_age_hours'] or 24))),allow_prestart=True,current_day_only=int(row['channel_id'])==1):
                    continue
            published = _aware(str(row['source_published_at'] or ''))
            if published is not None and published >= started:
                continue
            reason = 'SOURCE_FRESHNESS:' + ('SOURCE_PREDATES_RUNTIME_START' if published is not None else 'SOURCE_DATE_UNVERIFIED')
            con.execute("""UPDATE articles SET stage='ARCHIVED',decision='REJECT',blocked_by='QUALITY',
                reject_reason=?,status_detail=?,last_error_code='EDITORIAL_HARD_REJECT',last_error_detail=?,next_retry_at='' WHERE id=?""",
                (reason,reason,reason,row['id']))
            con.execute("UPDATE jobs SET state='DONE',lease_owner='',lease_until='',error_code='',error_detail='',updated_at=? WHERE article_id=?",(started_at,row['id']))
            retired += 1
    return retired
