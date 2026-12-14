import hashlib,json,time,xml.etree.ElementTree as ET
from types import SimpleNamespace as NS
from unittest.mock import patch
from telegram_autopilot.media_provenance_2414 import (KEY,page_receipt,receipt,evidence_for,feed_receipt,filter_bundle,verify_prepared,central_source_video,schema_matches,retry_legacy_vision_once)
from telegram_autopilot.v2.media_pipeline import MediaItem,MediaBundle
from telegram_autopilot.article_extractor import extract_article_content
from telegram_autopilot.player_integrity_2412 import metadata_verdict,validated_metadata_title,check_prepared_player
from telegram_autopilot import media_engine_246 as engine
PAGE='https://example.org/apple-accessibility-film'
TITLE='Apple Latest Accessibility Film Reigns as the Week Best Work'
PHOTO='https://cdn.example.org/apple-film.jpg'
FOREIGN='https://cdn.example.org/Arsenal-Cannon-Scarf.jpg'
PLAYER='https://www.youtube.com/watch?v=abcdefghijk'
OTHER='https://www.youtube.com/watch?v=4JZxIa_J3es'

def html(body,head=''):
    return f'<html><head><title>{TITLE}</title><link rel="canonical" href="{PAGE}">{head}</head><body><article><h1>{TITLE}</h1><p>Apple released a two minute accessibility film.</p>{body}</article></body></html>'

def article(r,title=TITLE,url=PAGE):return dict(id=1,title=title,source_url=url,canonical_source_url=url,article_layout_json=json.dumps({KEY:[r]}),raw_text='')

def test_scope_and_foreign_link_and_schema_identity():
    foreign={"@context":"https://schema.org","@type":"NewsArticle","headline":"Apple Arsenal Cannon Scarf","url":"https://example.org/scarf","image":FOREIGN}
    h=html(f'<img src="{PHOTO}"><a href="/scarf"><img src="{FOREIGN}"></a><div class="related-posts"><iframe src="{OTHER}"></iframe></div><iframe src="{PLAYER}"></iframe>',f'<script type="application/ld+json">{json.dumps(foreign)}</script>')
    r=page_receipt(h,PAGE,TITLE);keys={(k,u) for k,u,p in r['assets']}
    assert ('image',PHOTO) in keys and ('video',PLAYER) in keys
    assert ('image',FOREIGN) not in keys and ('video',OTHER) not in keys
    assert not schema_matches(foreign,TITLE,PAGE)
    assert FOREIGN not in [x[1] for x in page_receipt(h,PAGE,TITLE)['assets']]
    e=extract_article_content(h,PAGE)
    assert evidence_for(dict(title=TITLE,source_url=PAGE,article_layout_json=e.layout_json))
    assert not evidence_for(article(r,url='https://example.org/other'))
    assert not page_receipt(h.replace(PAGE,'https://example.org/other'),PAGE,TITLE)['assets']

def test_jsonld_graph_exact_reference_not_sibling():
    nodes=[{'@type':'NewsArticle','url':PAGE,'headline':TITLE,'video':{'@id':PAGE+'#video'}},{'@type':'VideoObject','@id':PAGE+'#video','embedUrl':PLAYER,'name':'Apple Accessibility Film'},{'@type':'VideoObject','@id':PAGE+'#other','embedUrl':OTHER,'name':'Apple Lucid unrelated'}]
    h=html('',f'<script type="application/ld+json">{json.dumps({"@graph":nodes})}</script>')
    r=page_receipt(h,PAGE,TITLE);assert ['video',PLAYER,'ARTICLE_SCHEMA_VIDEO'] in r['assets'];assert not any(a[1]==OTHER for a in r['assets'])

def test_exact_media_rss_item_only():
    n=ET.fromstring(f'<item xmlns:media="http://search.yahoo.com/mrss/"><media:group><media:content url="{PHOTO}" medium="image"/></media:group><enclosure url="https://cdn.example.org/movie.mp4" type="video/mp4"/><description><thumbnail url="{FOREIGN}"/></description><content url="{FOREIGN}"/></item>')
    r=feed_receipt(n,PAGE,TITLE);assert len(r['assets'])==2;assert not any(a[1]==FOREIGN for a in r['assets'])

def test_exact_asset_not_lookalike_query_and_bytes():
    data=b'fixture';digest=hashlib.sha256(data).hexdigest()
    proof=(('image',PHOTO,'ARTICLE_DOM'),)
    b=MediaBundle((MediaItem('image',PHOTO),MediaItem('image',PHOTO+'?id=foreign')),provenance=proof)
    b=filter_bundle(b);assert b.items==(MediaItem('image',PHOTO),)
    m=NS(kind='image',source_url=PHOTO,data=data,digest=digest)
    assert verify_prepared(b,[m])=='PASS'
    m.data=b'wrong';assert verify_prepared(b,[m])=='MEDIA_PREPARED_DIGEST_MISMATCH_2414'
    m.source_url=PHOTO+'?id=foreign';assert verify_prepared(b,[m])=='MEDIA_PROVENANCE_MISSING_2414'
    tg=MediaBundle((MediaItem('image',FOREIGN),),source_kind='telegram');assert filter_bundle(tg)==tg

