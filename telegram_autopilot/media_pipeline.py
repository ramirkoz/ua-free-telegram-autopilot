from __future__ import annotations

import hashlib
import json
import re
import struct
import threading
from io import BytesIO
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

from .media import canonical_asset_key, valid_public_media
from .network import NetworkError, fetch_url

_MEDIA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36",
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
_HARD_REJECT = (
    "advertisement", "advertising", "advertorial", "sponsored", "sponsor", "affiliate", "promo", "promotion", "commercial",
    "cocoon ai", "ai summary", "ai-summary", "newsletter", "subscribe", "outbrain", "taboola",
    "doubleclick", "googlesyndication", "googleadservices", "amazon-adsystem", "adserver", "ad-unit",
    "ad_slot", "ad-slot", "banner", "tracking", "pixel.gif", "1x1.gif", "favicon", "sprite",
    "avatar", "headshot", "profile-photo", "social-share", "share-icon", "analytics",
    "click to follow", "follow us", "follow on google", "google news", "follow tom's hardware",
    # Commerce rails and site-wide product widgets are never source art.
    "gear-up", "gear up", "best-deals", "best deals", "deal-widget", "deal-card",
    "shopping-widget", "product-widget", "price-comparison", "hawk-widget",
    "buy now", "shop now",
)
_MARKETING_CONTEXT_RELAX = {"advertisement", "advertising", "promo", "promotion", "commercial"}
_LEAD_POSITION = 0.35
_LOGO_WORDS = ("logo", "wordmark", "brandmark", "app-icon", "site-icon", "badge")
_STOP = {
    "this", "that", "with", "from", "have", "will", "into", "about", "after", "before", "their", "there",
    "what", "when", "where", "which", "your", "than", "over", "under", "more", "most", "news", "image",
    "photo", "Фото", "зображення", "для", "про", "який", "яка", "яке", "вони", "було", "після", "через",
}


@dataclass(slots=True)
class PreparedMedia:
    index: int
    kind: str
    url: str
    caption: str = ""
    alt: str = ""
    position: float = 0.0
    featured: bool = False
    mime_type: str = ""
    width: int = 0
    height: int = 0
    digest: str = ""
    data: bytes = b""
    context: str = ""
    classification: str = "unknown"
    relevance_score: float = 0.0
    gallery: bool = False
    perceptual_hash: str = ""
    schema_verified: bool = False
    # 2.2.3: lead body image whose asset the page declares as the article image
    # (og:image / twitter:image / schema.org Article.image).
    page_declared: bool = False
    # A thumbnail can live in the article DOM but link to a different story.
    linked_page_url: str = ""
    video_provenance: str = ""

    @property
    def filename(self) -> str:
        path = urlsplit(self.url).path.rsplit("/", 1)[-1] or "image"
        if "." not in path:
            ext = ".jpg" if self.mime_type == "image/jpeg" else ".png" if self.mime_type == "image/png" else ".webp"
            path += ext
        return path[:120]


@dataclass(slots=True)
class PreparedArticleMedia:
    featured: PreparedMedia | None
    body: list[PreparedMedia]
    video_preview: PreparedMedia | None = None
    # 2.2.3: why each source candidate was not used, e.g. {"http_403": 11}.
    drop_reasons: dict[str, int] = field(default_factory=dict)

    @property
    def primary_video(self) -> PreparedMedia | None:
        candidates = [
            item for item in self.body
            if item.kind in {"video", "iframe"} and item.relevance_score >= 45
        ]
        return min(candidates, key=lambda item: (item.position, -item.relevance_score), default=None)

    @property
    def video_link(self) -> str:
        item = self.primary_video
        return _canonical_video_link(item.url) if item is not None and item.kind == "iframe" else ""

    @property
    def telegram_direct_video(self) -> PreparedMedia | None:
        item = self.primary_video
        if item is None or item.kind != "video":
            return None
        path = urlsplit(item.url).path.casefold()
        if path.endswith((".mp4", ".m4v", ".mov", ".webm")):
            return item
        return None

    @property
    def telegram_hero(self) -> PreparedMedia | None:
        # When the article itself is about a trailer/video and we have a safe
        # preview, that preview outranks a generic hero/OG image.
        if self.primary_video is not None and self.video_preview is not None and self.video_preview.data:
            return self.video_preview
        # Prefer an early, strongly relevant image from the real article body.
        # A later recommendation-card image must never win merely because it is larger.
        early = [
            item for item in self.body
            if item.kind == "image" and item.data and item.relevance_score >= 38 and item.position <= 0.45
        ]
        if early:
            return min(early, key=lambda item: (item.position, -item.relevance_score, -(item.width * item.height)))
        if self.featured and self.featured.kind == "image" and self.featured.data and self.featured.relevance_score >= 38:
            return self.featured
        candidates = [
            item for item in self.body
            if item.kind == "image" and item.data and item.relevance_score >= 45
        ]
        return max(candidates, key=lambda item: (item.relevance_score, -item.position), default=None)


