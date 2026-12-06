"""Bounded cumulative observations since this runtime start (not Telegram truth).
Retain deduplicated observed article IDs across scans and log rotations. No DB writes.
"""
from datetime import datetime
from pathlib import Path
import json
import re
import time
import threading

_LINE=re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3})\s+\w+\s+\S+\s+(.*?)\s+(\{.*\})$')
_TERMINAL={'published local-upload media with caption','published text','published text after media preparation failure'}

class RuntimeVideoCounter:
    def __init__(self):
        self._lock=threading.Lock(); self._start=''; self._records={}; self._last=0.; self._limited=False; self._read=False

    def snapshot(self, logs_dir, started_at, *, now=None, force=False):
        with self._lock:
            if self._start != started_at:
                self._start=started_at; self._records={}; self._last=0.; self._limited=False; self._read=False
            try:
                start=datetime.fromisoformat(str(started_at).replace('Z','+00:00'))
                if start.tzinfo is None: raise ValueError
            except (TypeError,ValueError): return {'scope':'runtime_start_unavailable_2382','log_available':False}
            now=now or datetime.now().astimezone()
            if force or time.monotonic()-self._last>=60 or not self._last:
                self._last=time.monotonic()
                for stream in ('media','publish'):
                    # Read bounded tails including rotations, newest first;
                    # records persist even once earlier files rotate away.
                    remaining=4*1024*1024
                    for i in range(6):
                        p=Path(logs_dir)/(f'{stream}.log'+(f'.{i}' if i else ''))
                        try:
                            with p.open('rb') as f:
                                f.seek(0,2); size=f.tell(); offset=max(0,size-remaining); f.seek(offset); buf=f.read(remaining)
                        except OSError:
                            if i==0:self._limited=True
                            continue
                        self._read=True; remaining-=len(buf)
                        if offset:self._limited=True
                        lines=buf.decode('utf-8',errors='replace').splitlines()
                        for line in lines[1 if offset else 0:]:
                            if 'video_' not in line or '2381' not in line:continue
                            m=_LINE.match(line)
                            if not m:continue
                            try:
                                stamp=datetime.strptime(m[1],'%Y-%m-%d %H:%M:%S,%f').astimezone()
                                if not start<=stamp<=now:continue
                                d=json.loads(m[3]); aid=int(d.get('article_id') or 0)
                                if not aid:continue
                                expected=bool(d.get('video_expected_2381'))
                                counts=[int(d.get(k) or 0) for k in ('selected_video_count_2381','prepared_video_count_2381','failed_video_count_2381')]
                                committed=d.get('published_video_count_2381')
                                if committed is not None:committed=int(committed)
                            except (ValueError,TypeError,AttributeError):continue
                            if not (expected or any(counts) or committed):continue
                            if aid not in self._records and len(self._records)>=50000:
                                self._limited=True;continue
                            r=self._records.setdefault(aid,{'expected':False,'selected':0,'prepared':0,'failed':0,'committed':None,'stamp':None,'outcome':''})
                            r['expected']|=expected
                            for k,n in zip(('selected','prepared','failed'),counts):r[k]=max(r[k],n)
                            if stream=='publish' and m[2] in _TERMINAL and committed is not None and (r['stamp'] is None or stamp>=r['stamp']):
                                r['committed']=committed;r['stamp']=stamp;r['outcome']=str(d.get('media_outcome') or '')
                        if remaining<=0:
                            self._limited=True;break
                
            records=self._records.values()
            return {'scope':'runtime_accumulated_observations_2382','started_at':started_at,'log_available':self._read,'scan_bounded_or_unreadable':self._limited,
                'expected_articles_observed':sum(r['expected'] for r in records),
                'selected_video_articles_observed':sum(r['selected']>0 for r in records),
                'prepared_video_articles_observed':sum(r['prepared']>0 for r in records),
                'download_failed_articles_observed':sum(r['failed']>0 for r in records),
                'committed_video_articles_observed':sum((r['committed'] or 0)>0 for r in records),
                'video_files_committed_observed':sum(r['committed'] or 0 for r in records),
                'link_only_articles_observed':sum(r['outcome']=='VIDEO_LINK_ONLY' for r in records),
                'video_expected_not_delivered_observed':sum(r['outcome']=='VIDEO_EXPECTED_NOT_DELIVERED' for r in records),
                'expected_without_terminal_observed':sum(r['expected'] and r['committed'] is None for r in records),
                'note':'Lower bounds of retained observations; reset on runtime start, not independent Telegram verification. Missing logs and unknown commits are not zero.'}
