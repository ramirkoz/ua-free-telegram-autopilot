"""Bounded, source-owned video evidence. No player scraping, access bypass or replay."""
from __future__ import annotations
import json
import re
from urllib.parse import urljoin, urlsplit

# Avoid "video game", "video card", and accidental 'watch' substrings.
_CENTRAL = re.compile(r"(?iu)\b(?:video(?![ -]+(?:games?|gaming|cards?|calls?)\b)|footage|trailer|teaser|featurette|campaign film|brand film|music video|commercial film|stop[ -]motion animation|відео(?!ігр|гро|карт)|відеоролик\w*|трейлер\w*|тизер\w*|рекламн\w*\s+ролик\w*)\b")
_BODY = re.compile(r"(?iu)\b(?:watch\s+(?:the|this|our)\s+(?:video|trailer|clip)|(?:video|trailer)\s+(?:below|above)|(?:the|this)\s+(?:video|clip|footage)\s+(?:shows|captures|reveals|demonstrates)|footage\s+of\s+(?:the\s+)?(?:incident|event|test|demonstration)\s+(?:shows|captures|reveals)|дивіться\s+відео|на\s+відео\s+(?:видно|показано)|у\s+відеоролику\s+показано)\b")

_RESTORED_FILM = re.compile(r"(?iu)\b(?:cartoon|animated short|film(?![ -]+(?:camera|stock|projector|scanner|equipment)\b))\b[^.!?]{0,180}\brestor(?:ed|ation)\b|\brestored\b[^.!?]{0,100}\b(?:cartoon|animated short|film(?![ -]+(?:camera|stock|projector|scanner|equipment)\b))\b")

_FILM_246 = re.compile(r"(?iu)\b(?:accessibility film|advertising film|advertisement film|animated short|artist short|short film|short animation|ad film|рекламн\w*\s+фільм\w*|короткометраж\w*)\b")

def central_video_signal(title: str, body: str = "") -> bool:
    # Owner-observed demonstration, not a blanket ban on model-building photos.
    if re.fullmatch(r"(?i)making a giant working r/c hovercraft",str(title or "").strip()): return True
    return bool(_CENTRAL.search(str(title or "")) or _FILM_246.search(str(title or "")) or _RESTORED_FILM.search(str(title or "")) or _BODY.search(str(body or "")[:6000]))

def source_video_evidence(layout) -> bool:
    if not isinstance(layout, dict): return False
    diag = layout.get('media_diagnostics') or {}
    if isinstance(diag, dict) and diag.get('video_provenance') in {'jsonld_video','bound_page_video'} and str(layout.get('featured_video') or '').startswith(('video|','iframe|')):
        return True
    return any(isinstance(x,dict) and x.get('type')=='media' and x.get('kind')=='video' and x.get('video_provenance') in {'article_html5','rss_enclosure'} for x in (layout.get('blocks') or []))

def rss_video_blocks(node, base: str) -> list[dict]:
    # Feed item enclosures and media:content, not HTML description images or arbitrary URLs.
    result = []
    for element in node.iter():
        tag = str(element.tag).rsplit('}',1)[-1].casefold()
        a = {str(k).rsplit('}',1)[-1].casefold():str(v) for k,v in element.attrib.items()}
        if tag not in {'enclosure','content','link'} or not a.get('type','').casefold().startswith('video/'):
            continue
        if tag=='link' and a.get('rel','').casefold()!='enclosure': continue
        url = urljoin(base,a.get('url') or a.get('href') or '')
        try: parsed=urlsplit(url)
        except ValueError: continue
        if not (a.get('url') or a.get('href')) or parsed.scheme not in {'http','https'} or not parsed.hostname: continue
        if any(x['url']==url for x in result): continue
        result.append({'type':'media','kind':'video','url':url,'index':len(result)+1,'position':0.25,'video_provenance':'rss_enclosure','context':'RSS video enclosure'})
        if len(result)>=3: break
    return result

