"""Exact-article player discovery using an isolated, optional Playwright browser.
No search, credentials, arbitrary video URLs, or automatic tool installation.
"""
from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from .paths import tools_dir, runtime_dir, _reject_reparse_chain
from .video_links import canonical_video_url

VERSION = 'pw-1.57.0'
PACKAGES = ('playwright==1.57.0', 'pyee==13.0.1', 'greenlet==3.2.4')
# Exact Windows x64 / CPython 3.12 wheel SHA256 from PyPI release metadata.
WHEEL_HASHES = (
    '6caefb08ed2c6f29d33b8088d05d09376946e49a73be19271c8cd5384b82b14c',
    'af2f8fede4171ef667dfded53f96e2ed0d6e6bd7ee3bb46437f77e3b57689228',
    'a7d4e128405eea3814a12cc2605e0e6aedb4035bf32697f72deca74de4105e02',
)
_MAX_HTML = 6_000_000
_SLOT = threading.BoundedSemaphore(1)
_CACHE = {}
_NOISE = re.compile(r'(?i)(?:^|[-_\s])(?:related|recommended|recommendation|read-more|more-stories|also-read|popular-posts|trending|sidebar|newsletter|social-share|author-bio|ad-slot|ad-unit|advertisement|outbrain|taboola|footer|comments|comment|playlist)(?:$|[-_\s])')

class BrowserMediaError(RuntimeError):
    pass

