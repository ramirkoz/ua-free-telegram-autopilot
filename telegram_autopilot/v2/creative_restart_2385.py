"""One-time, receipt-safe reconsideration of unsent creative candidates."""
from .freshness_fence_241 import strict_runtime_source_rejection_2367
from .editorial_integrity_2385 import creative_evidence
from .editorial_owner_2368 import source_reason, role


def recover_creative_2385(store, started_at):
    channel=store.get_channel(2)
    if channel is None or role(channel)!='creative' or not channel.enabled: return 0
    hours=min(24,max(1,int(channel.max_age_hours or 24)))
    from .freshness_fence_241 import _aware
    now=_aware(started_at)
    if now is None: return 0
    with store.transaction() as con:
        con.execute('BEGIN IMMEDIATE')
        if con.execute("SELECT 1 FROM meta WHERE key='creative_recovery_2385_done'").fetchone(): return 0
        rows=con.execute("""SELECT a.* FROM articles a JOIN jobs j ON j.article_id=a.id AND j.job_type='process'
            WHERE a.channel_id=2 AND a.decision='REJECT' AND a.stage IN ('ARCHIVED','SELECTED')
            AND (a.reject_reason='SOURCE_FRESHNESS:SOURCE_PREDATES_RUNTIME_START' OR a.reject_reason LIKE 'VIRALITY_2369_REJECT:%')
            AND j.state='DONE' AND COALESCE(a.published_at,'')='' AND COALESCE(a.telegram_message_id,'')=''
            AND ((COALESCE(a.final_text,'')='' AND COALESCE(a.draft_text,'')='' AND COALESCE(a.ready_at,'')='')
                 OR (a.reject_reason='SOURCE_FRESHNESS:SOURCE_PREDATES_RUNTIME_START' AND COALESCE(a.ready_at,'')<>'' AND COALESCE(a.final_text,'')<>''))
            AND COALESCE(a.article_layout_json,'') NOT LIKE '%telegram_delivery%'
            AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal d WHERE d.article_id=a.id)
            AND NOT EXISTS(SELECT 1 FROM delivery_receipt_archive d WHERE d.article_id=a.id)
            AND NOT EXISTS(SELECT 1 FROM editorial_actions e WHERE e.article_id=a.id)
            AND NOT EXISTS(SELECT 1 FROM jobs k WHERE k.article_id=a.id AND k.state<>'DONE')
            AND NOT EXISTS(SELECT 1 FROM articles p WHERE p.channel_id=a.channel_id AND p.id<>a.id
              AND p.canonical_source_url=a.canonical_source_url AND p.stage='PUBLISHED')
            ORDER BY julianday(a.source_published_at) DESC,a.id DESC LIMIT 150""").fetchall()
        count=0
        for row in rows:
            if count>=8: break
            if strict_runtime_source_rejection_2367(row['source_published_at'],started_at,discovered_at=row['discovered_at'],now=now,rolling_window_hours=hours,allow_prestart=True): continue
            if source_reason(channel,row): continue
            if row['reject_reason'].startswith('VIRALITY_') and not creative_evidence(row): continue
            if row['ready_at'] and row['final_text']:
                # Previously READY, retired solely by the old startup rule.
                # Re-enter ordinary publisher, including full reader/QA/media gates.
                con.execute("UPDATE articles SET stage='READY',decision='PUBLISH',blocked_by='NONE',reject_reason='',status_detail='RESTORED_FRESH_READY_2385',last_error_code='',last_error_detail='',next_retry_at='' WHERE id=?",(row['id'],))
                count+=1
                continue
            con.execute("""UPDATE articles SET stage='COLLECTED',decision='PENDING',blocked_by='NONE',reject_reason='',status_detail='',last_error_code='',last_error_detail='',next_retry_at='' WHERE id=?""",(row['id'],))
            con.execute("""UPDATE jobs SET state='QUEUED',lease_owner='',lease_until='',error_code='',error_detail='',available_at=?,updated_at=? WHERE article_id=? AND job_type='process'""",(started_at,started_at,row['id']))
            count+=1
        con.execute("INSERT INTO meta(key,value) VALUES('creative_recovery_2385_done',?)",(started_at,))
        return count