def merge_rss_video_layout(page_json: str, feed_json: str) -> str:
    try:
        page=json.loads(page_json); feed=json.loads(feed_json or '{}')
        if not isinstance(page,dict) or not isinstance(feed,dict): return page_json
        blocks=page.get('blocks') or []
        if not isinstance(blocks,list): return page_json
        if any(isinstance(b,dict) and b.get('kind')=='video' for b in blocks) or str(page.get('featured_video') or '').startswith('video|'): return page_json
        extra=[b for b in (feed.get('blocks') or []) if isinstance(b,dict) and b.get('kind')=='video' and b.get('video_provenance')=='rss_enclosure'][:3]
        if not extra:return page_json
        page['blocks']=[*blocks,*extra]
        return json.dumps(page,ensure_ascii=False,separators=(',',':'))
    except (TypeError,ValueError): return page_json

def video_delivery_outcome(expected: bool, delivered: int, link: bool, ordinary: str) -> str:
    if delivered: return 'COMPLETE' # actual count separately reported; preserve legacy COMPLETE consumers
    if link: return 'VIDEO_LINK_ONLY'
    if expected: return 'VIDEO_EXPECTED_NOT_DELIVERED'
    return ordinary


def valid_video_container(data: bytes, mime: str) -> bool:
    """Cheap sanity check, not decoder or codec validation. Only web preflight."""
    if not isinstance(data, bytes) or len(data)<12: return False
    if data.startswith(b'\x1a\x45\xdf\xa3'): return str(mime).lower() in {'video/webm','video/x-matroska'}
    # ISO BMFF / QuickTime. Walk a small bounded prefix of top-level boxes.
    offset=0
    for _ in range(6):
        if offset+8>len(data):return False
        size=int.from_bytes(data[offset:offset+4],'big'); typ=data[offset+4:offset+8]
        if typ==b'ftyp':return 12<=size<=len(data)-offset
        if typ==b'moov':return 8<=size<=len(data)-offset and str(mime).lower()=='video/quicktime'
        if typ not in {b'free',b'wide',b'skip',b'mdat'} or size<8 or offset+size>min(len(data),256*1024):return False
        offset+=size
    return False


def completion_failure_kind(exc: Exception) -> str:
    detail=str(exc).casefold()
    if 'empty assistant response' in detail or 'reasoning but no final content' in detail or 'empty final content' in detail:
        return 'PROVIDER_EMPTY_OUTPUT'
    if 'qa:' in detail or 'quality' in detail and 'reject' in detail:
        return 'EDITORIAL_QA'
    return 'OTHER_FAILURE'


def preserve_video_source_snapshot(layout: dict, url: str, title: str, body: str) -> None:
    """Maintain one persisted lead while retaining bounded scoped video candidates.

    This is metadata of the same article, never a second publication bundle,
    never a neighbor or a source from another article. A new source refresh
    replaces the layout in the existing storage path.
    """
    if layout.get('video_source_snapshot_2381') or not url or not title: return
    from .video_links import scoped_video_links
    if not (source_video_evidence(layout) or scoped_video_links(layout) or str(layout.get('featured_video') or '').startswith(('video|','iframe|')) or any(isinstance(b,dict) and b.get('type')=='media' and b.get('kind') in {'video','iframe'} for b in (layout.get('blocks') or []))): return
    if not any(isinstance(b,dict) and b.get('type')=='media' for b in (layout.get('blocks') or [])) and not layout.get('featured_video'): return
    # Only existing source fields, bounded to actual media blocks; never duplicate raw text.
    keep={k:layout[k] for k in ('featured','featured_meta','featured_video','media_diagnostics','page_image_assets','article_identity','video_links','video_embed_count','source_kind') if k in layout}
    keep['blocks']=[b for b in (layout.get('blocks') or []) if isinstance(b,dict) and b.get('type')=='media'][:24]
    layout['video_source_snapshot_2381']={'source_url':url,'title':title,'layout':keep}


def original_video_source_layout(layout_json: str, url: str, title: str) -> str:
    try:
        layout=json.loads(layout_json)
        if not isinstance(layout,dict):return layout_json
        snap=layout.get('video_source_snapshot_2381')
        if not isinstance(snap,dict) or snap.get('source_url')!=url or snap.get('title')!=title or layout.get('source_kind')=='telegram':return layout_json
        source=snap.get('layout')
        if not isinstance(source,dict):return layout_json
        if (layout.get('article_identity') or {}).get('status')=='MISMATCH':return layout_json
        return json.dumps(source,ensure_ascii=False,separators=(',',':'))
    except (ValueError,TypeError,AttributeError):return layout_json
