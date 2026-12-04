"""Read-only, bounded recent media-log aggregation; unknown history is not zero."""
from __future__ import annotations
from datetime import datetime, timedelta
import json
import re


def recent_video_outcomes(logs_dir, *, now=None):
    now = now or datetime.now().astimezone()
    cut=now-timedelta(hours=1)
    records={}
    limited=False
    readable=False
    for stream in ('media','publish'):
        path=logs_dir/f'{stream}.log'
        try:
            with path.open('rb') as f:
                f.seek(0,2); size=f.tell(); start=max(0,size-512*1024)
                f.seek(start); buf=f.read()
            readable=True
            if start: limited=True
        except OSError: continue
        lines=buf.decode('utf-8',errors='replace').splitlines()
        for line in lines[1 if start else 0:]:
            m=re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3})\s+\w+\s+\S+\s+(.*?)\s+(\{.*\})$',line)
            if not m:continue
            try:
                stamp=datetime.strptime(m.group(1),'%Y-%m-%d %H:%M:%S,%f').astimezone()
                if stamp<cut or stamp>now:continue
                event=m.group(2); d=json.loads(m.group(3))
                if not isinstance(d,dict):continue
                aid=int(d.get('article_id') or 0)
                if not aid:continue
            except (ValueError,TypeError):continue
            if not any(k in d for k in ('video_expected_2381','prepared_video_count_2381','published_video_count_2381','failed_video_count_2381')):continue
            r=records.setdefault(aid,{'expected':False,'selected':0,'prepared':0,'failed':0,'committed':None,'outcome':None})
            r['expected'] |= bool(d.get('video_expected_2381'))
            for source,key in [('selected_video_count_2381','selected'),('prepared_video_count_2381','prepared'),('failed_video_count_2381','failed')]:
                r[key]=max(r[key],int(d.get(source) or 0))
            if stream=='publish' and event in {'published local-upload media with caption','published text','published text after media preparation failure'} and 'published_video_count_2381' in d:
                r['committed']=int(d['published_video_count_2381']);r['outcome']=str(d.get('media_outcome') or '')
    return {'scope':'bounded_recent_log_tail_2381','window_minutes':60,'log_available':readable,'tail_truncated':limited,
            'expected_articles_observed':sum(r['expected'] for r in records.values()),
            'selected_video_articles_observed':sum(r['selected']>0 for r in records.values()),
            'prepared_video_articles_observed':sum(r['prepared']>0 for r in records.values()),
            'download_failed_articles_observed':sum(r['failed']>0 for r in records.values()),
            'committed_video_articles_observed':sum((r['committed'] or 0)>0 for r in records.values()),
            'video_files_committed_observed':sum(r['committed'] or 0 for r in records.values()),
            'link_only_articles_observed':sum(r['outcome']=='VIDEO_LINK_ONLY' for r in records.values()),
            'video_expected_not_delivered_observed':sum(r['outcome']=='VIDEO_EXPECTED_NOT_DELIVERED' for r in records.values()),
            'note':'Observed new-format events only, not historic or independently fetched Telegram attachments; incomplete tails are lower bounds.'}