def test_central_trailer_never_substituted_even_missing_player():
    a=dict(title='Lady Gaga joins The Witcher IV',raw_text='',source_url='https://example.org/witcher-first-look-trailer')
    assert central_source_video(a,())
    assert not central_source_video(dict(title='Video game engine',raw_text='',source_url='https://example.org/video-game-engine'),())
    b=MediaBundle((MediaItem('image',PHOTO),),provenance=(('image',PHOTO,'ARTICLE_DOM'),('video',PLAYER,'ARTICLE_PLAYER')),central_source_video=True)
    assert filter_bundle(b).items==(MediaItem('video',PLAYER),)
    assert filter_bundle(b,{PLAYER}).items==(MediaItem('image',PHOTO),)

def test_provider_id_and_download_receipt():
    assert metadata_verdict('Where no man has gone before Sandvik underground drill has a robot captain','Lucid EV podcast')!='PASS'
    assert metadata_verdict('Lady Gaga Joins The Witcher IV as Aurelia','The Witcher IV Official Trailer')=='PASS'
    assert metadata_verdict('Director Nez takes us inside Steve Buscemi World of Tanks Xmas Extravaganza','World of Tanks Steve Buscemi Xmas Extravaganza')=='PASS'
    valid={'id':'abcdefghijk','webpage_url':PLAYER,'title':'Apple Accessibility Film'}
    assert validated_metadata_title(valid,PLAYER)=='Apple Accessibility Film'
    assert not validated_metadata_title(dict(valid,id='4JZxIa_J3es'),PLAYER)
    d=b'video';dig=hashlib.sha256(d).hexdigest();m=NS(kind='video',source_url=PLAYER,data=d,digest=dig)
    with patch.object(engine,'_CACHE',{PLAYER:(time.monotonic(),d)}),patch.object(engine,'_PROOF',{}):
        assert check_prepared_player(m,TITLE)=='MEDIA_ENGINE_PREPARED_RECEIPT_MISSING'
        engine._PROOF[PLAYER]=(dig,'Apple Accessibility Film')
        assert check_prepared_player(m,TITLE)=='PASS'
        engine._PROOF[PLAYER]=(dig,'Lucid EV podcast')
        assert check_prepared_player(m,TITLE)!='PASS'

def test_receipt_safe_one_time_migration():
    import sqlite3
    from contextlib import contextmanager
    con=sqlite3.connect(':memory:')
    con.executescript('''CREATE TABLE articles(id INTEGER,channel_id INTEGER,source_id INTEGER,stage TEXT,decision TEXT,blocked_by TEXT,last_error_code TEXT,next_retry_at TEXT,published_at TEXT,telegram_message_id TEXT,article_layout_json TEXT);
    CREATE TABLE channels(id INTEGER,enabled INTEGER); CREATE TABLE sources(id INTEGER,enabled INTEGER);
    CREATE TABLE publication_delivery_journal(article_id INTEGER); CREATE TABLE delivery_receipt_archive(article_id INTEGER); CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
    INSERT INTO channels VALUES(2,1); INSERT INTO sources VALUES(1,1);
    INSERT INTO articles VALUES(1,2,1,'READY','PUBLISH','MEDIA','VISION_NO_CAPABLE_MODEL','2026-12-11T16:00:00+02:00','','','{}');
    INSERT INTO articles SELECT 2,channel_id,source_id,stage,decision,blocked_by,'VISION_UNRELATED',next_retry_at,published_at,telegram_message_id,article_layout_json FROM articles WHERE id=1;
    INSERT INTO articles SELECT 3,channel_id,source_id,stage,decision,blocked_by,last_error_code,next_retry_at,published_at,telegram_message_id,article_layout_json FROM articles WHERE id=1;
    INSERT INTO publication_delivery_journal VALUES(3);
    INSERT INTO articles SELECT 4,channel_id,source_id,stage,decision,blocked_by,'CENTRAL_VIDEO_REQUIRED_2387',next_retry_at,published_at,telegram_message_id,article_layout_json FROM articles WHERE id=1;''')
    @contextmanager
    def transaction():
        with con:yield con
    store=NS(transaction=transaction);stamp='2026-12-11T15:45:00+02:00'
    assert retry_legacy_vision_once(store,stamp)==2
    assert con.execute('SELECT next_retry_at FROM articles WHERE id IN (1,2)').fetchall()==[(stamp,)]*2
    assert con.execute('SELECT next_retry_at FROM articles WHERE id IN (3,4)').fetchall()==[('2026-12-11T16:00:00+02:00',)]*2
    assert retry_legacy_vision_once(store,stamp)==0
    con.close()

def test_download_writes_and_checks_same_run_metadata(tmp_path):
    from collections import OrderedDict
    import pytest
    def run(args,*a,**kw):
        assert '--write-info-json' in args
        out=args[args.index('--output')+1]
        from pathlib import Path
        p=Path(out);p.write_bytes(b'video')
        p.with_suffix('.info.json').write_text(json.dumps({'id':'abcdefghijk','webpage_url':PLAYER,'title':'Apple Accessibility Film'}))
    with patch.object(engine,'_CACHE',OrderedDict()),patch.object(engine,'_PROOF',{}),patch.object(engine,'_FAILED',OrderedDict()),patch.object(engine,'_root',return_value=tmp_path),patch.object(engine,'_installed',return_value=tmp_path),patch.object(engine,'_run',side_effect=run) as actual,patch.object(engine,'validate_file'):
        data=engine.download_player(PLAYER)
        assert engine._PROOF[PLAYER]==(hashlib.sha256(data).hexdigest(),'Apple Accessibility Film')
        assert engine.download_player(PLAYER)==data and actual.call_count==1
        with pytest.raises(engine.MediaEngineError,match='METADATA_IDENTITY_MISMATCH'):engine.download_player(OTHER)
