"""Deterministic article-to-asset evidence. No visual inference or AI requests.

A receipt is produced only by original-page DOM/structured data or explicit
feed item media. Exact asset URLs, not fuzzy image identities, authorize upload.
Provenance does not assert the publisher's illustration is factually correct.
"""
from __future__ import annotations
import hashlib
import json
import re
import unicodedata
from urllib.parse import urljoin, urlsplit, parse_qsl, unquote

KEY = "media_provenance_2414"
_MAX = 96
_NOISE = re.compile(r"(?i)(?:^|[-_\s])(?:related|recommended|recommendation|read-more|more-stories|also-read|popular-posts|trending|sidebar|newsletter|social-share|author-bio|byline|avatar|ad-slot|ad-unit|advertisement|outbrain|taboola|footer|comments?|playlist|promo-widget)(?:$|[-_\s])")
_TRACKING = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "ref_src"})
_IMAGE_EXT = re.compile(r"(?i)\.(?:jpe?g|png|webp|gif|avif|bmp|tiff?)$")
_VIDEO_EXT = re.compile(r"(?i)\.(?:mp4|m4v|mov|webm)$")


def page_key(url):
    try:
        p=urlsplit(str(url or ""))
        if p.scheme not in {"https","http"} or not p.hostname or p.username or p.password or p.port not in (None,80,443):return None
        q=tuple(sorted((k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.casefold().startswith("utm_") and k.casefold() not in _TRACKING))
        return (p.hostname.casefold().removeprefix("www."),p.path.rstrip("/") or "/",q)
    except (ValueError,TypeError):return None


def same_page(a,b):
    x,y=page_key(a),page_key(b)
    return bool(x and x==y)


def _headline(s):
    return re.findall(r"[^\W_]+",unicodedata.normalize("NFKC",str(s or "")).casefold())


def same_headline(a,b):
    x,y=_headline(a),_headline(b)
    if not x or not y:return False
    if x==y:return True
    x,y=set(x),set(y)
    return len(x&y)>=3 and len(x&y)/max(len(x),len(y))>=0.85


def asset_key(kind,url):
    from .video_links import canonical_video_url
    kind=str(kind or "").casefold();url=str(url or "").strip()
    if kind in {"iframe","video"}:
        if player:=canonical_video_url(url):return ("video",player)
    if kind not in {"image","video"}:return None
    try:
        p=urlsplit(url)
        if p.scheme not in {"http","https"} or not p.hostname or p.username or p.password or p.port not in (None,80,443):return None
    except ValueError:return None
    return (kind,url)


def receipt(page,title,assets):
    if not page_key(page) or not _headline(title):return {"version":1,"page":page,"headline":title,"assets":[]}
    out=[];seen=set()
    for kind,url,proof in assets:
        k=asset_key(kind,url)
        if not k or (k,proof) in seen:continue
        seen.add((k,proof));out.append([*k,proof])
        if len(out)>=_MAX:break
    return {"version":1,"page":page,"headline":title,"assets":out}


def schema_matches(node,title,page):
    from .article_extractor import _node_url_candidates
    headline=node.get("headline") or node.get("name") or ""
    refs=[urljoin(page,v) for key in ("mainEntityOfPage","url","@id") for v in _node_url_candidates(node.get(key)) if v]
    # Explicit foreign identity is a veto, even with overlapping title words.
    if refs and not all(same_page(page,v) for v in refs):return False
    if headline and title and not same_headline(headline,title):return False
    return bool(refs or (headline and title and same_headline(headline,title)))


def _scope(s,title,page):
    h=[x for x in s.find_all("h1") if same_headline(x.get_text(" ",strip=True),title)]
    if len(h)!=1:return None
    heading=h[0]
    root=heading.find_parent("article")
    if root is not None and not any(_blocked(x) for x in [root,*root.parents]):return root
    body=s.select('[itemprop="articleBody"], .article-body, .article-content, .entry-content, .post-content')
    body=[x for x in body if not any(_blocked(p) for p in [x,*x.parents]) and x.find("p")]
    body=[x for x in body if not any(y is not x and y in x.parents for y in body)]
    if len(body)==1:
        shared=next((p for p in heading.parents if p in body[0].parents),None)
        if shared and shared.name not in {"html","body","[document]"} and len(shared.find_all("h1"))==1:return body[0]
    main=heading.find_parent("main")
    if main is not None and len(main.find_all("h1"))==1:return main
    return None


def _blocked(el):
    return el.name in {"aside","nav","footer","form"} or bool(_NOISE.search(" ".join([str(el.get("id","")),*map(str,el.get("class",[])),str(el.get("aria-label",""))])))


def _within(el,root,page):
    for p in [el,*el.parents]:
        if p is root:return True
        if p.name=="article" or _blocked(p):return False
        if p.name=="a" and p.get("href"):
            href=urljoin(page,str(p["href"]));path=urlsplit(href).path
            if not same_page(page,href) and not _IMAGE_EXT.search(path) and not _VIDEO_EXT.search(path):return False
    return False


def page_receipt(html,page,title):
    from bs4 import BeautifulSoup
    from .article_extractor import (_jsonld_nodes,_node_types,_ARTICLE_TYPES,_image_values,_video_object_values,_best_srcset,editorial_media_candidate,_safe_og_featured)
    from .media import decode_media
    from .browser_media_249 import discover_in_html
    if not html or len(html)>8_000_000 or not page_key(page) or not title:return receipt(page,title,[])
    try:
        s=BeautifulSoup(html,"html.parser")
        canonical=s.select_one('link[rel="canonical"]')
        og=s.find("meta",attrs={"property":"og:url"})
        for value in [canonical.get("href") if canonical else None,og.get("content") if og else None]:
            if value and not same_page(page,urljoin(page,str(value))):return receipt(page,title,[])
        assets=[]
        def add(kind,url,proof,**kw):
            if not url:return
            url=editorial_media_candidate(page,str(url),**kw)
            if url and asset_key(kind,url):assets.append((kind,url,proof))
        root=_scope(s,title,page)
        if root is not None:
            for el in root.find_all(["img","video","source","iframe","embed","object"]):
                if not _within(el,root,page):continue
                if el.name=="img" or (el.name=="source" and el.find_parent("picture")):
                    # Match the extractor's explicit lazy-image attributes; exact
                    # URLs are still bound to this independently scoped DOM node.
                    urls=[el.get(k) for k in ("data-src","data-lazy-src","data-original","data-original-src","data-image-src","data-image")]
                    urls.extend(_best_srcset(str(el.get(k) or "")) for k in ("data-srcset","data-lazy-srcset","srcset"))
                    urls.append(el.get("src"))
                    for url in urls:
                        add("image",url,"ARTICLE_DOM",alt=str(el.get("alt") or ""))
                elif el.name=="video" or (el.name=="source" and el.find_parent("video")):
                    for url in (el.get("src"),el.get("data-src")):
                        if url and (_VIDEO_EXT.search(urlsplit(urljoin(page,str(url))).path) or str(el.get("type") or "").startswith("video/")):add("video",url,"ARTICLE_HTML5")
                else:
                    from .video_links import canonical_video_url
                    for url in (el.get("src"),el.get("data-src"),el.get("data-lazy-src"),el.get("data")):
                        if url and canonical_video_url(urljoin(page,str(url))):add("iframe",url,"ARTICLE_PLAYER")
            # Independent lazy-widget scan only when no concrete player was found.
            if not any(k in {"video","iframe"} for k,_,_ in assets):
                from .video_recovery_2381 import central_video_signal
                if central_video_signal(title,root.get_text(" ",strip=True)[:6000]) or root.select_one("[data-video-id], [data-youtube-id], [data-player-url], [data-embed-url], [data-iframe-src]"):
                    player,reason=discover_in_html(html,page,title)
                    if player and reason=="FOUND":add("iframe",player,"ARTICLE_PLAYER")
        nodes=_jsonld_nodes(html)
        articles=[n for n in nodes if _node_types(n)&_ARTICLE_TYPES and schema_matches(n,title,page)]
        # Repeated identical JSON-LD blocks are common CMS output. Conflicting
        # matching Article nodes still do not constitute independent proof.
        articles=list({json.dumps(a,sort_keys=True,ensure_ascii=False):a for a in articles}.values())
        if len(articles)==1:
            a=articles[0]
            for key in ("image","thumbnailUrl","primaryImageOfPage"):
                for url in _image_values(a.get(key)):add("image",url,"ARTICLE_SCHEMA_IMAGE",featured=True)
            video=a.get("video")
            refs=video if isinstance(video,list) else [video]
            for v in refs:
                if not isinstance(v,dict):continue
                if "videoobject" not in _node_types(v) and v.get("@id"):
                    matches=[n for n in nodes if n.get("@id")==v.get("@id") and "videoobject" in _node_types(n)]
                    if len(matches)==1:v=matches[0]
                if "videoobject" not in _node_types(v):continue
                encoded,poster=_video_object_values(v,page)
                if encoded:
                    kind,url=decode_media(encoded);add(kind,url,"ARTICLE_SCHEMA_VIDEO")
                    if poster:
                        kind,url=decode_media(poster);add(kind,url,"ARTICLE_SCHEMA_POSTER",featured=True)
        # OG-only artwork requires the existing asset-level title/URL proof;
        # never approve a generic og:image simply because og:url matches.
        def meta(name):
            el=s.find("meta",attrs={"property":name}) or s.find("meta",attrs={"name":name})
            return str(el.get("content") or "") if el else ""
        if same_page(page,meta("og:url")) and same_headline(title,meta("og:title")):
            encoded=_safe_og_featured(meta("og:image"),meta("og:image:alt"),title,meta_title=meta("og:title"),meta_url=meta("og:url"),meta_type=meta("og:type"),base_url=page)
            if encoded:
                kind,url=decode_media(encoded);add(kind,url,"ARTICLE_OG_ASSET",featured=True)
        return receipt(page,title,assets)
    except (ValueError,TypeError,RecursionError,AttributeError):return receipt(page,title,[])


def feed_receipt(node,page,title):
    """Only explicit item-level RSS/Atom enclosure or Media RSS namespace."""
    assets=[]
    for element in list(node)+[x for group in node if str(group.tag)=="{http://search.yahoo.com/mrss/}group" for x in group]:
        tag=str(element.tag);local=tag.rsplit("}",1)[-1].lower();a=element.attrib
        rss=tag.startswith("{http://search.yahoo.com/mrss/}") and local in {"content","thumbnail"}
        enclosure=local=="enclosure" or (tag=="{http://www.w3.org/2005/Atom}link" and a.get("rel")=="enclosure")
        if not (rss or enclosure):continue
        mime=str(a.get("type") or "").lower();medium=str(a.get("medium") or "").lower()
        kind="video" if mime.startswith("video/") or (rss and medium=="video") else "image" if mime.startswith("image/") or (rss and (local=="thumbnail" or medium=="image")) else ""
        raw=a.get("url") or a.get("href")
        if raw and kind:assets.append((kind,urljoin(page,raw),"RSS_ITEM_VIDEO" if kind=="video" else "RSS_ITEM_IMAGE"))
    return receipt(page,title,assets)


def _field(article,k):
    try:return article[k]
    except (KeyError,IndexError,TypeError):return getattr(article,k,"")


def evidence_for(article):
    try:layout=json.loads(str(_field(article,"article_layout_json") or "{}"))
    except (ValueError,TypeError):return ()
    if not isinstance(layout,dict) or (layout.get("article_identity") or {}).get("status")=="MISMATCH":return ()
    records=layout.get(KEY) or []
    if not isinstance(records,list):return ()
    pages=[_field(article,"canonical_source_url"),_field(article,"source_url")]
    title=_field(article,"title");out=[]
    allowed={"ARTICLE_DOM","ARTICLE_HTML5","ARTICLE_PLAYER","ARTICLE_SCHEMA_IMAGE","ARTICLE_SCHEMA_VIDEO","ARTICLE_SCHEMA_POSTER","ARTICLE_OG_ASSET","RSS_ITEM_VIDEO","RSS_ITEM_IMAGE","BROWSER_EXACT_PLAYER"}
    for r in records[:3]:
        if not isinstance(r,dict) or r.get("version")!=1 or not any(same_page(p,r.get("page")) for p in pages) or not same_headline(title,r.get("headline")):continue
        entries=r.get("assets")
        if not isinstance(entries,list):continue
        for a in entries[:_MAX]:
            if isinstance(a,list) and len(a)==3 and a[2] in allowed and (k:=asset_key(a[0],a[1])):
                value=(*k,a[2])
                if value not in out:out.append(value)
    return tuple(out)


def central_source_video(article,assets):
    from .video_recovery_2381 import central_video_signal
    title=str(_field(article,"title") or "");raw=str(_field(article,"raw_text") or "")
    if central_video_signal(title,raw):return True
    path=unquote(urlsplit(str(_field(article,"canonical_source_url") or _field(article,"source_url") or "")).path).replace("-"," ").replace("_"," ")
    # A source slug explicitly promising a trailer is evidence even when the
    # player extraction failed. Do not substitute a still for that missing clip.
    return bool(re.search(r"(?i)\b(?:(?:first look|official|reveal|teaser|launch|gameplay) trailer|campaign film|brand film|animated short)\b",path))


def filter_bundle(bundle,excluded=()):
    from dataclasses import replace
    from .media import media_identity
    from .v2.media_pipeline import MediaItem
    if bundle.source_kind=="telegram":return bundle
    keys={(k,u) for k,u,_ in bundle.provenance}
    excluded_ids={media_identity(k,u) for u in excluded for k in ("image","video")}
    def ok(k,u):return asset_key(k,u) in keys and media_identity(k,u) not in excluded_ids
    items=tuple(i for i in bundle.items if ok(i.kind,i.url))
    fallback=tuple(i for i in bundle.video_fallback_items if ok(i.kind,i.url))
    links=tuple(u for u in bundle.video_links if ok("video",u))
    lead=bundle.video_link if ok("video",bundle.video_link) else ""
    if bundle.central_source_video and not any(i.kind=="video" for i in items) and not bundle.media_validation_error:
        # A unique independently scoped original player/direct video can rescue
        # an old lexical selection miss. External provider identity gate still runs.
        candidates=tuple(dict.fromkeys(u for k,u,p in bundle.provenance if k=="video" and p in {"ARTICLE_HTML5","ARTICLE_PLAYER","ARTICLE_SCHEMA_VIDEO","RSS_ITEM_VIDEO","BROWSER_EXACT_PLAYER"} and ok(k,u)))
        if len(candidates)==1:
            video=MediaItem("video",candidates[0])
            if getattr(bundle,"gallery_required_2422",False):
                # Reserved space for the central video, never replace a gallery.
                if len(items)<10: items=(video,)+items;fallback=()
            else: items=(video,);fallback=()
    reasons=dict(bundle.drop_reasons)
    rejected=sum(not ok(i.kind,i.url) for i in bundle.items)
    if rejected:reasons["unproven_asset_2414"]=rejected
    return replace(bundle,items=items,video_fallback_items=fallback,video_links=links,video_link=lead,drop_reasons=tuple(sorted(reasons.items())))


def verify_prepared(bundle,items):
    keys={(k,u) for k,u,_ in bundle.provenance}
    chosen={asset_key(i.kind,i.url) for i in bundle.items}
    for item in items:
        if asset_key(item.kind,item.source_url) not in keys&chosen:return "MEDIA_PROVENANCE_MISSING_2414"
        if not item.data or hashlib.sha256(item.data).hexdigest()!=item.digest:return "MEDIA_PREPARED_DIGEST_MISMATCH_2414"
    return "PASS"


def retry_legacy_vision_once(store,started_at):
    """Advance only unsent READY clocks after ordinary freshness and receipt fences."""
    with store.transaction() as con:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM meta WHERE key='provenance_retry_2414'").fetchone():return 0
        count=con.execute("""UPDATE articles SET next_retry_at=? WHERE stage='READY' AND decision='PUBLISH' AND blocked_by='MEDIA'
            AND last_error_code LIKE 'VISION_%' AND (next_retry_at='' OR datetime(next_retry_at)>datetime(?))
            AND COALESCE(published_at,'')='' AND COALESCE(telegram_message_id,'')=''
            AND COALESCE(article_layout_json,'') NOT LIKE '%telegram_delivery%'
            AND EXISTS(SELECT 1 FROM channels c WHERE c.id=articles.channel_id AND c.enabled=1)
            AND EXISTS(SELECT 1 FROM sources s WHERE s.id=articles.source_id AND s.enabled=1)
            AND NOT EXISTS(SELECT 1 FROM publication_delivery_journal d WHERE d.article_id=articles.id)
            AND NOT EXISTS(SELECT 1 FROM delivery_receipt_archive d WHERE d.article_id=articles.id)""",(started_at,started_at)).rowcount
        con.execute("INSERT INTO meta(key,value) VALUES('provenance_retry_2414',?)",(started_at,))
        return count