def _norm(s):
    return ' '.join(re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',str(s or '')).casefold()))

def _page_key(url):
    try:
        p=urlsplit(url)
        if p.scheme not in ('https','http') or p.username or p.password or p.port not in (None,80,443): return None
        if not p.hostname: return None
        return (p.hostname.casefold().removeprefix('www.'), p.path.rstrip('/') or '/', p.query)
    except ValueError: return None

def _same_page(a,b):
    x,y=_page_key(a),_page_key(b)
    return bool(x and x==y)

def discover_in_html(html, url, title, *, final_url=None):
    """Discover a candidate using exact headline, URL and one non-noise player.
    FOUND means candidate only, never proof of relevance or upload permission.
    Structured lazy widget URLs/IDs count, ordinary unrelated links do not.
    """
    if not title or not html or len(html)>_MAX_HTML or not _same_page(url,final_url or url):return '', 'IDENTITY_MISMATCH'
    from bs4 import BeautifulSoup
    s=BeautifulSoup(html,'html.parser')
    canonical=s.select_one('link[rel="canonical"]')
    if canonical and canonical.get('href') and not _same_page(url,urljoin(url,canonical['href'])):return '', 'IDENTITY_MISMATCH'
    headings=[h for h in s.find_all('h1') if _norm(h.get_text(' ',strip=True))==_norm(title)]
    if len(headings)!=1:return '', 'HEADLINE_UNVERIFIED'
    h=headings[0];root=h.find_parent('article') or h.find_parent('main')
    if root is None:
        # Some publisher templates render the H1 outside the article body.
        # Require verified canonical + one explicit story body within the same
        # non-global wrapper. Never scan the entire document for a player.
        if not canonical or not canonical.get('href'):return '', 'ARTICLE_SCOPE_MISSING'
        scopes=s.select('article, [itemprop="articleBody"], .article-body, .article-content, .entry-content, .post-content')
        scopes=[x for x in scopes if not any(p.name in {'aside','nav','footer','header'} or _NOISE.search(' '.join([str(p.get('id','')), *map(str,p.get('class',[]))])) for p in [x,*x.parents]) and len(x.get_text(' ',strip=True))>=120 and x.find('p')]
        # Nested wrappers describe one story, not independent candidates.
        scopes=[x for x in scopes if not any(y is not x and y in x.parents for y in scopes)]
        if len(scopes)!=1:return '', 'ARTICLE_SCOPE_MISSING'
        candidate=scopes[0]
        shared=next((p for p in h.parents if p in candidate.parents),None)
        if shared is None or shared.name in {'body','html','[document]'} or len(shared.find_all('h1'))!=1:return '', 'ARTICLE_SCOPE_MISSING'
        root=candidate
    candidates=set()
    for el in root.find_all(True):
        blocked=False
        for parent in [el,*el.parents]:
            if parent is root:break
            if parent.name in {'article','aside','nav','footer','header'} or _NOISE.search(' '.join([str(parent.get('id','')), *map(str,parent.get('class',[])),str(parent.get('aria-label',''))])):
                blocked=True;break
        if blocked:continue
        cls=' '.join([el.name,*map(str,el.get('class',[])),str(el.get('data-provider','')),str(el.get('data-video-provider',''))]).casefold()
        is_widget=any(k in cls for k in ('youtube','vimeo','video','player','embed','oembed')) or any(el.has_attr(k) for k in ('data-youtube-id','data-vimeo-id','data-player-url','data-video-url','data-iframe-src'))
        if el.name in {'iframe','video','embed','object'} or is_widget:
            for attr in ('src','data-src','data-lazy-src','data-embed-url','data-video-url','data-url','data-embed','data','data-player-url','data-oembed-url','data-iframe-src','data-lazyload-src','data-video-src','data-lazyload'):
                v=el.get(attr)
                if isinstance(v,str) and (p:=canonical_video_url(urljoin(url,v))):candidates.add(p)
            for attr in ('videoid','video-id','data-videoid','data-video-id','data-youtube-id','data-vimeo-id','data-id'):
                v=str(el.get(attr) or '')
                if ('youtube' in cls or attr=='data-youtube-id') and re.fullmatch(r'[A-Za-z0-9_-]{11}',v):candidates.add('https://www.youtube.com/watch?v='+v)
                if ('vimeo' in cls or attr=='data-vimeo-id') and re.fullmatch(r'\d{1,20}',v):candidates.add('https://vimeo.com/'+v)
        # Consent placeholders often store an escaped iframe in a data attribute.
        if is_widget:
            for attr in ('data-iframe','data-embed-code','data-html','data-embed'):
                value=el.get(attr,'')
                if not isinstance(value,str) or len(value)>10000 or '<iframe' not in value.casefold():continue
                for iframe in BeautifulSoup(value,'html.parser').find_all('iframe'):
                    for a in ('src','data-src'):
                        if (p:=canonical_video_url(urljoin(url,str(iframe.get(a) or '')))):candidates.add(p)
        if el.name=='blockquote' and 'tiktok-embed' in cls:
            if (p:=canonical_video_url(str(el.get('cite') or ''))):candidates.add(p)
        if len(candidates)>1:return '', 'AMBIGUOUS_PLAYERS'
    return (next(iter(candidates)), 'FOUND') if candidates else ('','NO_SCOPED_PLAYER')

def _root():
    p=tools_dir()/'BrowserEngine';_reject_reparse_chain(p);return p

def _installed():
    p=_root()/VERSION
    try:
        _reject_reparse_chain(p)
        if json.loads((p/'verified.json').read_text('utf-8')) != {'packages':list(PACKAGES),'wheel_sha256':list(WHEEL_HASHES)}:return None
        if not (p/'playwright'/'sync_api'/'__init__.py').is_file():return None
        return p
    except (OSError,ValueError,RuntimeError):return None

def _console():
    p=runtime_dir()/'_runtime_console.exe'
    return p if p.is_file() else Path(sys.executable)

def _launch(playwright, *, executable_path=None):
    opts={'headless':True,'timeout':12000,'args':['--disable-background-networking','--disable-sync','--disable-extensions','--no-first-run','--disable-component-update']}
    if executable_path:opts['executable_path']=str(executable_path)
    elif os.name=='nt':opts['channel']='msedge'
    return playwright.chromium.launch(**opts)

def _context(browser):
    return browser.new_context(accept_downloads=False,service_workers='block',permissions=[],java_script_enabled=True,ignore_https_errors=False)

def render_player(url,title):
    # Executed only in isolated bounded child process, with a fresh context.
    from playwright.sync_api import sync_playwright
    from .network import resolve_public
    if not _page_key(url):return '', 'INVALID_URL'
    allowed={}
    def route_guard(route):
        try:
            p=urlsplit(route.request.url)
            if p.scheme not in ('https','http') or p.username or p.password or not p.hostname or p.port not in (None,80,443):return route.abort()
            host=p.hostname;port=p.port or (443 if p.scheme=='https' else 80)
            key=(host,port)
            if key not in allowed:
                if len(allowed)>=64:return route.abort()
                try: resolve_public(host,port);allowed[key]=True
                except Exception:allowed[key]=False
            if not allowed[key] or route.request.resource_type in {'image','font','media'}:return route.abort()
            # Do not navigate an unrelated top-level document or fetch forms.
            if route.request.method not in ('GET','HEAD'):return route.abort()
            if route.request.is_navigation_request() and route.request.frame==page.main_frame and not _same_page(url,route.request.url):return route.abort()
            return route.continue_()
        except Exception:
            try: route.abort()
            except Exception:pass
    with sync_playwright() as pw:
        with _launch(pw) as browser:
            ctx=_context(browser)
            try:
                ctx.route('**/*',route_guard)
                ctx.route_web_socket('**/*',lambda ws:ws.close())
                page=ctx.new_page();page.set_default_timeout(4000)
                page.goto(url,wait_until='domcontentloaded',timeout=12000)
                # Bounded lazy-load pass without clicks, login or consent bypass.
                observed=set()
                for step in range(3):
                    page.wait_for_timeout(1200)
                    player,reason=discover_in_html(page.content(),url,title,final_url=page.url)
                    if reason in ('AMBIGUOUS_PLAYERS','IDENTITY_MISMATCH'):return '',reason
                    if player:observed.add(player)
                    if len(observed)>1:return '', 'AMBIGUOUS_PLAYERS'
                    if step<2:page.evaluate('(n) => window.scrollTo(0, Math.min(document.body.scrollHeight, n * window.innerHeight))',step+1)
                return (player,reason) if player and observed=={player} else ('',reason if not observed else 'PLAYER_DISAPPEARED')
            finally:ctx.close()

def install():
    if os.name!='nt':raise BrowserMediaError('Windows x64 installer only')
    root=_root();root.mkdir(parents=True,exist_ok=True)
    if _installed():return _installed()
    dest=root/VERSION
    if dest.exists():raise BrowserMediaError('Existing BrowserEngine is invalid; move that directory aside first')
    if shutil.disk_usage(root).free<500_000_000:raise BrowserMediaError('At least 500 MB free required')
    with tempfile.TemporaryDirectory(prefix='install-',dir=root) as tmp:
        stage=Path(tmp)/'packages';stage.mkdir()
        print('Installing pinned Playwright wheels from official PyPI (uses installed Microsoft Edge).',flush=True)
        lock=Path(tmp)/'wheels.txt';lock.write_text('\n'.join(f'{pkg} --hash=sha256:{sha}' for pkg,sha in zip(PACKAGES,WHEEL_HASHES))+'\n',encoding='ascii')
        cmd=[str(_console()),'-m','pip','--isolated','install','--index-url','https://pypi.org/simple','--disable-pip-version-check','--no-cache-dir','--only-binary=:all:','--no-deps','--no-compile','--require-hashes','--target',str(stage),'-r',str(lock)]
        subprocess.run(cmd,check=True,timeout=600,cwd=runtime_dir())
        # Actual native browser startup, JS evaluation, no network needed.
        subprocess.run([str(_console()),'-m','telegram_autopilot.browser_media_249','--smoke',str(stage)],check=True,timeout=40,cwd=runtime_dir())
        (stage/'verified.json').write_text(json.dumps({'packages':list(PACKAGES),'wheel_sha256':list(WHEEL_HASHES)}),'utf-8');stage.rename(dest)
    return dest

def discover(url,title):
    """Bounded subprocess and short negative cache. No blocking install."""
    p=_installed()
    if not p:return '', 'BROWSER_ENGINE_NOT_INSTALLED'
    key=(url,title);now=time.monotonic()
    cached=_CACHE.get(key)
    if cached and now-cached[0]<(1800 if cached[1] else 180):return cached[1],cached[2]
    if not _SLOT.acquire(blocking=False):return '', 'BROWSER_ENGINE_BUSY'
    try:
        from .media_engine_246 import _run,MediaEngineError
        with tempfile.TemporaryDirectory(prefix='probe-',dir=_root()) as tmp:
            f=Path(tmp)/'request.json';f.write_text(json.dumps({'url':url,'title':title}),'utf-8')
            try:
                result=json.loads(_run([_console(),'-m','telegram_autopilot.browser_media_249','--probe',str(p),str(f)],35,capture=True,cwd=runtime_dir()))
                player=canonical_video_url(result.get('player',''));reason=str(result.get('reason','UNKNOWN'))[:80]
                if reason!='FOUND':player=''
            except (MediaEngineError,ValueError,OSError):player,reason='', 'BROWSER_ENGINE_PROCESS_FAILED'
        _CACHE[key]=(time.monotonic(),player,reason)
        if len(_CACHE)>128:_CACHE.pop(next(iter(_CACHE)))
        return player,reason
    finally:_SLOT.release()

if __name__=='__main__':
    # -m sets __name__ to __main__; use canonical module for child invocations.
    if sys.argv[1:]==['--install']:
        try:install();print('BrowserEngine ready.',flush=True)
        except Exception as e:raise SystemExit('BrowserEngine install failed: '+str(e))
    elif len(sys.argv)==3 and sys.argv[1]=='--smoke':
        sys.path.insert(0,sys.argv[2]);from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            with _launch(pw) as browser:
                ctx=_context(browser);page=ctx.new_page();page.set_content('<html><body></body></html>');assert page.evaluate('2+2')==4;ctx.close()
    elif len(sys.argv)==4 and sys.argv[1]=='--probe':
        sys.path.insert(0,sys.argv[2]);req=json.loads(Path(sys.argv[3]).read_text('utf-8'))
        try:player,reason=render_player(req['url'],req['title'])
        except Exception as e:player,reason='', 'BROWSER_'+type(e).__name__.upper()
        print(json.dumps({'player':player,'reason':reason}),flush=True)
    else:raise SystemExit('Use --install')
