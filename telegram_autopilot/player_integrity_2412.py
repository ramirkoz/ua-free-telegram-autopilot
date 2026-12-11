"""2.4.12 conservative independent player metadata gate.

Article-page placement is candidate discovery only. Never fabricate media
metadata from the article. This lexical gate is not a visual classifier.
No search, external AI, credentials or persistent positive decisions.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from collections import OrderedDict
from threading import RLock
from urllib.parse import urlsplit, parse_qs

from .video_links import canonical_video_url

_STOP = frozenset("""about after again also before been being best both could does during each film first from have here into just latest more most news only other over podcast really said show shows some than that their them then there these they this those through today under until video videos watch what when where which while will with world would your official trailer footage episode update exclusive inside takes gone goes new full review""".split())
_META = OrderedDict()
_LOCK = RLock()


def _terms(value):
    return [w for w in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(value or "")).casefold())
            if len(w) >= 3 and w not in _STOP and not w.isdecimal()]


def metadata_verdict(article_title, media_title):
    """Only independent title overlap is a positive signal; vague means UNKNOWN."""
    a, b = _terms(article_title), _terms(media_title)
    if not a or not b:
        return "MEDIA_ENGINE_SEMANTIC_UNKNOWN"
    hits = set(a) & set(b)
    # Repeated words and boilerplate do not increase confidence. Require at
    # least two distinct specific terms and substantial media-title coverage.
    if len(hits) >= 2 and len(hits) / len(set(b)) >= 0.40:
        return "PASS"
    if len(hits)>=3 and len(hits)/len(set(b))>=0.25:return "PASS"
    # Sequel identifiers are specific only as a contiguous entity phrase.
    def sequels(s):return set(re.findall(r"(?i)\b([a-z][a-z0-9]{3,} (?:ii|iii|iv|v|vi|vii|viii|ix|x))\b",str(s or "").casefold()))
    if hits and sequels(article_title)&sequels(media_title):return "PASS"
    return "MEDIA_ENGINE_SEMANTIC_UNVERIFIED"


def _player_id(url):
    parts = urlsplit(url)
    if parts.hostname == "www.youtube.com":
        return parse_qs(parts.query).get("v", [""])[0]
    return parts.path.rstrip("/").rsplit("/", 1)[-1]


def validated_metadata_title(info,player):
    if not isinstance(info,dict) or info.get("_type") not in (None,"video") or canonical_video_url(info.get("webpage_url",""))!=player or str(info.get("id",""))!=_player_id(player):return ""
    title=info.get("title")
    return title if isinstance(title,str) and 0<len(title)<=1000 else ""


def _provider_title(player):
    from . import media_engine_246 as engine
    now = time.monotonic()
    with engine._LOCK:
        cached_bytes=engine._CACHE.get(player);proof=engine._PROOF.get(player)
        if cached_bytes and proof and now-cached_bytes[0]<7200:return proof[1],"PASS"
    with _LOCK:
        cached = _META.get(player)
        if cached and now - cached[0] < (900 if cached[1] else 180):
            return cached[1], cached[2]
    if not engine._DOWNLOAD_SLOT.acquire(blocking=False):
        return "", "MEDIA_ENGINE_BUSY"
    title, reason = "", "MEDIA_ENGINE_SEMANTIC_UNKNOWN"
    try:
        tools = engine._installed()
        if not tools:
            reason = "MEDIA_ENGINE_NOT_INSTALLED"
        else:
            raw = engine._run([tools/"yt-dlp.exe", "--ignore-config", "--no-playlist",
                               "--no-cache-dir", "--skip-download", "--dump-single-json",
                               "--no-warnings", "--socket-timeout", "10", "--retries", "0",
                               "--js-runtimes", "deno:"+str(tools/"deno.exe"), "--", player],
                              30, capture=True, diagnose=True)
            if len(raw) > 4_000_000:
                raise ValueError("metadata too large")
            info = json.loads(raw)
            if (not isinstance(info, dict) or info.get("_type") not in (None, "video")
                    or canonical_video_url(info.get("webpage_url", "")) != player
                    or str(info.get("id", "")) != _player_id(player)):
                reason = "MEDIA_ENGINE_METADATA_IDENTITY_MISMATCH"
            elif isinstance(info.get("title"), str) and 0 < len(info["title"]) <= 1000:
                title, reason = info["title"], "PASS"
    except engine.MediaEngineError as exc:
        code = str(exc).split(":", 1)[0]
        reason = code if re.fullmatch(r"MEDIA_ENGINE_[A-Z0-9_]{1,60}", code) else "MEDIA_ENGINE_SEMANTIC_UNKNOWN"
    except (ValueError, TypeError, OSError, RuntimeError):
        reason = "MEDIA_ENGINE_SEMANTIC_UNKNOWN"
    finally:
        engine._DOWNLOAD_SLOT.release()
    with _LOCK:
        _META[player] = (time.monotonic(), title, reason)
        _META.move_to_end(player)
        while len(_META) > 64:
            _META.popitem(last=False)
    return title, reason


def check_player(player, article_title):
    if not player or canonical_video_url(player) != player:
        return "", "MEDIA_ENGINE_METADATA_IDENTITY_MISMATCH"
    title, reason = _provider_title(player)
    if reason != "PASS":
        return "", reason
    verdict = metadata_verdict(article_title, title)
    return (title, "PASS") if verdict == "PASS" else ("", verdict)


def check_prepared_player(item, article_title):
    """Recheck relevance for this article and bind actual bytes to download URL."""
    from . import media_engine_246 as engine
    player = canonical_video_url(item.source_url)
    if not player:
        return "NOT_EXTERNAL_PLAYER"
    digest=hashlib.sha256(item.data).hexdigest()
    if digest!=item.digest:return "MEDIA_ENGINE_PREPARED_DIGEST_MISMATCH"
    with engine._LOCK:
        receipt=engine._CACHE.get(player);proof=engine._PROOF.get(player)
        if not receipt or not proof or time.monotonic()-receipt[0]>=7200:return "MEDIA_ENGINE_PREPARED_RECEIPT_MISSING"
        if proof[0]!=digest or hashlib.sha256(receipt[1]).hexdigest()!=digest:return "MEDIA_ENGINE_PREPARED_DIGEST_MISMATCH"
        return metadata_verdict(article_title,proof[1])
