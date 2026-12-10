"""2.3.27: READ-ONLY economics for actual OpenRouter charges vs Telegram receipts.

Do not equate OpenRouter account's 30-day spend with Autopilot's calendar month.
Historic AI rows lack article identity; report them as unattributed, not zero.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any

from .loghub import event

# Scoped to the channel worker, never inherited by provider-health threads.
_ACTIVE_ARTICLE: ContextVar[tuple[int,int]] = ContextVar('autopilot_ai_article_237',default=(0,0))


@contextmanager
def ai_article_scope(channel_id: int, article_id: int):
    marker = _ACTIVE_ARTICLE.set((int(channel_id),int(article_id)))
    try:
        yield
    finally:
        _ACTIVE_ARTICLE.reset(marker)


def current_ai_article() -> tuple[int,int]:
    return _ACTIVE_ARTICLE.get()


def _local_day(value: str) -> str:
    dt=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if dt.tzinfo is None:
        dt=dt.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return dt.astimezone(ZoneInfo('Europe/Kyiv')).date().isoformat()
    except Exception:
        # An embedded Windows build may lack tzdata; never shift dates based
        # on arbitrary server defaults.  As of Nov 2026 Kyiv is UTC+2.
        return dt.astimezone(timezone(timedelta(hours=2))).date().isoformat()


def _round_cost(value: Any) -> float:
    return round(max(0.0,float(value or 0.0)),6)


def _delivery_rows(con) -> list[Any]:
    return con.execute('''
      SELECT article_id,channel_id,committed_at FROM publication_delivery_journal
       WHERE state='COMMITTED' AND committed_at<>''
      UNION ALL
      SELECT a.article_id,a.channel_id,a.committed_at FROM delivery_receipt_archive a
       WHERE a.state='COMMITTED' AND a.committed_at<>''
         AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal p WHERE p.article_id=a.article_id)
    ''').fetchall()


def economics_snapshot(store: Any, *, now: datetime|None = None) -> dict[str,Any]:
    current=(now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff=current-timedelta(hours=24)
    trailing=current-timedelta(days=5)
    # UTC timestamp supplied rather than SQLite NOW makes tests deterministic.
    with store.connect() as con:
        usage=con.execute('''
           SELECT created_at,provider,model,purpose,channel_id,article_id,
                  actual_openrouter_usd FROM ai_usage_events
            WHERE datetime(created_at)>=datetime(?) AND datetime(created_at)<=datetime(?)
        ''',(trailing.isoformat(),current.isoformat())).fetchall()
        deliveries=_delivery_rows(con)
        states={int(row['id']):str(row['decision']) for row in
                con.execute('SELECT id,decision FROM articles WHERE id IN '
                            '(SELECT DISTINCT article_id FROM ai_usage_events '
                            "WHERE article_id>0 AND datetime(created_at)>=datetime(?))",
                            (cutoff.isoformat(),)).fetchall()}
    delivered_24=set()
    daily_delivered: dict[str,set[int]]=defaultdict(set)
    posted_by_channel: dict[str,set[int]]=defaultdict(set)
    for row in deliveries:
        try: at=datetime.fromisoformat(str(row['committed_at']).replace('Z','+00:00'))
        except ValueError: continue
        if at.tzinfo is None: at=at.replace(tzinfo=timezone.utc)
        if at>current: continue
        day=_local_day(str(row['committed_at']))
        article_id=int(row['article_id'])
        daily_delivered[day].add(article_id)
        if at>=cutoff:
            delivered_24.add(article_id)
            posted_by_channel[str(row['channel_id'])].add(article_id)
    cost_24=0.0; calls_24=0; unassigned=0.0
    by_purpose:dict[str,float]=defaultdict(float)
    by_model:dict[str,float]=defaultdict(float)
    by_channel:dict[str,float]=defaultdict(float)
    by_article:dict[int,float]=defaultdict(float)
    calendar:dict[str,float]=defaultdict(float)
    for row in usage:
        if str(row['provider'])!='openrouter': continue
        try:at=datetime.fromisoformat(str(row['created_at']).replace('Z','+00:00'))
        except ValueError:continue
        if at.tzinfo is None:at=at.replace(tzinfo=timezone.utc)
        amount=float(row['actual_openrouter_usd'] or 0.0)
        day=_local_day(str(row['created_at']))
        calendar[day]+=amount
        if at<cutoff:continue
        calls_24+=1; cost_24+=amount
        by_model[str(row['model'])]+=amount
        by_purpose[str(row['purpose'])]+=amount
        cid=int(row['channel_id'] or 0)
        aid=int(row['article_id'] or 0)
        if cid>0 and aid>0:
            by_channel[str(cid)]+=amount
            by_article[aid]+=amount
        else:
            unassigned+=amount
    unit=(round(cost_24/len(delivered_24),6) if delivered_24 else None)
    # 3 completed local calendar days, not today nor rolling-24h fiction.
    today=_local_day(current.isoformat())
    days=sorted(d for d in set(calendar)|set(daily_delivered) if d<today)[-3:]
    daily=[{'date':day,'actual_openrouter_usd':_round_cost(calendar.get(day,0)),
            'committed_posts':len(daily_delivered.get(day,set())),
            'usd_per_post':round(calendar[day]/len(daily_delivered[day]),6)
                if daily_delivered.get(day) else None}
           for day in days]
    # Pending drafts are not 'waste': published media gate may recover later.
    wasted_rejected=sum(val for aid,val in by_article.items() if states.get(aid)=='REJECT')
    spending_on_undelivered=sum(val for aid,val in by_article.items() if aid not in delivered_24)
    alerts=[]
    if unit is not None and unit>0.02:alerts.append('COST_PER_DELIVERED_GT_0_02')
    if cost_24>1.50:alerts.append('COST_LAST_24H_GT_1_50')
    if cost_24>0 and not delivered_24:alerts.append('SPEND_WITH_ZERO_DELIVERIES')
    if len(daily)==3 and all(r['committed_posts']>0 for r in daily):
        baseline=sum(r['usd_per_post'] for r in daily)/3
        if unit is not None and baseline>0 and unit>baseline*1.5:
            alerts.append('UNIT_COST_GT_3DAY_BASELINE_50_PERCENT')
    return {
        'scope':'operator_read_only_economics_237',
        'hours':24,'actual_openrouter_usd':_round_cost(cost_24),
        'openrouter_calls':calls_24,'committed_24h':len(delivered_24),
        'usd_per_committed_post':unit,
        'committed_by_channel':{cid:len(ids) for cid,ids in posted_by_channel.items()},
        'charged_by_channel_attributed':{k:_round_cost(v) for k,v in by_channel.items()},
        'charged_unattributed_legacy_or_non_article':_round_cost(unassigned),
        'charged_by_purpose':{k:_round_cost(v) for k,v in by_purpose.items()},
        'charged_by_model':{k:_round_cost(v) for k,v in by_model.items()},
        'rejected_article_cost_confirmed':_round_cost(wasted_rejected),
        'charged_to_articles_not_delivered_in_24h':_round_cost(spending_on_undelivered),
        'cost_partition_2381': {
            'delivered_in_window_usd': _round_cost(sum(v for a,v in by_article.items() if a in delivered_24)),
            'rejected_undelivered_usd': _round_cost(sum(v for a,v in by_article.items() if a not in delivered_24 and states.get(a)=='REJECT')),
            'other_undelivered_usd': _round_cost(sum(v for a,v in by_article.items() if a not in delivered_24 and states.get(a)!='REJECT')),
            'unattributed_usd': _round_cost(unassigned),
            'note': 'Current decision and receipt partition; not a breakdown of failed provider attempts.'},
        'calendar_days':daily,'alerts':alerts,
        'quality_approved_count':None,
        'note':'Historic usage lacks article IDs; delivery is not editorial approval; uncommitted drafts may publish later',
    }


def runtime_economics_snapshot(store: Any, started_at: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Exact current runtime window; recorded usage, not an invoice or quality verdict."""
    if not started_at:
        return {"scope": "not_running"}
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start = datetime.fromisoformat(started_at.replace('Z', '+00:00'))
    if start.tzinfo is None:
        return {"scope": "unavailable", "error": "START_TIME_MISSING_OFFSET"}
    if start > current:
        return {"scope": "unavailable", "error": "START_TIME_IN_FUTURE"}
    params = (start.isoformat(), current.isoformat())
    with store.connect() as con:
        rows = con.execute("""SELECT provider, model, purpose, COUNT(*) AS calls,
            COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens,
            COALESCE(SUM(actual_openrouter_usd),0) AS actual_openrouter_usd
            FROM ai_usage_events WHERE julianday(created_at)>=julianday(?) AND julianday(created_at)<=julianday(?)
            GROUP BY provider, model, purpose""", params).fetchall()
        deliveries = con.execute("""
            SELECT article_id,channel_id,committed_at FROM publication_delivery_journal
              WHERE state='COMMITTED' AND julianday(committed_at)>=julianday(?) AND julianday(committed_at)<=julianday(?)
            UNION ALL
            SELECT a.article_id,a.channel_id,a.committed_at FROM delivery_receipt_archive a
              WHERE a.state='COMMITTED' AND julianday(a.committed_at)>=julianday(?) AND julianday(a.committed_at)<=julianday(?)
                AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal p WHERE p.article_id=a.article_id)
        """, (*params,*params)).fetchall()
        rejected_spend = con.execute("""SELECT COUNT(DISTINCT u.article_id) AS articles,
                COALESCE(SUM(u.actual_openrouter_usd),0) AS usd
            FROM ai_usage_events u JOIN articles a ON a.id=u.article_id
            WHERE u.provider='openrouter' AND a.decision='REJECT'
              AND julianday(u.created_at)>=julianday(?) AND julianday(u.created_at)<=julianday(?)""", params).fetchone()
        article_usage = con.execute("""SELECT u.article_id, a.decision, a.blocked_by,
             COALESCE(SUM(u.actual_openrouter_usd),0) AS usd
             FROM ai_usage_events u LEFT JOIN articles a ON a.id=u.article_id
             WHERE u.provider='openrouter' AND julianday(u.created_at)>=julianday(?) AND julianday(u.created_at)<=julianday(?)
             GROUP BY u.article_id,a.decision,a.blocked_by""", params).fetchall()
        posts = con.execute("""SELECT p.article_id,p.channel_id,p.committed_at,p.primary_message_id,p.message_ids_json,p.media_count,
             a.title,a.final_text,a.canonical_source_url,a.ai_provider,a.ai_model,a.ready_at
             FROM publication_delivery_journal p JOIN articles a ON a.id=p.article_id
             WHERE p.state='COMMITTED' AND julianday(p.committed_at)>=julianday(?) AND julianday(p.committed_at)<=julianday(?)
             ORDER BY julianday(p.committed_at) DESC,p.id DESC LIMIT 100""", params).fetchall()
    ids = set(); channels = defaultdict(int)
    for row in deliveries:
        try:
            dt = datetime.fromisoformat(str(row['committed_at']).replace('Z','+00:00'))
        except ValueError:
            continue
        if dt.tzinfo is None or not start <= dt <= current:
            continue
        aid = int(row['article_id'])
        if aid not in ids:
            ids.add(aid); channels[str(row['channel_id'])] += 1
    partition = dict.fromkeys(('committed','rejected','waiting_quality','waiting_media','waiting_other','unattributed'),0.0)
    for r in article_usage:
        aid=int(r['article_id'] or 0)
        if aid in ids: key='committed'
        elif aid<=0 or r['decision'] is None: key='unattributed'
        elif r['decision']=='REJECT': key='rejected'
        elif r['blocked_by']=='QUALITY': key='waiting_quality'
        elif r['blocked_by']=='MEDIA': key='waiting_media'
        else: key='waiting_other'
        partition[key]+=float(r['usd'])
    post_rows = [dict(r) for r in posts]
    prepared_before = 0
    for row in post_rows:
        try:
            ready = datetime.fromisoformat(str(row['ready_at']).replace('Z', '+00:00'))
            if ready.tzinfo is None:
                raise ValueError('missing offset')
            row['preparation_window'] = 'before_runtime' if ready < start else 'ready_during_runtime'
            prepared_before += int(ready < start)
        except (ValueError, TypeError):
            row['preparation_window'] = 'unknown'
    # Distinguish delivery-window spend from the cost of preparing inherited READY.
    # Include all committed ids (not only the capped recent-post list). Historical
    # charges can be absent after retention; never treat missing history as an invoice.
    preparation = {k: {'posts':0,'runtime_openrouter_usd':0.0,'before_runtime_recorded_usd':0.0} for k in ('before_runtime','ready_during_runtime','unknown')}
    ready_by_id = {}; old_cost = {}
    with store.connect() as con:
        ordered = sorted(ids)
        for i in range(0,len(ordered),500):
            batch = ordered[i:i+500]; marks=','.join('?' for _ in batch)
            for r in con.execute(f'SELECT id,ready_at FROM articles WHERE id IN ({marks})',batch):
                ready_by_id[int(r['id'])]=r['ready_at']
            for r in con.execute(f"SELECT article_id,COALESCE(SUM(actual_openrouter_usd),0) AS usd FROM ai_usage_events WHERE provider='openrouter' AND julianday(created_at)<julianday(?) AND article_id IN ({marks}) GROUP BY article_id", (start.isoformat(),*batch)):
                old_cost[int(r['article_id'])]=float(r['usd'])
    runtime_cost={int(r['article_id'] or 0):float(r['usd']) for r in article_usage}
    for aid in ids:
        try:
            t=datetime.fromisoformat(str(ready_by_id.get(aid) or '').replace('Z','+00:00'))
            key='unknown' if t.tzinfo is None else ('before_runtime' if t<start else 'ready_during_runtime')
        except (ValueError,TypeError): key='unknown'
        bucket=preparation[key];bucket['posts']+=1;bucket['runtime_openrouter_usd']+=runtime_cost.get(aid,0.0);bucket['before_runtime_recorded_usd']+=old_cost.get(aid,0.0)
    for bucket in preparation.values():
        for key in ('runtime_openrouter_usd','before_runtime_recorded_usd'):bucket[key]=round(bucket[key],6)
    for post in post_rows:
        aid=int(post['article_id']);post['runtime_openrouter_usd']=round(runtime_cost.get(aid,0.0),6);post['before_runtime_recorded_usd']=round(old_cost.get(aid,0.0),6)
    usage = [dict(r) for r in rows]
    cost = sum(float(r['actual_openrouter_usd']) for r in usage if r['provider']=='openrouter')
    from .support_routes_2364 import SUPPORT_PURPOSES
    support = [r for r in usage if r['purpose'] in SUPPORT_PURPOSES]
    routing = {'direct_support_recorded_calls': sum(r['calls'] for r in support if r['provider'] != 'openrouter'),
               'openrouter_support_recorded_calls': sum(r['calls'] for r in support if r['provider'] == 'openrouter'),
               'non_openrouter_copy_recorded_calls': sum(r['calls'] for r in usage if r['provider'] != 'openrouter' and r['purpose'] in {'writer','final_editor','rewrite','complex_rewrite','content'}),
               'openrouter_copy_recorded_calls': sum(r['calls'] for r in usage if r['provider'] == 'openrouter' and r['purpose'] in {'writer','final_editor','rewrite','complex_rewrite','content'}),
               'support_openrouter_usd': round(sum(float(r['actual_openrouter_usd']) for r in support if r['provider'] == 'openrouter'),6),
               'note': 'Recorded responses, not all attempted HTTP calls; direct provider billing not verified.'}
    return {'scope':'runtime_since_start_2362','routing_2364':routing,'started_at':started_at,'through':current.isoformat(),
            'cost_partition_2383': {**{k:round(v,6) for k,v in partition.items()},
                'note':'Receipt/current decision partition of recorded charges; not a failed-attempt billing breakdown.'},
            'recorded_ai_calls':sum(r['calls'] for r in usage),
            'actual_openrouter_usd':round(cost,6),'committed_posts':len(ids),
            'usd_per_committed_post':round(cost/len(ids),6) if ids else None,
            'committed_by_channel':dict(channels),'by_model_purpose':usage,
            'recent_committed_posts':post_rows, 'recent_posts_limit':100,
            'preparation_cost_2390':{**preparation,'note':'Recorded article charges by preparation window, including retained historical charges; not complete lifetime cost or invoice.'},
            'recent_posts_prepared_before_runtime':prepared_before,
            'rejected_article_cost_current_decision_usd':round(float(rejected_spend['usd']),6),
            'rejected_article_count_with_recorded_calls':int(rejected_spend['articles']),
            'recent_posts_omitted':max(0,len(ids)-len(posts)),
            'post_text_note':'Stored article body, not an independently fetched Telegram rendering; archive may omit body.',
            'note':'Recorded usage during current runtime; pending charges and unrecorded provider billing may differ.'}
