"""Bounded public-player download using pinned third-party tools. No cookies or search.
Install explicitly with python -m telegram_autopilot.media_engine_246 --install.
The operator's Tools directory survives Portable upgrades.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections import OrderedDict
from pathlib import Path

from .paths import tools_dir, _reject_reparse_chain
from .video_links import canonical_video_url

# GitHub Releases API verified 2026-12-10. Immutable dated assets, not latest URLs.
ASSETS = (
    ("yt-dlp", "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.06/yt-dlp.exe", 23634477, "ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5", ("yt-dlp.exe",)),
    ("ffmpeg", "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/autobuild-2026-12-10-05-04/ffmpeg-N-129784-gdbae3e20a8-win64-gpl.zip", 206131392, "e5333b1cd7f8c679b68c6e4ffd1302df247130d9fffc04b511bde19403ae929f", ("ffmpeg.exe", "ffprobe.exe")),
    ("deno", "https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip", 44360302, "efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade", ("deno.exe",)),
)
RELEASE = "2026-12-10-r1"
LIMIT = 45_000_000
_LOCK = threading.RLock()
_DOWNLOAD_SLOT = threading.BoundedSemaphore(1)
_CACHE: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_PROOF: dict[str, tuple[str,str]] = {}
_FAILED: OrderedDict[str, float] = OrderedDict()

class MediaEngineError(RuntimeError):
    pass

def _sha(p: Path) -> str:
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def _root() -> Path:
    p=tools_dir()/"MediaEngine"
    _reject_reparse_chain(p)
    p.mkdir(parents=True,exist_ok=True)
    return p

def _install_dir() -> Path:
    return _root()/RELEASE

def _installed() -> Path | None:
    p=_install_dir()
    try:
        _reject_reparse_chain(p)
        manifest=json.loads((p/'verified.json').read_text(encoding='utf-8'))
        if manifest.get('release')!=RELEASE: return None
        for _,_,_,_,names in ASSETS:
            for n in names:
                f=p/n; _reject_reparse_chain(f)
                if not f.is_file() or _sha(f)!=manifest['files'].get(n): return None
        return p
    except (OSError,ValueError,KeyError,RuntimeError): return None

def install() -> Path:
    if os.name!='nt': raise MediaEngineError('Windows x64 tools installer only')
    with _LOCK:
        current=_installed()
        if current: return current
        root=_root(); dest=_install_dir()
        if dest.exists(): raise MediaEngineError('Existing tool version is invalid; move it aside before reinstalling')
        if shutil.disk_usage(root).free < 1_000_000_000: raise MediaEngineError('At least 1 GB free required for tool installation')
        # The CLI is intentionally explicit; do not block a running worker for a 274 MB install.
        with tempfile.TemporaryDirectory(prefix='install-',dir=root) as scratch:
            tmp=Path(scratch); staged=tmp/'verified'; staged.mkdir(); hashes={}
            for name,url,size,expected,names in ASSETS:
                print(f'{name}: {size:,} bytes; downloading verified release',flush=True)
                archive=tmp/(name+'.bin'); digest=hashlib.sha256(); total=0; deadline=time.monotonic()+600
                req=urllib.request.Request(url,headers={'User-Agent':'UA-FREE-Autopilot-MediaEngine/2.4.6'})
                with urllib.request.urlopen(req,timeout=30) as response, archive.open('wb') as f:
                    while chunk:=response.read(1024*1024):
                        total+=len(chunk)
                        if total>size or time.monotonic()>deadline: raise MediaEngineError('Asset size/time limit exceeded')
                        digest.update(chunk);f.write(chunk)
                if total!=size or digest.hexdigest()!=expected: raise MediaEngineError(f'{name}: release checksum mismatch')
                if len(names)==1 and name=='yt-dlp': shutil.move(str(archive),staged/names[0])
                else:
                    with zipfile.ZipFile(archive) as z:
                        for n in names:
                            matches=[x for x in z.infolist() if Path(x.filename).name==n and not x.is_dir()]
                            if len(matches)!=1 or not 0<matches[0].file_size<=300_000_000: raise MediaEngineError(f'{name}: invalid executable archive')
                            with z.open(matches[0]) as src,(staged/n).open('wb') as dst: shutil.copyfileobj(src,dst)
                    archive.unlink()
                for n in names: hashes[n]=_sha(staged/n)
            (staged/'verified.json').write_text(json.dumps({'release':RELEASE,'files':hashes},indent=2),encoding='utf-8')
            staged.rename(dest)
        print('MediaEngine installed and SHA256 verified.',flush=True)
        return dest

def classify_player_error(stderr):
    """Classify bounded stderr without recording raw URLs, tokens or provider output."""
    value=str(stderr or '').casefold()
    if any(x in value for x in ('file is larger than max-filesize','max-filesize','larger than max filesize')):return 'MEDIA_ENGINE_FILE_SIZE'
    if any(x in value for x in ('sign in','login required','private video','members-only','not available in your country','age-restricted','confirm you’re not a bot',"confirm you're not a bot")):return 'MEDIA_ENGINE_ACCESS_RESTRICTED'
    if any(x in value for x in ('requested format is not available','no video formats found','no suitable formats')):return 'MEDIA_ENGINE_FORMAT_UNAVAILABLE'
    if any(x in value for x in ('javascript runtime','challenge solving','signature extraction failed')):return 'MEDIA_ENGINE_JS_CHALLENGE'
    if 'http error 429' in value:return 'MEDIA_ENGINE_RATE_LIMIT'
    if 'http error 403' in value:return 'MEDIA_ENGINE_HTTP_403'
    if 'http error 404' in value or 'video unavailable' in value:return 'MEDIA_ENGINE_VIDEO_UNAVAILABLE'
    if any(x in value for x in ('timed out','connection reset','unable to download webpage','temporary failure in name resolution')):return 'MEDIA_ENGINE_NETWORK'
    return 'MEDIA_ENGINE_PROCESS_FAILED'

def _run(args, timeout: int, *, capture=False, cwd=None, diagnose=False):
    # Never use shell=True, operator cookies, arbitrary configuration or child stdin.
    env={k:v for k,v in os.environ.items() if k.casefold() not in {'http_proxy','https_proxy','all_proxy','no_proxy','pythonpath','pythonhome','yt_dlp_config','deno_dir'}}
    kw={'stdin':subprocess.DEVNULL,'stdout':subprocess.PIPE if capture else subprocess.DEVNULL,'stderr':subprocess.DEVNULL,'cwd':cwd,'env':env,'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)}
    diagnostic = tempfile.TemporaryFile() if diagnose else None
    if diagnostic is not None: kw['stderr']=diagnostic
    try:
        with subprocess.Popen([str(x) for x in args], **kw) as p:
            try: out,_=p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                if os.name=='nt':
                    # Kill only the child tree of this invocation.
                    system=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'taskkill.exe'
                    try: subprocess.run([str(system),'/PID',str(p.pid),'/T','/F'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    except (OSError,subprocess.TimeoutExpired): pass
                p.kill(); p.communicate(); raise MediaEngineError('MEDIA_ENGINE_TIMEOUT')
            if p.returncode!=0:
                reason='MEDIA_ENGINE_PROCESS_FAILED'
                if diagnostic is not None:
                    diagnostic.seek(max(0,diagnostic.seek(0,2)-8192));reason=classify_player_error(diagnostic.read(8192).decode('utf-8','replace'))
                raise MediaEngineError(reason)
            return out or b''
    except OSError as e: raise MediaEngineError('MEDIA_ENGINE_EXECUTABLE_FAILED') from e
    finally:
        if diagnostic is not None:diagnostic.close()

def validate_file(path: Path, ffprobe: Path) -> None:
    if not path.is_file() or not 12<=path.stat().st_size<=LIMIT: raise MediaEngineError('MEDIA_ENGINE_FILE_SIZE')
    raw=_run([ffprobe,'-v','error','-protocol_whitelist','file','-show_entries','format=format_name,duration:stream=codec_type,codec_name,width,height','-of','json',path],20,capture=True)
    try:
        info=json.loads(raw); fmt=info['format']; streams=info['streams']; duration=float(fmt['duration'])
        if not (0<duration<=1800) or 'mp4' not in fmt['format_name'].split(','): raise ValueError()
        if not any(s.get('codec_type')=='video' and s.get('codec_name')=='h264' and int(s.get('width',0))>0 and int(s.get('height',0))>0 for s in streams): raise ValueError()
        if any(s.get('codec_type')=='audio' and s.get('codec_name')!='aac' for s in streams): raise ValueError()
    except (TypeError,ValueError,KeyError) as e: raise MediaEngineError('MEDIA_ENGINE_FFPROBE_REJECTED') from e

def download_player(url: str) -> bytes:
    canonical=canonical_video_url(url)
    if not canonical or canonical!=url: raise MediaEngineError('MEDIA_ENGINE_UNVERIFIED_PLAYER')
    now=time.monotonic()
    with _LOCK:
        hit=_CACHE.get(url)
        if hit and now-hit[0]<7200 and url in _PROOF:
            _CACHE.move_to_end(url);return hit[1]
        if now-_FAILED.get(url,-1e9)<300: raise MediaEngineError('MEDIA_ENGINE_RETRY_COOLDOWN')
    if not _DOWNLOAD_SLOT.acquire(blocking=False): raise MediaEngineError('MEDIA_ENGINE_BUSY')
    try:
        # Only these pinned assets are executed; no PATH fallback.
        tools=_installed()
        if not tools: raise MediaEngineError('MEDIA_ENGINE_NOT_INSTALLED: Tools/MediaEngine/Install.cmd')
        with tempfile.TemporaryDirectory(prefix='video-',dir=_root()) as scratch:
            tmp=Path(scratch); dest=tmp/'clip.mp4'
            base=[tools/'yt-dlp.exe','--ignore-config','--no-playlist','--no-cache-dir','--no-progress','--no-warnings','--no-mtime','--write-info-json','--no-write-playlist-metafiles','--socket-timeout','15','--retries','1','--fragment-retries','1','--concurrent-fragments','1','--max-filesize','44M','--match-filter','duration <= 1800 & !is_live','--ffmpeg-location',tools,'--js-runtimes','deno:'+str(tools/'deno.exe')]
            formats=(
                'b[height<=720][ext=mp4][vcodec^=avc1][filesize<=44M]/bv*[height<=720][ext=mp4][vcodec^=avc1]+ba[ext=m4a]/b[height<=720][ext=mp4][vcodec^=avc1]',
                'b[height<=360][ext=mp4][vcodec^=avc1]/bv*[height<=360][ext=mp4][vcodec^=avc1]+ba[ext=m4a]',
            )
            deadline=time.monotonic()+180
            for index,fmt in enumerate(formats):
                remaining=int(deadline-time.monotonic())
                if index:
                    # Retry only a genuine size/format failure, not access denial,
                    # a network failure or an unsupported private/live player.
                    fallback=tmp/'lower-resolution';fallback.mkdir();dest=fallback/'clip.mp4'
                try:
                    _run(base+['--format',fmt,'--merge-output-format','mp4','--output',str(dest),'--',canonical],max(1,remaining),cwd=dest.parent,diagnose=True)
                    validate_file(dest,tools/'ffprobe.exe')
                    sidecar=dest.with_suffix('.info.json')
                    if not sidecar.is_file() or not 0<sidecar.stat().st_size<=4_000_000:
                        raise MediaEngineError('MEDIA_ENGINE_METADATA_RECEIPT_MISSING')
                    from .player_integrity_2412 import validated_metadata_title
                    title=validated_metadata_title(json.loads(sidecar.read_text('utf-8')),canonical)
                    if not title:raise MediaEngineError('MEDIA_ENGINE_METADATA_IDENTITY_MISMATCH')
                    data=dest.read_bytes();break
                except MediaEngineError as exc:
                    if index or str(exc) not in {'MEDIA_ENGINE_FILE_SIZE','MEDIA_ENGINE_FORMAT_UNAVAILABLE'} or deadline-time.monotonic()<30:
                        raise
        with _LOCK:
            _CACHE[url]=(time.monotonic(),data);_CACHE.move_to_end(url)
            _PROOF[url]=(hashlib.sha256(data).hexdigest(),title)
            while len(_CACHE)>2:
                evicted,_=_CACHE.popitem(last=False);_PROOF.pop(evicted,None)
            _FAILED.pop(url,None)
        return data
    except (MediaEngineError, OSError, ValueError) as exc:
        with _LOCK:
            _FAILED[url]=time.monotonic();_FAILED.move_to_end(url)
            while len(_FAILED)>256: _FAILED.popitem(last=False)
        if isinstance(exc, MediaEngineError): raise
        raise MediaEngineError("MEDIA_ENGINE_LOCAL_IO_FAILED") from exc
    finally: _DOWNLOAD_SLOT.release()

if __name__=='__main__':
    import sys
    if sys.argv[1:]!=['--install']: raise SystemExit('Use --install')
    try: install()
    except Exception as e: raise SystemExit(f'Installation failed: {e}')