_VIDEO_TITLE_WORDS = (
    "trailer", "teaser", "video", "watch", "featurette", "clip", "footage",
    "spot", "commercial", "campaign film", "brand film", "ad film",
    "трейлер", "тизер", "відео", "відеоролик", "ролик", "рекламний ролик", "реклама",
)


def _video_story_signal(title: str, article_text: str = "") -> bool:
    haystack = ((title or "") + "\n" + (article_text or "")[:3500]).casefold()
    return any(word in haystack for word in _VIDEO_TITLE_WORDS)


def _youtube_id(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    host = (parts.hostname or "").casefold()
    path = parts.path.strip("/")
    candidate = ""
    if host in {"youtu.be", "www.youtu.be"}:
        candidate = path.split("/", 1)[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"}:
        if path.startswith("embed/") or path.startswith("shorts/") or path.startswith("live/"):
            candidate = path.split("/", 1)[1].split("/", 1)[0]
        elif path == "watch":
            candidate = (parse_qs(parts.query).get("v") or [""])[0]
    return candidate if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", candidate or "") else ""


def _canonical_video_link(url: str) -> str:
    from .video_links import canonical_video_url
    canonical = canonical_video_url(url)
    if canonical:
        return canonical
    video_id = _youtube_id(url)
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").casefold()
    if host in {"player.vimeo.com", "www.player.vimeo.com"}:
        match = re.search(r"/video/(\d+)", parts.path)
        if match:
            return f"https://vimeo.com/{match.group(1)}"
    return url


def _youtube_preview(item: PreparedMedia) -> PreparedMedia | None:
    video_id = _youtube_id(item.url)
    if not video_id:
        return None
    for idx, url in enumerate((
        f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg",
        f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
    )):
        preview = PreparedMedia(
            index=-100 - idx, kind="image", url=url, caption=item.caption,
            alt=(item.alt or "Video preview")[:500], position=item.position,
            featured=True, context="youtube video preview", classification="photo",
            relevance_score=max(80.0, item.relevance_score),
        )
        resolved = _probe_image(preview)
        if resolved:
            resolved.relevance_score = max(80.0, item.relevance_score)
            return resolved
    return None


def _image_dimensions(data: bytes, mime: str) -> tuple[int, int]:
    try:
        if mime == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
            return struct.unpack(">II", data[16:24])
        if mime == "image/gif" and data[:6] in {b"GIF87a", b"GIF89a"} and len(data) >= 10:
            return struct.unpack("<HH", data[6:10])
        if mime == "image/webp" and data[:4] == b"RIFF" and data[8:12] == b"WEBP" and data[12:16] == b"VP8X" and len(data) >= 30:
            return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
        if mime == "image/jpeg" and data[:2] == b"\xff\xd8":
            pos = 2
            while pos + 9 < len(data):
                if data[pos] != 0xFF:
                    pos += 1
                    continue
                marker = data[pos + 1]
                pos += 2
                if marker in {0xD8, 0xD9}:
                    continue
                if pos + 2 > len(data):
                    break
                length = int.from_bytes(data[pos:pos + 2], "big")
                if length < 2 or pos + length > len(data):
                    break
                if marker in {0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF} and length >= 7:
                    return int.from_bytes(data[pos + 5:pos + 7], "big"), int.from_bytes(data[pos + 3:pos + 5], "big")
                pos += length
    except Exception:
        return 0, 0
    return 0, 0


def _perceptual_hash(data: bytes) -> str:
    """Conservative 64-bit dHash. Used only to suppress near-identical source images."""
    try:
        from PIL import Image, ImageOps
        with Image.open(BytesIO(data)) as raw:
            frame = ImageOps.exif_transpose(raw).convert("L")
            # Flat backgrounds have uninformative hashes and must not collapse
            # two different photographs with similar color.
            lo, hi = frame.getextrema()
            if hi - lo < 24:
                return ""
            frame = frame.resize((9, 8))
            pixels = list(frame.getdata())
            bits = 0
            for row in range(8):
                for col in range(8):
                    bits = (bits << 1) | int(pixels[row * 9 + col] > pixels[row * 9 + col + 1])
            return f"{bits:016x}"
    except Exception:
        return ""


def _media_identity(url: str) -> str:
    # 2.2.3: one key for all renditions of an uploaded asset (CDN transform
    # segments, width/quality suffixes, opaque upload IDs). See media.canonical_asset_key.
    return canonical_asset_key(url)


def _text_tokens(value: str) -> set[str]:
    words = re.findall(r"[A-Za-zА-Яа-яІіЇїЄєҐґ0-9]{3,}", unquote(str(value or "")).casefold())
    return {word for word in words if word not in {x.casefold() for x in _STOP}}


def _candidate_text(item: PreparedMedia) -> str:
    path = unquote(urlsplit(item.url).path.rsplit("/", 1)[-1])
    return " ".join((item.caption, item.alt, item.context, path))


def _evidence_text(item: PreparedMedia) -> str:
    """Text that actually describes the image: caption, alt and file name.

    2.2.3: ``context`` is mostly the surrounding element's CSS classes/ids
    (``widget membership slider news-page``). It is still used for noise
    detection, but it is not evidence that an image belongs to the story; a
    site-wide promo carousel otherwise "matched" articles via class names.
    """
    path = unquote(urlsplit(item.url).path.rsplit("/", 1)[-1])
    return " ".join((item.caption, item.alt, path))


def _semantic_media_evidence(item: PreparedMedia, *, title: str, article_text: str) -> tuple[int, int, int]:
    """Return (title_overlap, article_overlap, candidate_token_count).

    Media must describe the same story, not merely occur near it on the source page.
    Position/size are ranking signals only; they are never semantic evidence.
    """
    candidate = _text_tokens(_evidence_text(item))
    title_tokens = _text_tokens(title)
    # The opening part of an article carries the event anchors and avoids giving
    # recommendation/footer vocabulary undue influence.
    article_tokens = _text_tokens((title or "") + " " + (article_text or "")[:4500])
    return len(candidate & title_tokens), len(candidate & article_tokens), len(candidate)


def _semantic_media_match(item: PreparedMedia, *, title: str, article_text: str) -> bool:
    """Conservative publication gate for editorial media.

    For body media require actual lexical evidence that the caption/alt/context/file
    belongs to this story.  A genuinely relevant image with weak metadata may be
    omitted; that is preferable to publishing a confident but unrelated visual.
    Featured/OG media with no usable metadata is kept as a last-resort source hint,
    but a featured image whose metadata explicitly points elsewhere is rejected.
    """
    title_overlap, article_overlap, token_count = _semantic_media_evidence(
        item, title=title, article_text=article_text
    )
    if item.featured:
        # OG metadata is only a hint, not authoritative story media. A site-wide
        # promotional JPG can be present on many unrelated articles.
        if item.context == "open_graph_hint":
            return title_overlap >= 1 or article_overlap >= 3
        if item.context == "verified_article_hero":
            return True
        if token_count == 0:
            return True
        return title_overlap >= 1 or article_overlap >= 2
    if item.schema_verified:
        return True
    if item.page_declared:
        # The actual lead asset declared for this article has been verified
        # against page metadata and hard noise / cross-story gates upstream.
        return True
    if item.classification in {"infographic", "screenshot", "map"}:
        return title_overlap >= 1 or article_overlap >= 1
    return title_overlap >= 1 or article_overlap >= 2


def _foreign_story_image_reason(item: PreparedMedia, *, source_url: str) -> str:
    """Block web image cards bound to another article, before the binary fetch.

    Same CDN/host and schema/lead position do not prove article ownership.
    An image linking to an image asset is a gallery/zoom link, not another story.
    Only image candidates are checked here; editorial video links have their own
    source-video binding, and Telegram original media use a separate pipeline.
    """
    if item.kind != "image" or not source_url:
        return ""
    try:
        source = urlsplit(source_url)
        link = urlsplit(item.linked_page_url)
        asset = urlsplit(item.url)
    except ValueError:
        return ""
    source_host = (source.hostname or "").casefold()
    if not source_host:
        return ""
    link_host = (link.hostname or "").casefold()
    if link.scheme in {"http", "https"} and link_host:
        link_path = re.sub(r"/+", "/", link.path or "/").rstrip("/") or "/"
        source_path = re.sub(r"/+", "/", source.path or "/").rstrip("/") or "/"
        # Gallery zoom, direct downloads and same-article anchors are valid.
        asset_link = bool(re.search(r"\.(?:png|jpe?g|gif|webp|avif|svg|mp4|webm)$", link_path, re.I))
        if not asset_link and link_path != source_path:
            # A same-publisher different page is unambiguously another story
            # card. Cross-site article-like links are also not article art.
            if link_host == source_host or re.search(r"/20\d{2}/\d{1,2}/", link_path):
                return "linked_other_article"
    # The Register uses numeric story IDs in both article URLs and CDN
    # thumbnails. Incident 67109: source /5303961, unrelated /5303967.webp.
    if source_host in {"theregister.com", "www.theregister.com"} and (asset.hostname or "").casefold() == "image.theregister.com":
        source_id = re.search(r"/(\d{7,9})(?:/|$)", source.path)
        image_id = re.fullmatch(r"/(\d{7,9})\.(?:png|jpe?g|webp|avif)", asset.path, re.I)
        if source_id and image_id and source_id.group(1) != image_id.group(1):
            return "cross_article_image_id"
    return ""


def _article_logo_asset(item: PreparedMedia, *, story_title: str, story_text: str) -> bool:
    """Allow a *story-owned* logo when the story itself discusses that logo.

    The previous site-logo URL filter also discarded the real Apple/Ed's Electric
    subject artwork. A generic site masthead cannot claim article identity merely
    because its URL contains ``logo``; brand-specific alt/caption/file evidence
    must overlap with the actual headline or SOURCE text.
    """
    if not re.search(r"\b(?:logo|logotype|wordmark|brandmark|rebrand(?:ing)?)\b|логотип", story_title, re.IGNORECASE):
        return False
    filename = urlsplit(item.url).path.rsplit("/", 1)[-1]
    asset_terms = _text_tokens(" ".join((item.alt, item.caption, filename)))
    news_terms = _text_tokens(story_title + " " + story_text[:2500])
    generic = {"logo", "logotype", "wordmark", "brandmark", "design", "graphic", "branding", "news", "image", "creative", "site", "header", "footer", "icon", "social", "asset", "main"}
    distinctive = (asset_terms & news_terms) - generic
    return bool(distinctive)


def _hard_reject(
    item: PreparedMedia, *, marketing_context: bool = False,
    story_title: str = "", story_text: str = "",
) -> bool:
    low = (item.url + " " + _candidate_text(item)).casefold().replace("_", "-")
    blocked = _HARD_REJECT
    if marketing_context:
        blocked = tuple(term for term in _HARD_REJECT if term not in _MARKETING_CONTEXT_RELAX)
    if any(term in low for term in blocked):
        return True
    if any(term in low for term in _LOGO_WORDS):
        # Preserve the authentic subject of a logo-design news item; reject site
        # header/nav icons, and any unbound generic logo even in a logo story.
        if any(mark in low for mark in ("favicon", "site-logo", "site-icon", "header-logo", "footer-logo", "nav-logo", "app-icon", "sprite")):
            return True
        return not _article_logo_asset(item, story_title=story_title, story_text=story_text)
    return False


def _classify(item: PreparedMedia) -> str:
    low = _candidate_text(item).casefold()
    if item.kind in {"video", "iframe"}:
        return "video"
    if any(x in low for x in ("screenshot", "screen shot", "скриншот")):
        return "screenshot"
    if any(x in low for x in ("chart", "graph", "infographic", "diagram", "графік", "діаграм")):
        return "infographic"
    if any(x in low for x in ("map", "карта", "мапа")):
        return "map"
    return "photo" if item.kind == "image" else item.kind


def _score(item: PreparedMedia, *, title: str, article_text: str, marketing_context: bool = False) -> float:
    if _hard_reject(item, marketing_context=marketing_context,
                    story_title=title, story_text=article_text):
        return -100.0
    # A large image is not automatically relevant. The old score started every
    # body image at the acceptance threshold, so unrelated recommendation cards
    # passed on size alone. Start lower and require article-position or semantic evidence.
    if item.kind in {"video", "iframe"}:
        score = 42.0 if item.featured else 38.0
        if item.position <= 0.20:
            score += 10.0
        if _video_story_signal(title, article_text):
            score += 30.0
    else:
        score = 10.0 if item.featured else 16.0
    if item.context == "verified_article_hero" and item.featured:
        score += 30.0
    if item.schema_verified or item.page_declared:
        score += 20.0
    if item.caption:
        score += 10.0
    if item.alt:
        score += 5.0
    if item.context and not item.featured:
        score += 2.0
    if not item.featured:
        if item.position <= 0.15:
            score += 12.0
        elif item.position <= 0.35:
            score += 7.0
        elif item.position >= 0.70:
            score -= 5.0
    reference = _text_tokens((title or "") + " " + (article_text or "")[:5000])
    title_tokens = _text_tokens(title)
    candidate = _text_tokens(_evidence_text(item))
    title_overlap = len(candidate & title_tokens)
    body_overlap = len(candidate & reference)
    score += min(28.0, title_overlap * 8.0)
    score += min(14.0, max(0, body_overlap - title_overlap) * 2.0)
    if item.width and item.height:
        area = item.width * item.height
        if item.width >= 800 and item.height >= 400:
            score += 5.0
        if area >= 1_000_000:
            score += 2.0
        ratio = item.width / max(1, item.height)
        if ratio > 3.2 or ratio < 0.35:
            score -= 12.0
    if item.classification in {"infographic", "screenshot", "map"} and candidate & reference:
        score += 5.0
    return score


_probe_state = threading.local()


def _probe_reject(reason: str) -> None:
    _probe_state.reason = reason
    return None


def _take_probe_reason() -> str:
    reason = str(getattr(_probe_state, "reason", "") or "probe_rejected")
    _probe_state.reason = ""
    return reason


def _probe_image(item: PreparedMedia, *, marketing_context: bool = False) -> PreparedMedia | None:
    _probe_state.reason = ""
    if _hard_reject(item, marketing_context=marketing_context,
                    story_title=str(getattr(_probe_state, "story_title", "")),
                    story_text=str(getattr(_probe_state, "story_text", ""))):
        return _probe_reject("hard_reject")
    try:
        response = fetch_url(item.url, headers=_MEDIA_HEADERS, max_bytes=12 * 1024 * 1024, timeout=20, max_redirects=5, allow_http_errors=True)
    except NetworkError:
        return _probe_reject("network_error")
    mime = response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
    if response.status >= 400:
        # 401/403/429 from image CDNs are access/bot-protection decisions, not bad media.
        return _probe_reject(f"http_{int(response.status)}")
    if not mime.startswith("image/") or not response.body:
        return _probe_reject("not_image")
    width, height = _image_dimensions(response.body, mime)
    if width and height:
        if width < 300 or height < 180:
            return _probe_reject("too_small")
        if width / max(height, 1) >= 4.0:
            return _probe_reject("banner_ratio")
    elif len(response.body) < 12_000:
        return _probe_reject("too_small")
    item.mime_type = mime
    item.width, item.height = width, height
    item.digest = hashlib.sha256(response.body).hexdigest()
    item.perceptual_hash = _perceptual_hash(response.body)
    item.data = response.body
    return item


def _probe_article_image(
    item: PreparedMedia, *, marketing_context: bool, title: str, article_text: str,
) -> PreparedMedia | None:
    """Bind the current source story to the binary probe, including adapters.

    Keep the stable `_probe_image` call signature used by existing production
    hooks and regression stubs. Thread-local scope prevents one article's logo
    evidence leaking into the next article's images.
    """
    previous_title = str(getattr(_probe_state, "story_title", ""))
    previous_text = str(getattr(_probe_state, "story_text", ""))
    _probe_state.story_title = title
    _probe_state.story_text = article_text
    try:
        return _probe_image(item, marketing_context=marketing_context)
    finally:
        _probe_state.story_title = previous_title
        _probe_state.story_text = previous_text


def _layout_items(layout_json: str, fallback_urls: list[str]) -> tuple[PreparedMedia | None, list[PreparedMedia]]:
    featured: PreparedMedia | None = None
    body: list[PreparedMedia] = []
    try:
        layout = json.loads(layout_json or "{}")
    except Exception:
        layout = {}
    if isinstance(layout, dict):
        featured_raw = str(layout.get("featured") or "").strip()
        featured_video_raw = str(layout.get("featured_video") or "").strip()
        featured_meta = layout.get("featured_meta") if isinstance(layout.get("featured_meta"), dict) else {}
        if featured_raw:
            parsed = valid_public_media(featured_raw)
            if parsed:
                kind, url = parsed
                featured = PreparedMedia(
                    0, kind, url, alt=str(featured_meta.get("alt") or "")[:500], featured=True,
                    context=("open_graph_hint" if str(featured_meta.get("provenance") or "") == "verified_og"
                        else "verified_article_hero" if str(featured_meta.get("provenance") or "") in {
                            "jsonld_article_image", "page_hero", "verified_video_poster", "exact_item_image_2419"
                        } else ""),
                )
        if featured_video_raw:
            parsed_video = valid_public_media(featured_video_raw)
            if parsed_video:
                video_kind, video_url = parsed_video
                diagnostics = layout.get("media_diagnostics") or {}
                provenance = str(diagnostics.get("video_provenance") or "") if isinstance(diagnostics, dict) else ""
                body.append(PreparedMedia(0, video_kind, video_url, position=0.0, featured=True, context="featured video", video_provenance=provenance))
        declared_assets = {str(x) for x in (layout.get("page_image_assets") or []) if str(x)}
        blocks = layout.get("blocks")
        if isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict) or block.get("type") != "media":
                    continue
                try:
                    index = int(block.get("index") or len(body) + 1)
                    position = float(block.get("position") or 0.0)
                    width = int(block.get("width") or 0)
                    height = int(block.get("height") or 0)
                except (TypeError, ValueError):
                    index, position, width, height = len(body) + 1, 0.0, 0, 0
                kind = str(block.get("kind") or "image")
                raw_url = str(block.get("url") or "").strip()
                parsed = valid_public_media(raw_url if kind == "image" else f"{kind}|{raw_url}")
                if not parsed:
                    continue
                kind, url = parsed
                body.append(PreparedMedia(
                    index=index, kind=kind, url=url, caption=str(block.get("caption") or "")[:1000],
                    alt=str(block.get("alt") or "")[:500], context=str(block.get("context") or "")[:800],
                    position=max(0.0, min(1.0, position)), width=width, height=height,
                    gallery=bool(block.get("gallery")),
                    schema_verified=bool(block.get("schema_verified")),
                    video_provenance=str(block.get("video_provenance") or ""),
                    linked_page_url=str(block.get("linked_page_url") or "")[:3000],
                    page_declared=bool(
                        kind == "image" and max(0.0, min(1.0, position)) <= _LEAD_POSITION
                        and canonical_asset_key(url) in declared_assets
                    ),
                ))
    # Keep source-owned fallback images even when HTML already exposed a media
    # block (including an iframe or unrelated thumbnail). Fallback candidates
    # are late-ranked and still pass semantic, hard-noise and binary validation.
    existing = {(item.kind, _media_identity(item.url)) for item in body}
    if featured:
        existing.add((featured.kind, _media_identity(featured.url)))
    # An article-level layout may already have properly scoped body creatives.
    # Do not mingle them with global page/RSS fallbacks from related stories.
    if not any(item.kind == 'image' for item in body) and featured is None:
        for idx, raw in enumerate(fallback_urls[:24], start=1):
            parsed = valid_public_media(raw)
            if not parsed:
                continue
            kind, url = parsed
            identity = (kind, _media_identity(url))
            if identity in existing:
                continue
            existing.add(identity)
            body.append(PreparedMedia(len(body) + 1, kind, url,
                                      position=min(0.95, 0.75 + idx * 0.01)))
    return featured, body


_RECOMMENDATION_CONTEXT = (
    "related", "recommend", "more-stories", "more_stories", "read-next", "read_next",
    "trending", "popular", "you-may-like", "also-like", "outbrain", "taboola",
)

# 2.3.30: a CMS 'gallery' or schema flag does not prove that its DOM container
# belongs to this article. A site-wide sidebar/related-story image can carry
# genuine dimensions and even "schema_verified" while depicting another story.
# Check only explicit container membership, never a publisher/country/brand.
_SITE_WIDGET_CONTEXT_2330 = re.compile(
    r"(?iu)(?:^|[\s_/-])(?:"
    r"related(?:[-_ ](?:posts?|stories|articles|content))?|"
    r"recommend(?:ed|ations?)?|read[-_ ]next|"
    r"you[-_ ]may[-_ ](?:also[-_ ])?like|"
    r"sidebar|side[-_ ]rail|site[-_ ]wide|"
    r"more[-_ ]stories|trending|popular[-_ ]posts?|latest[-_ ]posts?|"
    r"product[-_ ]widgets?|shop[-_ ]now|gear[-_ ]up|"
    r"outbrain|taboola"
    r")(?=$|[\s_/-])"
)


def _site_widget_media_2330(item: PreparedMedia) -> bool:
    # Context is retained by the article extractor from HTML ancestry.
    # Caption, title, alt, image filename and surrounding news copy cannot
    # negate direct evidence that a block lives in a shared recommendation rail.
    return bool(_SITE_WIDGET_CONTEXT_2330.search(str(item.context or "")))


def _creativeboom_source_media_proof_2341(
    item: PreparedMedia, *, source_url: str, title: str, article_text: str
) -> bool:
    """Do not trust Creative Boom's shared video/related-story rails as art.

    Page/schema declarations establish a DOM location, not this story's media.
    Require source-specific descriptive image evidence for body/gallery items.
    """
    host = (urlsplit(source_url).hostname or "").casefold()
    if host not in {"creativeboom.com", "www.creativeboom.com"}:
        return True
    if item.kind != "image" or item.featured:
        return True
    # A shared word ("making money" vs "making a paper boat") is not
    # enough to prove provenance, even if the CMS marks a thumb as schema
    # verified or article-level page-declared media.
    weak = {"making", "watch", "video", "other", "thumbnail", "thumb", "latest",
            "gallery", "content", "website", "image", "images", "article", "story",
            "stories", "news", "page", "clip", "reel", "post", "posts"}
    evidence = _text_tokens(_evidence_text(item)) - weak
    title_hits = len(evidence & (_text_tokens(title) - weak))
    body_hits = len(evidence & (_text_tokens(article_text[:4500]) - weak))
    return title_hits >= 1 or body_hits >= 2 or (
        item.classification in {"infographic", "screenshot"} and body_hits >= 1
    )


def _in_story_gallery(item: PreparedMedia, *, title: str, article_text: str) -> bool:
    """Whether a gallery block may use the commercial weak-alt relaxation.

    RC112 relaxes lexical evidence for gallery items because real campaign
    galleries often have EMPTY alt text. 2.2.3 keeps that, but a gallery card
    whose own caption/alt describes a different story (recommendation rails such
    as "Top 90 Interactive Trends in September") or that sits in a
    related/recommended container is not part of this story's gallery.
    """
    context = (item.context or "").casefold()
    if any(marker in context for marker in _RECOMMENDATION_CONTEXT):
        return False
    described = _text_tokens(" ".join((item.caption, item.alt)))
    if not described:
        # Genuine source galleries may have no caption, and cutting all of
        # them destroys legitimate artwork. Reject commerce/gallery noise by
        # container and page-section provenance before this narrow relaxation.
        return True
    title_overlap, article_overlap, _count = _semantic_media_evidence(item, title=title, article_text=article_text)
    return title_overlap >= 1 or article_overlap >= 1


def prepare_article_media(
    layout_json: str,
    fallback_urls: list[str],
    *,
    title: str = "",
    article_text: str = "",
    source_url: str = "",
    marketing_context: bool = False,
    excluded_urls: set[str] | None = None,
) -> PreparedArticleMedia:
    """Validate and rank source media. Media is mandatory at publication time.

    ``marketing_context`` relaxes only ambiguous topical words such as
    ``advertisement``/``promo``. It never relaxes sponsor/affiliate/banner/tracker
    or logo/avatar safety rules.
    """
    # Source text on some publishers includes a shared commerce footer.
    # Do not allow retail terms in that footer to justify unrelated thumbnails.
    if "creativebloq.com" in source_url.casefold():
        article_text = re.split(r"(?im)^\s*gear up!?\s*$", str(article_text or ""), maxsplit=1)[0]
    featured, body = _layout_items(layout_json, fallback_urls)
    drop_reasons: dict[str, int] = {}

    def dropped(reason: str) -> None:
        drop_reasons[reason] = drop_reasons.get(reason, 0) + 1

    excluded_identities = {_media_identity(url) for url in (excluded_urls or set())}
    if featured and featured.kind != "image":
        # Non-image OG hints have not passed article-specific video proof.
        body.insert(0, featured)
        featured = None
    if featured and _media_identity(featured.url) in excluded_identities:
        featured = None
        dropped("already_published")
    if featured and featured.kind == "image" and _site_widget_media_2330(featured):
        featured = None
        dropped("site_wide_widget_media_2330")
    if featured and featured.kind == "image":
        foreign_reason = _foreign_story_image_reason(featured, source_url=source_url)
        if foreign_reason:
            dropped(foreign_reason)
            featured = None
    if featured and featured.kind == "image":
        featured.classification = _classify(featured)
        featured = _probe_article_image(featured, marketing_context=marketing_context,
                                        title=title, article_text=article_text)
        if featured is None:
            dropped(_take_probe_reason())
        if featured:
            featured.relevance_score = _score(
                featured, title=title, article_text=article_text, marketing_context=marketing_context
            )
            semantic_ok = _semantic_media_match(featured, title=title, article_text=article_text)
            # A validated OG/featured image comes from the article itself. For a
            # marketing newsroom, generic metadata like "campaign creative" may
            # contain no title tokens even though the image is the subject of the
            # story. Keep it, but only after hard-noise and binary image checks.
            # No blanket semantic bypass for marketing hero: unrelated
            # sponsor/related-story images are otherwise marked valid.
            if featured.relevance_score < 35 or not semantic_ok:
                featured = None
                dropped("featured_not_story_media")

    prepared: list[PreparedMedia] = []
    seen_hashes: set[str] = set()
    seen_visual: list[tuple[str, float]] = []
    seen_urls: set[str] = set()
    seen_identities: set[str] = set()
    # Preserve the selected hero's binary identity so alternate-sized body URLs
    # cannot upload its identical pixels as another gallery image.
    if featured is not None:
        if featured.digest:
            seen_hashes.add(featured.digest)
        if featured.perceptual_hash:
            seen_visual.append((featured.perceptual_hash, featured.width / max(1, featured.height)))
        seen_urls.add(featured.url)
        seen_identities.add(_media_identity(featured.url))
    from .video_links import canonical_video_url
    from .video_recovery_2381 import central_video_signal
    # Distinct article-scoped players, not recommendation rails or arbitrary URLs.
    # A generic single embedded player can represent a central video story;
    # multiple opaque players must still have independent semantic proof.
    scoped_players = {canonical_video_url(x.url) for x in body
        if x.kind == 'iframe' and x.video_provenance == 'article_iframe'
        and canonical_video_url(x.url) and not _site_widget_media_2330(x)
        and not _hard_reject(x,marketing_context=marketing_context,story_title=title,story_text=article_text)
        and (not x.linked_page_url or canonical_video_url(x.linked_page_url)==canonical_video_url(x.url))}
    for item in body:
        # Apply before classification, schema/page declarations and the
        # weak-alt creative-gallery relaxation, including inherited READY.
        if _site_widget_media_2330(item):
            dropped("site_wide_widget_media_2330")
            continue
        foreign_reason = _foreign_story_image_reason(item, source_url=source_url)
        if foreign_reason:
            dropped(foreign_reason)
            continue
        identity = _media_identity(item.url)
        if identity in excluded_identities:
            dropped("already_published")
            continue
        if identity in seen_identities:
            dropped("same_asset_rendition")
            continue
        if _hard_reject(item, marketing_context=marketing_context,
                        story_title=title, story_text=article_text):
            dropped("hard_reject")
            continue
        item.classification = _classify(item)
        if item.kind == "image":
            if not _creativeboom_source_media_proof_2341(
                item, source_url=source_url, title=title, article_text=article_text
            ):
                dropped("creativeboom_nonstory_media_2341")
                continue
            resolved = _probe_article_image(item, marketing_context=marketing_context,
                                            title=title, article_text=article_text)
            if not resolved:
                dropped(_take_probe_reason())
                continue
            if resolved.digest and resolved.digest in seen_hashes:
                dropped("binary_duplicate")
                continue
            if resolved.perceptual_hash:
                ratio = resolved.width / max(1, resolved.height)
                if any(abs(ratio - prev_ratio) <= 0.1 and
                       (int(resolved.perceptual_hash, 16) ^ int(prev_hash, 16)).bit_count() <= 3
                       for prev_hash, prev_ratio in seen_visual):
                    dropped("visual_duplicate")
                    continue
            if resolved.url in seen_urls:
                dropped("binary_duplicate")
                continue
            if not _creativeboom_source_media_proof_2341(
                resolved, source_url=source_url, title=title, article_text=article_text
            ):
                dropped("creativeboom_nonstory_media_2341")
                continue
            resolved.relevance_score = _score(
                resolved, title=title, article_text=article_text, marketing_context=marketing_context
            )
            semantic_ok = _semantic_media_match(resolved, title=title, article_text=article_text)
            # For marketing stories an early in-article creative is legitimate even
            # if its alt text says only "promo"/"campaign". Do not extend this to
            # late recommendation cards.
            # 2.3.40: Creative Boom's gallery markup may include site-wide
            # images. A gallery class or schema flag alone does not prove
            # article ownership: require article-specific image metadata.
            creativeboom = (urlsplit(source_url).hostname or '').casefold().endswith('creativeboom.com')
            title_hits, body_hits, _ = _semantic_media_evidence(
                resolved, title=title, article_text=article_text)
            article_owned_gallery = (
                not creativeboom or not resolved.gallery or resolved.page_declared or
                title_hits >= 1 or body_hits >= 2
            )
            if not article_owned_gallery:
                dropped('creativeboom_gallery_not_bound_to_story_2340')
                continue
            if (marketing_context and not semantic_ok and resolved.gallery
                    and _in_story_gallery(resolved, title=title, article_text=article_text)):
                # Keep genuine creative galleries even when alt text is blank;
                # disallow repeated sitewide art via cross-story source guard.
                resolved.relevance_score = max(40.0, resolved.relevance_score)
                semantic_ok = True
            if not semantic_ok:
                dropped("not_story_media")
                continue
            if resolved.relevance_score < 38:
                dropped("low_relevance")
                continue
            if resolved.digest:
                seen_hashes.add(resolved.digest)
            if resolved.perceptual_hash:
                seen_visual.append((resolved.perceptual_hash, resolved.width / max(1, resolved.height)))
            seen_urls.add(resolved.url)
            prepared.append(resolved)
        else:
            item.relevance_score = _score(
                item, title=title, article_text=article_text, marketing_context=marketing_context
            )
            from .source_media_2357 import video_has_story_proof
            single_scoped_player = (item.kind == 'iframe' and item.video_provenance == 'article_iframe'
                and len(scoped_players) == 1 and canonical_video_url(item.url) in scoped_players
                and (not item.linked_page_url or canonical_video_url(item.linked_page_url)==canonical_video_url(item.url))
                and central_video_signal(title,article_text))
            if not (video_has_story_proof(item, title, article_text) or single_scoped_player):
                dropped("video_without_article_proof_2357")
                continue
            if single_scoped_player: item.relevance_score=max(55.0,item.relevance_score)
            if item.relevance_score < 38:
                dropped("low_relevance")
                continue
            if item.url in seen_urls:
                dropped("binary_duplicate")
                continue
            seen_urls.add(item.url)
            prepared.append(item)
        seen_identities.add(identity)
        if len(prepared) >= 24:
            break
    prepared.sort(key=lambda item: (item.position, -item.relevance_score))
    result = PreparedArticleMedia(featured, prepared, drop_reasons=drop_reasons)
    primary_video = result.primary_video
    if primary_video is not None and primary_video.kind == "iframe":
        result.video_preview = _youtube_preview(primary_video)
    return result
