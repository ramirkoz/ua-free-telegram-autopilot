"""Local, committed-only photo history for regional incident updates."""
import hashlib
import json
from .event_memory import _delivered, _v
from .regional_incident_2373 import same_group, facts
from .visual_media_dedupe import _fingerprint, _same_image

def _daily_group(a,b):
    from .regional_daily_event_231 import regional_daily_facts, _source_time
    from datetime import timedelta
    if _v(a,"channel_id")!="3" or _v(b,"channel_id")!="3": return False
    fa,fb=regional_daily_facts(a),regional_daily_facts(b)
    ta,tb=_source_time(a),_source_time(b)
    return bool(fa and fb and ta and tb and abs(ta-tb)<=timedelta(hours=18)
                and fa["report_day"]==fb["report_day"] and fa["place"]==fb["place"]
                and fa["strikes"] is not None and fa["strikes"]==fb["strikes"])

def _eligible(article):
    from .regional_daily_event_231 import regional_daily_facts
    return _v(article,"channel_id")=="3" and bool(facts(article) or regional_daily_facts(article))

def _ensure(con):
    con.execute("""CREATE TABLE IF NOT EXISTS regional_photo_2373 (
        article_id INTEGER NOT NULL, sha256 TEXT NOT NULL,
        signature_json TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(article_id,sha256))""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_regional_photo_2373_time ON regional_photo_2373(recorded_at)")

def _sig(item):
    if getattr(item,"kind","")!="image" or not getattr(item,"data",b""):
        return None
    raw=item.data
    return hashlib.sha256(raw).hexdigest(),_fingerprint(raw)

def remember(store,article,items):
    aid=int(_v(article,"id"))
    if not _eligible(article) or not _delivered(store,3,aid):
        return
    values=[v for x in items if (v:=_sig(x))]
    with store.connect() as con:
        _ensure(con)
        con.executemany("INSERT OR IGNORE INTO regional_photo_2373(article_id,sha256,signature_json) VALUES(?,?,?)",
                        [(aid,h,json.dumps(s)) for h,s in values])

def remove_repeated(store,article,items):
    if not _eligible(article): return list(items),0
    aid=int(_v(article,"id"))
    with store.connect() as con:
        _ensure(con)
        records=con.execute("""SELECT p.sha256,p.signature_json,a.*
          FROM regional_photo_2373 p JOIN articles a ON a.id=p.article_id
          WHERE a.channel_id=3 AND a.id<>? AND a.stage='PUBLISHED'
          AND datetime(p.recorded_at)>=datetime('now','-48 hours')
          AND (EXISTS (SELECT 1 FROM publication_delivery_journal j WHERE j.article_id=a.id AND j.channel_id=3 AND j.state='COMMITTED')
            OR EXISTS (SELECT 1 FROM delivery_receipt_archive h WHERE h.article_id=a.id AND h.channel_id=3 AND h.state='COMMITTED'))
          ORDER BY p.recorded_at DESC LIMIT 400""",(aid,)).fetchall()
    prior=[]
    for r in records:
        if not (same_group(article,r) or _daily_group(article,r)): continue
        try: prior.append((str(r["sha256"]),json.loads(r["signature_json"])))
        except (ValueError,TypeError): continue
    out=[]
    for item in items:
        val=_sig(item)
        if val is None or not any(val[0]==h or _same_image(val[1],s) for h,s in prior):
            out.append(item)
    return out,len(items)-len(out)
