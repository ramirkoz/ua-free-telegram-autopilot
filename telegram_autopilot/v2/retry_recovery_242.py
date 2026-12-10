"""One-time recovery of confirmed 2.4.1 prematurely closed retry jobs.
No historical replay, attempt reset, source-date rewrite or delivery bypass.
"""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import hashlib,json
from .freshness_fence_241 import _aware

META='retry_recovery_242'
CODES=('QUALITY_RETRY','WAITING_AI','AI_CAPACITY_WAIT','PIPELINE_RETRY','PIPELINE_EXCEPTION','TELEGRAM_VIDEO_PENDING','MEDIA_PREWRITE')

def _identity(a):
    return hashlib.sha256(json.dumps([a[k] for k in ('id','channel_id','source_id','source_published_at','discovered_at','canonical_source_url','raw_text')],ensure_ascii=False).encode()).hexdigest()

def _fresh(a, previous, current, hours):
    source,discovered=_aware(a['source_published_at']),_aware(a['discovered_at'])
    kyiv=ZoneInfo('Europe/Kyiv')
    return bool(source and discovered and previous and current and previous<=discovered<=current and source<=discovered+timedelta(minutes=2) and source.astimezone(kyiv).date()==current.astimezone(kyiv).date() and source>=current-timedelta(hours=max(1,min(24,int(hours)))) and (source>=previous or int(a['channel_id'])==2))

def recover(store,previous_started_at,started_at):
    previous,current=_aware(previous_started_at),_aware(started_at)
    if not previous or not current or not timedelta(0)<current-previous<=timedelta(hours=24):return {}
    with store.transaction() as con:
        con.execute('BEGIN IMMEDIATE')
        if con.execute('SELECT 1 FROM meta WHERE key=?',(META,)).fetchone():return {}
        rows=con.execute('''SELECT a.*,j.id AS retry_job_id,j.updated_at AS retry_updated_at,j.available_at AS retry_available_at,c.max_age_hours FROM articles a JOIN jobs j ON j.article_id=a.id AND j.job_type='process' JOIN channels c ON c.id=a.channel_id AND c.enabled=1 JOIN sources s ON s.id=a.source_id AND s.enabled=1 WHERE a.decision='PENDING' AND a.stage='DEDUPED' AND j.state='DONE' AND a.blocked_by IN ('QUALITY','AI','MEDIA') AND a.last_error_code=j.error_code AND j.error_code IN (?,?,?,?,?,?,?) AND a.next_retry_at<>'' AND a.next_retry_at=j.available_at AND COALESCE(a.published_at,'')='' AND COALESCE(a.telegram_message_id,'')='' AND COALESCE(a.ready_at,'')='' AND COALESCE(a.final_text,'')='' AND COALESCE(a.article_layout_json,'') NOT LIKE '%telegram_delivery%' AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal d WHERE d.article_id=a.id) AND NOT EXISTS(SELECT 1 FROM delivery_receipt_archive d WHERE d.article_id=a.id) AND NOT EXISTS(SELECT 1 FROM editorial_actions e WHERE e.article_id=a.id) AND NOT EXISTS(SELECT 1 FROM articles p WHERE p.channel_id=a.channel_id AND p.id<>a.id AND p.canonical_source_url=a.canonical_source_url AND p.stage='PUBLISHED') ORDER BY j.updated_at DESC LIMIT 100''',CODES).fetchall()
        markers={}; counts={}
        for a in rows:
            updated,available=_aware(a['retry_updated_at']),_aware(a['retry_available_at'])
            if not updated or not available or not previous<=updated<=current or available<=updated or not _fresh(a,previous,current,a['max_age_hours']):continue
            if not str(a['canonical_source_url']).startswith(('https://','http://')):continue
            # Re-run dedupe before additional AI; preserve the actual retry time and attempts.
            con.execute("UPDATE articles SET stage='EXTRACTED' WHERE id=?",(a['id'],))
            con.execute("UPDATE jobs SET state='WAITING',lease_owner='',lease_until='',updated_at=? WHERE id=?",(started_at,a['retry_job_id']))
            markers[str(a['id'])]=_identity(a)
            counts[int(a['channel_id'])]=counts.get(int(a['channel_id']),0)+1
        con.execute('INSERT INTO meta(key,value) VALUES(?,?)',(META,json.dumps({'started_at':started_at,'previous':previous_started_at,'articles':markers})))
        con.commit()
        return counts

def allowed(store,channel,a,started_at,*,now=None):
    """Exception only for this recovery run and exact original source identity."""
    current=now or datetime.now().astimezone()
    if current.tzinfo is None:return False
    with store.connect() as con:
        row=con.execute('SELECT value FROM meta WHERE key=?',(META,)).fetchone()
        if not row:return False
        try:m=json.loads(row[0])
        except (ValueError,TypeError):return False
        if m.get('started_at')!=started_at or m.get('articles',{}).get(str(a['id']))!=_identity(a):return False
        if not _fresh(a,_aware(m.get('previous','')),_aware(current.isoformat()),channel.max_age_hours):return False
        if a['published_at'] or a['telegram_message_id'] or 'telegram_delivery' in str(a['article_layout_json']):return False
        if con.execute('SELECT 1 FROM publication_delivery_journal WHERE article_id=? UNION ALL SELECT 1 FROM delivery_receipt_archive WHERE article_id=? UNION ALL SELECT 1 FROM editorial_actions WHERE article_id=?',(a['id'],)*3).fetchone():return False
        return bool(con.execute('SELECT 1 FROM sources WHERE id=? AND enabled=1',(a['source_id'],)).fetchone())
