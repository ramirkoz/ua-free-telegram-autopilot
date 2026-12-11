from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .media import canonical_asset_key, decode_media, encode_media


@dataclass(slots=True)
class ExtractedArticle:
    title: str
    text: str
    media_urls: list[str]
    layout_json: str = ""


_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr",
}
_ALWAYS_SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "form", "aside"}
_BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre"}
_GALLERY_CONTEXT_MARKERS = (
    "gallery", "carousel", "slideshow", "slider", "swiper", "slick-slide",
    "gallery-item", "gallery__item", "image-gallery", "photo-gallery",
    "view-gallery", "lightbox", "flickity", "splide",
)

_NOISE_PHRASES = (
    "cocoon ai summary", "ai-summary", "ai_summary", "ai summary", "advertorial",
    "sponsored", "sponsor", "affiliate", "newsletter", "related-content",
    "related_content", "recommended-content", "recommended_content", "recommendation-widget", "recommendation-card", "recommendation_card", "outbrain",
    "taboola", "revcontent", "ad-slot", "ad_slot", "ad-unit", "ad_unit", "ad-container", "ad_container",
    "google-ad", "google_ad", "doubleclick", "native-ad", "native_ad", "commercial-widget",
    "gear-up", "best-deals", "deal-widget", "shopping-widget", "product-widget",
    "price-comparison", "deal-carousel", "hawk-widget", "ecommerce-widget",
)
_NOISE_EXACT_TOKENS = {
    "ad", "ads", "advert", "banner", "banners", "sponsor", "sponsored",
    "affiliate", "recommendations",
}
_MEDIA_CONTEXT_NOISE = {
    "author", "authors", "byline", "avatar", "profile", "headshot", "share", "sharing", "social", "toolbar",
    "newsletter", "subscribe", "subscription", "comment", "comments", "related", "recommended", "recommendations",
}
_BAD_MEDIA_URL_PHRASES = (
    "doubleclick.net", "googlesyndication.com", "googleadservices.com", "amazon-adsystem.com", "adservice.google",
    "outbrain.com", "taboola.com", "/sponsored/", "/sponsor/",
    "/affiliate/", "/banner/", "/banners/", "adserver", "ad-server", "adunit",
    "ad-unit", "tracking", "pixel.gif", "1x1.gif",
)
_BAD_GENERIC_MEDIA_PHRASES = (
    "logo", "avatar", "icon", "sprite", "emoji", "tracking", "pixel", "badge", "favicon", "analytics",
    "cocoon-ai", "cocoon_ai", "cocoon ai", "ai-summary", "ai_summary", "ai summary",
)
_BOILERPLATE_LINES = (
    "cocoon ai summary", "ai-generated summary", "ai generated summary", "powered by cocoon",
    "stay up to date with the latest content by subscribing", "you’re reading electrek", "you're reading electrek",
)


def _normalized_tokens(value: str) -> tuple[str, set[str]]:
    lowered = (value or "").casefold().replace("_", "-")
    plain = re.sub(r"[^a-z0-9]+", " ", lowered)
    return lowered, {token for token in plain.split() if token}


def _looks_noisy_context(value: str) -> bool:
    lowered, tokens = _normalized_tokens(value)
    return any(phrase in lowered for phrase in _NOISE_PHRASES) or bool(tokens & _NOISE_EXACT_TOKENS)


def _looks_noneditorial_media_context(value: str) -> bool:
    lowered, tokens = _normalized_tokens(value)
    if _looks_noisy_context(value):
        return True
    return bool(tokens & _MEDIA_CONTEXT_NOISE)


def _media_url_allowed(url: str) -> bool:
    lowered = url.casefold()
    return not any(token in lowered for token in (*_BAD_GENERIC_MEDIA_PHRASES, *_BAD_MEDIA_URL_PHRASES))


def _best_srcset(value: str) -> str:
    choices: list[tuple[float, str]] = []
    for part in (value or "").split(","):
        bits = part.strip().split()
        if not bits:
            continue
        score = 1.0
        if len(bits) > 1:
            descriptor = bits[-1].casefold()
            try:
                if descriptor.endswith("w"):
                    score = float(descriptor[:-1])
                elif descriptor.endswith("x"):
                    score = float(descriptor[:-1]) * 1000
            except ValueError:
                pass
        choices.append((score, bits[0]))
    return max(choices, default=(0.0, ""), key=lambda item: item[0])[1]


def editorial_media_candidate(
    base_url: str,
    value: str,
    *,
    alt: str = "",
    context: str = "",
    width: int = 0,
    height: int = 0,
    featured: bool = False,
) -> str:
    raw = (value or "").strip()
    if not raw or raw.startswith(("data:", "blob:")):
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    url = urljoin(base_url, raw)
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.hostname or not _media_url_allowed(url):
        return ""
    # 2.2.3: vector files are site icons/logos/menu art, never story photos, and
    # Telegram cannot send them as photos. They also inflated gallery counts
    # (menu SVGs inside a "membership-slider" were counted as a 15-item gallery).
    if parts.path.casefold().endswith((".svg", ".svgz")):
        return ""
    # Featured metadata is not trusted. Publishers frequently put sponsor banners or
    # AI-summary promos into og:image, so the same hard editorial filters apply.
    if _looks_noneditorial_media_context(" ".join((alt, context))):
        return ""
    if (width and width < 220) or (height and height < 140):
        return ""
    if width >= 360 and height >= 40 and width / max(height, 1) >= 4.0:
        return ""
    return url[:3000]


def _clean_text(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [line for line in lines if len(line) >= 2]
    if not lines:
        return ""
    drop: set[int] = set()
    for idx, line in enumerate(lines):
        low = line.casefold()
        if any(marker in low for marker in _BOILERPLATE_LINES):
            drop.add(idx)
            if "cocoon ai summary" in low:
                if idx > 0 and len(lines[idx - 1]) <= 1400:
                    drop.add(idx - 1)
                if idx + 1 < len(lines) and len(lines[idx + 1]) <= 1400:
                    drop.add(idx + 1)
    return "\n".join(line for i, line in enumerate(lines) if i not in drop)


class _ArticleHTMLParser(HTMLParser):
    """Extract article text and preserve editorial media in source order.

    RC6 collected a flat media bag and the old renderer mixed it into article content.
    RC7 records media as blocks at their actual article position. Featured metadata is
    kept separately for the Telegram hero and is not blindly duplicated in the article body.
    """

    def __init__(self, base_url: str, *, include_main: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.include_main = include_main
        self.article_seen = False
        self.main_seen = False
        self.depth = 0
        self.skip_depths: list[int] = []
        self.article_depths: list[int] = []
        self.context_by_depth: dict[int, str] = {}
        # The URL behind an image card distinguishes an actual story photo from
        # a recommended/linked article thumbnail embedded in the same DOM scope.
        self.links_by_depth: dict[int, str] = {}
        self.all_chunks: list[str] = []
        self.title_chunks: list[str] = []
        self.in_title = False
        self.blocks: list[dict[str, object]] = []
        self.text_capture: tuple[int, str, list[str]] | None = None
        self.figure: dict[str, object] | None = None
        self.figcaption_depth = 0
        self.featured_media = ""
        self.featured_alt = ""
        self.featured_title = ""
        self.featured_url = ""
        self.featured_type = ""
        self.twitter_card = ""
        self.featured_video = ""
        self.featured_video_poster = ""
        self.gallery_depths: list[int] = []
        self.video_depths: list[int] = []
        self.page_image_candidates: list[dict[str, object]] = []
        self.explicit_gallery_candidates: list[dict[str, object]] = []
        self.explicit_gallery_signal = False
        # Creative Bloq embeds global affiliate/product images after "Gear up".
        # Those are page furniture, not images of the specific story.
        self._commercial_tail = False

    @property
    def in_article(self) -> bool:
        return bool(self.article_depths)

    @property
    def skipping(self) -> bool:
        return bool(self.skip_depths)

    @property
    def in_gallery(self) -> bool:
        return bool(self.gallery_depths)

    @staticmethod
    def _gallery_context(value: str) -> bool:
        low=str(value or "").casefold()
        return any(marker in low for marker in _GALLERY_CONTEXT_MARKERS)

    @staticmethod
    def _attrs_text(values: dict[str, str]) -> str:
        keys = (
            "id", "class", "role", "aria-label", "title", "alt", "rel", "href", "data-testid",
            "data-component", "data-type", "data-name", "data-slot", "data-ad", "data-advertiser", "data-zone",
        )
        return " ".join(values.get(key, "") for key in keys if values.get(key))

    def _context(self, own: str = "") -> str:
        parts = [self.context_by_depth[key] for key in sorted(self.context_by_depth) if self.context_by_depth[key]]
        if own:
            parts.append(own)
        return " ".join(parts)

    @staticmethod
    def _int_attr(value: str) -> int:
        try:
            return int(float(value or "0"))
        except ValueError:
            return 0

    def _image_candidate(self, values: dict[str, str], *, featured: bool = False, gallery_hint: bool = False) -> dict[str, object] | None:
        candidates = [values.get(key, "") for key in ("data-src", "data-lazy-src", "data-original", "data-original-src", "data-image-src", "data-image")]
        candidates += [_best_srcset(values.get(key,"")) for key in ("data-srcset","data-lazy-srcset","srcset")]
        candidates.append(values.get("src", ""))
        alt = values.get("alt", "")
        context = self._context(self._attrs_text(values))
        width, height = self._int_attr(values.get("width", "")), self._int_attr(values.get("height", ""))
        url = next((url for candidate in candidates if candidate and (url := editorial_media_candidate(
            self.base_url, candidate, alt=alt, context=context,
            width=0 if gallery_hint else width, height=0 if gallery_hint else height, featured=featured,
        ))), "")
        if not url:
            return None
        return {
            "kind": "image", "url": url, "alt": " ".join(alt.split())[:500],
            "width": width, "height": height, "context": " ".join(context.split())[:800],
            "linked_page_url": self.links_by_depth[max(self.links_by_depth)] if self.links_by_depth else "",
        }

    def _finish_text_capture(self) -> None:
        if not self.text_capture:
            return
        _depth, _tag, chunks = self.text_capture
        text = " ".join("".join(chunks).split()).strip()
        self.text_capture = None
        if len(text) >= 2 and not any(marker in text.casefold() for marker in _BOILERPLATE_LINES):
            if not self.blocks or self.blocks[-1].get("type") != "text" or self.blocks[-1].get("text") != text:
                self.blocks.append({"type": "text", "text": text[:12_000]})

    def _finish_figure(self) -> None:
        if not self.figure:
            return
        candidates = list(self.figure.get("candidates") or [])
        caption = " ".join("".join(self.figure.get("caption_chunks") or []).split()).strip()[:1000]
        if candidates:
            # Choose the largest declared rendition inside a figure. srcset variants
            # and lazy placeholders are therefore collapsed before publication.
            candidates.sort(key=lambda row: (int(row.get("width") or 0) * int(row.get("height") or 0), int(row.get("width") or 0)), reverse=True)
            media = dict(candidates[0])
            media.update({"type": "media", "caption": caption, "gallery": bool(self.figure.get("gallery"))})
            self.blocks.append(media)
        self.figure = None
        self.figcaption_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        self.depth += 1
        values = {str(k).casefold(): str(v or "") for k, v in attrs}
        own_context = self._attrs_text(values)
        self.context_by_depth[self.depth] = own_context
        if tag == "a" and values.get("href"):
            self.links_by_depth[self.depth] = urljoin(self.base_url, values["href"])[:3000]

        # Some publishers (notably TrendHunter-like layouts) expose the gallery only
        # through a VIEW GALLERY control while the surrounding wrapper has no useful
        # gallery class. Keep a bounded trail of page image candidates so the explicit
        # control can retroactively claim the immediately preceding hero/thumbnails.
        if self._gallery_context(own_context):
            self.explicit_gallery_signal = True
            if self.page_image_candidates:
                self.explicit_gallery_candidates = list(self.page_image_candidates[-12:])

        should_skip = tag in _ALWAYS_SKIP_TAGS or _looks_noisy_context(self._context())
        if should_skip and not self.skipping:
            self.skip_depths.append(self.depth)

        if tag == "article" and not self.skipping:
            self.article_seen = True
            self.article_depths.append(self.depth)
        elif tag == "main" and self.include_main and not self.skipping:
            self.main_seen = True
            self.article_depths.append(self.depth)

        # RC112: publisher galleries/carousels are editorial media in their own right.
        # They are frequently siblings of <article> instead of descendants, so a strict
        # article-only scope loses the actual story visuals even though the browser shows them.
        if tag in {"div","section","ul","ol","figure","aside"} and not self.skipping and self._gallery_context(self._context(own_context)):
            self.gallery_depths.append(self.depth)
        if tag == "title":
            self.in_title = True

        if tag == "meta":
            prop = (values.get("property") or values.get("name") or "").casefold()
            content = values.get("content", "").strip()
            if prop in {"og:title", "twitter:title"} and content and not self.featured_title:
                self.featured_title = " ".join(content.split())[:500]
            elif prop == "og:url" and content and not self.featured_url:
                self.featured_url = urljoin(self.base_url, content)[:3000]
            elif prop == "og:type" and content and not self.featured_type:
                self.featured_type = content.casefold()[:120]
            elif prop == "twitter:card" and content and not self.twitter_card:
                self.twitter_card = content.casefold()[:120]
            if prop in {"og:image:alt", "twitter:image:alt"}:
                alt = " ".join(content.split()).strip()
                if alt and not self.featured_alt:
                    self.featured_alt = alt[:500]
            if prop in {"og:image", "og:image:secure_url", "twitter:image", "twitter:image:src"} and not self.featured_media:
                url = editorial_media_candidate(self.base_url, content, alt=self.featured_alt, featured=True)
                if url:
                    self.featured_media = encode_media("image", url)
            if prop in {"og:video:thumbnail_url", "og:video:thumbnail", "video:thumbnail_url"} and not self.featured_video_poster:
                url = editorial_media_candidate(self.base_url, content, context="video poster", featured=True)
                if url:
                    self.featured_video_poster = encode_media("image", url)
            if prop in {"og:video", "og:video:url", "og:video:secure_url", "twitter:player"} and not self.featured_video:
                candidate = content
                low = candidate.casefold()
                kind = "iframe" if any(host in low for host in ("youtube.com", "youtu.be", "youtube-nocookie.com", "vimeo.com", "player.vimeo.com")) else "video"
                url = editorial_media_candidate(self.base_url, candidate, context="featured video")
                if url:
                    self.featured_video = encode_media(kind, url)

        if tag == "img" and not self.skipping and not self._commercial_tail:
            page_candidate = self._image_candidate(values, gallery_hint=True)
            if page_candidate:
                self.page_image_candidates.append(page_candidate)
                if len(self.page_image_candidates) > 32:
                    self.page_image_candidates = self.page_image_candidates[-32:]

        if (self.in_article or self.in_gallery) and not self.skipping and not self._commercial_tail:
            if tag == "figure" and self.figure is None:
                self._finish_text_capture()
                self.figure = {"depth": self.depth, "candidates": [], "caption_chunks": [], "gallery": bool(self.in_gallery)}
            elif tag == "figcaption" and self.figure is not None:
                self.figcaption_depth = self.depth
            elif tag in _BLOCK_TAGS and self.figure is None and self.text_capture is None:
                self.text_capture = (self.depth, tag, [])

            if tag == "img":
                candidate = self._image_candidate(values)
                if candidate:
                    if self.figure is not None:
                        self.figure["candidates"].append(candidate)  # type: ignore[index]
                    else:
                        self._finish_text_capture()
                        self.blocks.append({"type": "media", **candidate, "caption": "", "gallery": bool(self.in_gallery)})
            elif tag == "video":
                if self.in_article:
                    self.video_depths.append(self.depth)
                poster = (values.get("poster") or values.get("data-poster") or values.get("data-poster-src") or "").strip()
                if poster and not self.featured_video_poster:
                    poster_url = editorial_media_candidate(
                        self.base_url, poster,
                        alt=(values.get("title") or values.get("aria-label") or ""),
                        context=self._context("article video poster"), featured=True,
                    )
                    if poster_url:
                        self.featured_video_poster = encode_media("image", poster_url)
                # A blank/blob/placeholder src must not hide a valid lazy source.
                url = next((url for key in ("src", "data-src", "data-video-src", "data-lazy-src")
                            if values.get(key) and (url := editorial_media_candidate(self.base_url, values[key], context=self._context()))), "")
                if url:
                    self._finish_text_capture()
                    self.blocks.append({
                        "type": "media", "kind": "video", "url": url, "caption": "",
                        "video_provenance": "article_html5" if self.in_article else "gallery_html5",
                        "linked_page_url": self.links_by_depth[max(self.links_by_depth)] if self.links_by_depth else "",
                        "alt": " ".join((values.get("title") or values.get("aria-label") or "").split())[:500],
                        "context": " ".join(self._context(self._attrs_text(values)).split())[:800],
                        "gallery": bool(self.in_gallery),
                    })
            elif tag == "source" and self.video_depths and self.in_article and not (values.get("type") or "").casefold().startswith(("image/", "audio/")):
                # A blank/blob/placeholder src must not hide a valid lazy source.
                url = next((url for key in ("src", "data-src", "data-video-src", "data-lazy-src")
                            if values.get(key) and (url := editorial_media_candidate(self.base_url, values[key], context=self._context()))), "")
                if url:
                    self._finish_text_capture()
                    self.blocks.append({
                        "type": "media", "kind": "video", "url": url, "caption": "",
                        "video_provenance": "article_html5" if self.in_article else "gallery_html5",
                        "linked_page_url": self.links_by_depth[max(self.links_by_depth)] if self.links_by_depth else "",
                        "alt": " ".join((values.get("title") or values.get("aria-label") or "").split())[:500],
                        "context": " ".join(self._context(self._attrs_text(values)).split())[:800],
                        "gallery": bool(self.in_gallery),
                    })
            elif tag == "blockquote" and "tiktok-embed" in (values.get("class") or "").casefold() and self.in_article:
                from .video_links import canonical_video_url
                candidate = canonical_video_url(values.get("cite") or "")
                if candidate and candidate.startswith("https://www.tiktok.com/"):
                    url = editorial_media_candidate(self.base_url, candidate, context=self._context())
                    if url:
                        self._finish_text_capture()
                        self.blocks.append({"type":"media", "kind":"iframe", "url":url, "caption":"",
                                            "alt":str(values.get("title") or values.get("aria-label") or "")[:500],
                                            "context":self._context()[:800], "video_provenance":"article_social_embed"})
            elif tag == "iframe":
                from .video_links import canonical_video_url
                # Only a recognized actual player URL, not a substring match on an unrelated host.
                url = next((safe for key in ("src", "data-src", "data-lazy-src", "data-embed-url", "data-video-url", "data-url")
                            if values.get(key) and (candidate := canonical_video_url(urljoin(self.base_url, values[key])))
                            and (safe := editorial_media_candidate(self.base_url, candidate, context=self._context()))), "")
                if url:
                    self._finish_text_capture()
                    self.blocks.append({
                        "type": "media", "kind": "iframe", "url": url, "caption": "",
                        "alt": " ".join((values.get("title") or values.get("aria-label") or "").split())[:500],
                        "context": " ".join(self._context(self._attrs_text(values)).split())[:800],
                        "gallery": bool(self.in_gallery),
                        "video_provenance": "article_iframe" if self.in_article else "gallery_iframe",
                        "linked_page_url": self.links_by_depth[max(self.links_by_depth)] if self.links_by_depth else "",
                    })
            elif "youtube" in tag or "youtube" in (values.get("class") or "").casefold():
                video_id = values.get("videoid") or values.get("video-id") or values.get("data-videoid") or values.get("data-video-id") or ""
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    url = editorial_media_candidate(
                        self.base_url, f"https://www.youtube.com/embed/{video_id}", context=self._context(self._attrs_text(values))
                    )
                    if url:
                        self._finish_text_capture()
                        self.blocks.append({
                            "type": "media", "kind": "iframe", "url": url, "caption": "",
                            "alt": " ".join((values.get("title") or values.get("aria-label") or "YouTube video").split())[:500],
                            "context": " ".join(self._context(self._attrs_text(values)).split())[:800],
                            "gallery": bool(self.in_gallery),
                            "video_provenance": "article_iframe" if self.in_article else "gallery_iframe",
                            "linked_page_url": self.links_by_depth[max(self.links_by_depth)] if self.links_by_depth else "",
                        })
            elif tag == "a":
                candidate = values.get("href", "")
                low = candidate.casefold()
                if any(host in low for host in ("youtube.com/watch", "youtu.be/", "vimeo.com/")):
                    url = editorial_media_candidate(self.base_url, candidate, context=self._context(self._attrs_text(values)))
                    if url:
                        self._finish_text_capture()
                        self.blocks.append({
                            "type": "media", "kind": "iframe", "url": url, "caption": "",
                            "alt": " ".join((values.get("title") or values.get("aria-label") or "Video").split())[:500],
                            "context": " ".join(self._context(self._attrs_text(values)).split())[:800],
                            "gallery": bool(self.in_gallery),
                        })

        if tag in _VOID_TAGS:
            if self.gallery_depths and self.gallery_depths[-1] == self.depth:
                self.gallery_depths.pop()
            self.context_by_depth.pop(self.depth, None)
            self.links_by_depth.pop(self.depth, None)
            if self.skip_depths and self.skip_depths[-1] == self.depth:
                self.skip_depths.pop()
            self.depth = max(0, self.depth - 1)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.casefold() not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if self.text_capture and self.text_capture[0] == self.depth and tag == self.text_capture[1]:
            self._finish_text_capture()
        if self.figure and int(self.figure.get("depth") or 0) == self.depth and tag == "figure":
            self._finish_figure()
        if tag == "video" and self.video_depths and self.video_depths[-1] == self.depth:
            self.video_depths.pop()
        if tag == "figcaption" and self.figcaption_depth == self.depth:
            self.figcaption_depth = 0
        if tag == "title":
            self.in_title = False
        if self.article_depths and self.article_depths[-1] == self.depth and (tag == "article" or (self.include_main and tag == "main")):
            self._finish_text_capture()
            self.article_depths.pop()
        if self.skip_depths and self.skip_depths[-1] == self.depth:
            self.skip_depths.pop()
        if self.gallery_depths and self.gallery_depths[-1] == self.depth:
            self.gallery_depths.pop()
        self.context_by_depth.pop(self.depth, None)
        self.links_by_depth.pop(self.depth, None)
        self.depth = max(0, self.depth - 1)

    def handle_data(self, data: str) -> None:
        if self.skipping:
            return
        text = data
        stripped = " ".join(text.split())
        if not stripped:
            return
        # 2.3.28: the common "Gear up" price-comparison section comes
        # after the illustration. It must never produce article media.
        if ("creativebloq.com" in self.base_url.casefold()
                and (self.article_seen or self.in_article or self.in_gallery)
                and stripped.casefold().strip(" !:—.").strip() == "gear up"):
            self._commercial_tail = True
        if self._commercial_tail:
            return
        if self.in_title:
            self.title_chunks.append(stripped)
        if self._gallery_context(stripped):
            self.explicit_gallery_signal = True
            if self.page_image_candidates:
                self.explicit_gallery_candidates = list(self.page_image_candidates[-12:])
        self.all_chunks.append(stripped + " ")
        if self.figure is not None and self.figcaption_depth:
            self.figure["caption_chunks"].append(stripped + " ")  # type: ignore[index]
        elif self.text_capture is not None:
            self.text_capture[2].append(text)


def _normalize_layout(blocks: list[dict[str, object]], featured: str, featured_video: str = "") -> tuple[list[dict[str, object]], list[str]]:
    normalized: list[dict[str, object]] = []
    media_urls: list[str] = []
    seen_url: set[str] = set()
    marker = 0
    text_count = sum(1 for block in blocks if block.get("type") == "text") or 1
    text_seen = 0

    for block in blocks:
        if block.get("type") == "text":
            text = " ".join(str(block.get("text") or "").split()).strip()
            if text:
                normalized.append({"type": "text", "text": text[:12_000]})
                text_seen += 1
            continue
        if block.get("type") != "media":
            continue
        kind = str(block.get("kind") or "image")
        url = str(block.get("url") or "").strip()
        encoded = encode_media(kind, url)
        if not url or encoded in seen_url:
            continue
        seen_url.add(encoded)
        marker += 1
        normalized.append({
            "type": "media",
            "index": marker,
            "kind": kind,
            "url": url,
            "caption": " ".join(str(block.get("caption") or "").split())[:1000],
            "alt": " ".join(str(block.get("alt") or "").split())[:500],
            "position": round(text_seen / text_count, 4),
            "width": int(block.get("width") or 0),
            "height": int(block.get("height") or 0),
            "context": " ".join(str(block.get("context") or "").split())[:800],
            "linked_page_url": str(block.get("linked_page_url") or "")[:3000],
            "gallery": bool(block.get("gallery")),
            **({"video_provenance": str(block.get("video_provenance"))} if block.get("video_provenance") else {}),
        })
        media_urls.append(encoded)
        if marker >= 24:
            break

    if featured and featured not in media_urls:
        media_urls.insert(0, featured)
    if featured_video and featured_video not in media_urls:
        media_urls.insert(0, featured_video)
    layout = {"version": 5, "featured": featured, "featured_video": featured_video, "blocks": normalized}
    return normalized, media_urls[:24]



_JSONLD_SCRIPT_RE = re.compile(
    r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.I | re.S,
)



_ARTICLE_TYPES = {"article", "newsarticle", "blogposting", "report", "analysisnewsarticle"}
_GENERIC_TITLE_TOKENS = {
    "this", "that", "with", "from", "into", "about", "after", "before", "their", "your", "they", "have", "will",
    "news", "story", "article", "image", "photo", "video", "brand", "campaign", "company",
}


def _meaningful_tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9\u0400-\u04ff]+", (value or "").casefold())
        if len(token) >= 4 and token not in _GENERIC_TITLE_TOKENS
    }


def _same_article_url(left: str, right: str) -> bool:
    try:
        a, b = urlsplit(left or ""), urlsplit(right or "")
    except ValueError:
        return False
    if not a.hostname or not b.hostname or a.hostname.casefold() != b.hostname.casefold():
        return False
    pa = re.sub(r"/+", "/", a.path or "/").rstrip("/") or "/"
    pb = re.sub(r"/+", "/", b.path or "/").rstrip("/") or "/"
    return pa == pb


def _metadata_matches_article(meta_title: str, meta_url: str, base_url: str, title: str) -> bool:
    title_tokens = _meaningful_tokens(title)
    meta_tokens = _meaningful_tokens(meta_title)
    title_ok = bool(title_tokens and meta_tokens and (title_tokens & meta_tokens))
    url_ok = bool(meta_url and base_url and _same_article_url(meta_url, base_url))
    return title_ok and url_ok


def _media_url_tokens(value: str) -> set[str]:
    try:
        path = urlsplit(value or "").path
    except ValueError:
        path = value or ""
    return _meaningful_tokens(path.replace("-", " ").replace("_", " "))




def _page_hero_candidate(
    candidates: list[dict[str, object]],
    title: str,
    base_url: str,
) -> str:
    """Return a strongly article-bound page-level hero image.

    Some publishers render the lead image as a sibling of <article>/<main>. We already
    collect those images for gallery diagnostics; RC113 promotes only candidates with
    strong article identity evidence instead of accepting the first page image.
    """
    title_tokens = _meaningful_tokens(title)
    if not title_tokens:
        return ""
    best: tuple[float, str] | None = None
    for idx, row in enumerate(candidates[:32]):
        url = str(row.get("url") or "").strip()
        if not url:
            continue
        alt = str(row.get("alt") or "")
        context = str(row.get("context") or "")
        alt_tokens = _meaningful_tokens(alt)
        url_tokens = _media_url_tokens(url)
        overlap = len(title_tokens & (alt_tokens | url_tokens))
        strong_context = any(
            token in context.casefold()
            for token in ("hero", "lead", "featured", "feature-image", "article-image", "story-image", "main-image")
        )
        try:
            width = int(row.get("width") or 0)
            height = int(row.get("height") or 0)
        except (TypeError, ValueError):
            width = height = 0

        # Require article evidence. A generic large image is not enough because many
        # publisher pages place recommendation cards and house ads near the story.
        if overlap <= 0 and not strong_context:
            continue
        if strong_context and overlap <= 0 and width and height and (width < 600 or height < 300):
            continue

        score = float(overlap * 20)
        if strong_context:
            score += 12.0
        if width >= 900 and height >= 450:
            score += 8.0
        elif width >= 600 and height >= 300:
            score += 4.0
        # Earlier page images are more likely to be the lead visual.
        score += max(0.0, 6.0 - idx * 0.25)
        if best is None or score > best[0]:
            best = (score, encode_media("image", url))
    return best[1] if best else ""

def _safe_og_featured(
    featured: str,
    alt: str,
    title: str,
    *,
    meta_title: str = "",
    meta_url: str = "",
    meta_type: str = "",
    base_url: str = "",
) -> str:
    """Use page-level OG/Twitter image only when the asset itself is tied to the story.

    A matching og:title/og:url is necessary context but is not enough by itself: stale
    CMS cards can retain a foreign image while all other page metadata is correct. The
    image needs its own evidence via alt text, URL slug/article id, or equivalent tokens.
    """
    raw = str(featured or "").strip()
    if not raw:
        return ""
    title_tokens = _meaningful_tokens(title)
    if not title_tokens:
        return ""
    alt_tokens = _meaningful_tokens(alt)
    if alt_tokens & title_tokens:
        return raw
    asset_tokens = _media_url_tokens(raw)
    if asset_tokens & title_tokens:
        return raw
    try:
        source_path = urlsplit(base_url or "").path
        image_path = urlsplit(raw).path
    except ValueError:
        source_path = image_path = ""
    source_ids = set(re.findall(r"\d{6,}", source_path))
    image_ids = set(re.findall(r"\d{6,}", image_path))
    page_meta_ok = _metadata_matches_article(meta_title, meta_url, base_url, title)
    type_ok = not meta_type or "article" in meta_type or "website" in meta_type
    if page_meta_ok and type_ok and source_ids and (source_ids & image_ids):
        return raw
    return ""


def _safe_page_video(
    featured_video: str,
    *,
    title: str,
    base_url: str,
    meta_title: str = "",
    meta_url: str = "",
    poster: str = "",
    poster_alt: str = "",
) -> str:
    """Fail closed for page-level OG/Twitter video.

    Publisher pages often expose sticky/recommended players through og:video or
    twitter:player. A page-level video is accepted only when the video/poster asset
    has article-specific evidence. Structural video inside <article>/<main> and
    article-bound schema.org VideoObject are handled separately and remain trusted.
    """
    raw = str(featured_video or "").strip()
    if not raw:
        return ""
    title_tokens = _meaningful_tokens(title)
    if not title_tokens:
        return ""

    # Asset URL itself names the current story.
    if _media_url_tokens(raw) & title_tokens:
        return raw

    try:
        source_path = urlsplit(base_url or "").path
        video_path = urlsplit(raw.split("|", 1)[-1]).path
    except ValueError:
        source_path = video_path = ""
    source_ids = set(re.findall(r"\d{6,}", source_path))
    video_ids = set(re.findall(r"\d{6,}", video_path))
    if source_ids and (source_ids & video_ids):
        return raw

    # A verified article-level page identity plus a poster that independently binds
    # to the story is enough for player URLs whose own path is opaque (YouTube/Vimeo).
    if _metadata_matches_article(meta_title, meta_url, base_url, title):
        poster_raw = str(poster or "").strip()
        if not poster_raw:
            return ""
        poster_tokens = _media_url_tokens(poster_raw)
        alt_tokens = _meaningful_tokens(poster_alt)
        if (poster_tokens | alt_tokens) & title_tokens:
            return raw
        try:
            poster_path = urlsplit(poster_raw.split("|", 1)[-1]).path
        except ValueError:
            poster_path = ""
        poster_ids = set(re.findall(r"\d{6,}", poster_path))
        if source_ids and (source_ids & poster_ids):
            return raw
    return ""


def _image_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key in ("url", "contentUrl", "thumbnailUrl"):
            item = value.get(key)
            if isinstance(item, str) and item.strip():
                yield item.strip()
    elif isinstance(value, list):
        for item in value:
            yield from _image_values(item)


def _jsonld_nodes(html: str) -> list[dict]:
    nodes: list[dict] = []
    def walk(node):
        if isinstance(node, dict):
            nodes.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    for raw in _JSONLD_SCRIPT_RE.findall(str(html or "")):
        try:
            payload = json.loads(raw.strip())
        except Exception:
            continue
        walk(payload)
    return nodes


def _node_types(node: dict) -> set[str]:
    raw_type = node.get("@type")
    values = raw_type if isinstance(raw_type, list) else [raw_type]
    return {str(value or "").casefold() for value in values if value}


def _node_url_candidates(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key in ("@id", "url"):
            item = value.get(key)
            if isinstance(item, str):
                yield item
    elif isinstance(value, list):
        for item in value:
            yield from _node_url_candidates(item)


def _jsonld_node_matches_article(node: dict, *, title: str, base_url: str) -> bool:
    from .media_provenance_2414 import schema_matches
    return schema_matches(node,title,base_url)


def _jsonld_article_image_candidates(html: str, base_url: str, title: str = "", *, limit: int = 24) -> list[str]:
    """Return all schema.org Article images tied to the current article, in source order."""
    article_nodes = [node for node in _jsonld_nodes(html) if _node_types(node) & _ARTICLE_TYPES]
    ordered = [node for node in article_nodes if _jsonld_node_matches_article(node, title=title, base_url=base_url)]
    # Do not trust a single unrelated Article schema block (recommended story,
    # embedded advertorial, or site-level JSON-LD). Gallery metadata may bypass
    # lexical matching later, so article identity must be proven here.
    out: list[str] = []
    seen: set[str] = set()
    for node in ordered:
        for key in ("image", "thumbnailUrl", "primaryImageOfPage"):
            for candidate in _image_values(node.get(key)):
                url = editorial_media_candidate(base_url, candidate, context="schema article image", featured=True)
                if not url:
                    continue
                encoded=encode_media("image", url)
                if encoded in seen:
                    continue
                seen.add(encoded)
                out.append(encoded)
                if len(out) >= max(1,min(24,int(limit))):
                    return out
    return out


def _jsonld_article_image_candidate(html: str, base_url: str, title: str = "") -> str:
    items=_jsonld_article_image_candidates(html,base_url,title,limit=1)
    return items[0] if items else ""


def _video_object_values(node: dict, base_url: str) -> tuple[str, str]:
    video = ""
    poster = ""
    for key in ("contentUrl", "embedUrl", "url"):
        value = node.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        absolute = urljoin(base_url, value.strip())
        from .video_links import canonical_video_url
        if canonical_video_url(absolute):
            url = editorial_media_candidate(base_url, absolute, context="jsonld video")
            if url:
                video = encode_media("iframe", url)
                break
        path = urlsplit(absolute).path.casefold()
        if path.endswith((".mp4", ".m4v", ".mov", ".webm")) or (key == "contentUrl" and str(node.get("encodingFormat") or "").casefold().startswith("video/")):
            url = editorial_media_candidate(base_url, absolute, context="jsonld video")
            if url:
                video = encode_media("video", url)
                break
    for key in ("thumbnailUrl", "thumbnail", "image"):
        for candidate in _image_values(node.get(key)):
            url = editorial_media_candidate(base_url, candidate, context="verified video poster", featured=True)
            if url:
                poster = encode_media("image", url)
                break
        if poster:
            break
    return video, poster


def _jsonld_video_media_candidates(html: str, base_url: str, title: str = "") -> tuple[str, str]:
    """Return (video, poster) only from VideoObject data attributable to this story."""
    nodes = _jsonld_nodes(html)
    # Strongest case: a VideoObject nested directly under the matching Article node.
    articles = [node for node in nodes if _node_types(node) & _ARTICLE_TYPES and _jsonld_node_matches_article(node, title=title, base_url=base_url)]
    for article in articles:
        video_value = article.get("video")
        candidates: list[dict] = []
        def collect(value):
            if isinstance(value, dict):
                if "videoobject" in _node_types(value):
                    candidates.append(value)
                for nested in value.values():
                    collect(nested)
            elif isinstance(value, list):
                for nested in value:
                    collect(nested)
        collect(video_value)
        refs=video_value if isinstance(video_value,list) else [video_value]
        for ref in refs:
            if isinstance(ref,dict) and ref.get("@id"):
                matching=[n for n in nodes if n.get("@id")==ref.get("@id") and "videoobject" in _node_types(n)]
                if len(matching)==1 and matching[0] not in candidates:candidates.append(matching[0])
        for candidate in candidates:
            video, poster = _video_object_values(candidate, base_url)
            if video or poster:
                return video, poster
    # Some CMSes expose the VideoObject as a sibling in @graph. Require its own
    # title/name/description to overlap this article before trusting the thumbnail.
    title_tokens = _meaningful_tokens(title)
    for node in nodes:
        if "videoobject" not in _node_types(node):
            continue
        from .media_provenance_2414 import same_page, same_headline
        refs=list(_node_url_candidates(node.get("mainEntityOfPage")))
        if not refs or not all(same_page(base_url,urljoin(base_url,v)) for v in refs):continue
        if not same_headline(title,node.get("name") or node.get("headline") or ""):continue
        video, poster = _video_object_values(node, base_url)
        if video or poster:
            return video, poster
    return "", ""

def _parse_scope(html: str, base_url: str, *, include_main: bool) -> _ArticleHTMLParser:
    parser = _ArticleHTMLParser(base_url, include_main=include_main)
    parser.feed(html)
    parser.close()
    parser._finish_text_capture()
    parser._finish_figure()
    return parser


def extract_article_content(html: str, base_url: str = "") -> ExtractedArticle:
    # Prefer the semantic <article> element.  Crucially, body media is extracted
    # independently from page-level OG metadata.  RC70 could publish a stale/unrelated
    # OG image when a publisher page exposed no body image, which is worse than no media.
    from .article_scope_246 import isolate
    original_html = html
    html, scoped_246 = isolate(html, base_url)
    article_parser = _parse_scope(html, base_url, include_main=False)
    # Recover galleries whose only structural signal is a visible VIEW GALLERY
    # control. These candidates are still subjected to normal hard-noise and binary
    # validation later; this step merely prevents the source gallery from vanishing.
    if article_parser.explicit_gallery_signal and article_parser.explicit_gallery_candidates:
        existing_urls = {str(block.get("url") or "") for block in article_parser.blocks if block.get("type") == "media"}
        for candidate in article_parser.explicit_gallery_candidates:
            url = str(candidate.get("url") or "")
            if not url or url in existing_urls:
                continue
            article_parser.blocks.append({"type": "media", **candidate, "caption": "", "gallery": True})
            existing_urls.add(url)

    article_blocks, article_media = _normalize_layout(article_parser.blocks, "", "")
    article_text = _clean_text("\n".join(
        str(block.get("text") or "") for block in article_blocks if block.get("type") == "text"
    ))

    parser = article_parser
    blocks = article_blocks
    media = article_media
    text = article_text
    if not article_parser.article_seen or len(article_text) < 50:
        main_parser = _parse_scope(html, base_url, include_main=True)
        if main_parser.explicit_gallery_signal and main_parser.explicit_gallery_candidates:
            existing_urls = {str(block.get("url") or "") for block in main_parser.blocks if block.get("type") == "media"}
            for candidate in main_parser.explicit_gallery_candidates:
                url = str(candidate.get("url") or "")
                if not url or url in existing_urls:
                    continue
                main_parser.blocks.append({"type": "media", **candidate, "caption": "", "gallery": True})
                existing_urls.add(url)
        main_blocks, main_media = _normalize_layout(main_parser.blocks, "", "")
        main_text = _clean_text("\n".join(
            str(block.get("text") or "") for block in main_blocks if block.get("type") == "text"
        ))
        if len(main_text) >= max(50, len(article_text)):
            parser, blocks, media, text = main_parser, main_blocks, main_media, main_text

    if not text:
        text = _clean_text("".join(parser.all_chunks))

    title = " ".join(parser.title_chunks or article_parser.title_chunks).strip()

    # 2.3.85: observed designboom/ZME page cards masqueraded as body.
    # Trust only a complete Article.articleBody bound to the exact page URL;
    # never select a recommended article or synthesize missing text.
    from urllib.parse import urlsplit
    host=(urlsplit(base_url).hostname or '').lower()
    if host in {'designboom.com','www.designboom.com','zmescience.com','www.zmescience.com'}:
        bodies=set()
        for node in _jsonld_nodes(html):
            if not (_node_types(node)&_ARTICLE_TYPES): continue
            if not any(_same_article_url(base_url,urljoin(base_url,u)) for k in ('url','mainEntityOfPage','@id') for u in _node_url_candidates(node.get(k))): continue
            headline=str(node.get('headline') or node.get('name') or '')
            if title and headline and len(_meaningful_tokens(title)&_meaningful_tokens(headline)) < min(2,len(_meaningful_tokens(headline))): continue
            body=node.get('articleBody')
            if isinstance(body,str):
                body=_clean_text(body)
                if len(body)>=250 and len(re.findall(r'[.!?](?:\s|$)',body))>=2:
                    bodies.add(body)
        if len(bodies)==1:
            text=next(iter(bodies))
        elif len(re.findall(r'[.!?](?:\s|$)',text))<2:
            text=''  # retain RSS body instead of replacing with page cards

    if host in {'designboom.com','www.designboom.com','zmescience.com','www.zmescience.com'}:
        from .v2.source_integrity import headline_only_cards_2386
        if headline_only_cards_2386({'url':base_url,'title':title,'raw_text':text}):
            text = ''

    # RC112: recover complete schema.org Article.image lists. Many campaign/design
    # publishers render a browser gallery from JSON/JS while the semantic HTML shows
    # only the hero. If the schema node is tied to this article, keep the full set.
    jsonld_images=_jsonld_article_image_candidates(html,base_url,title,limit=24)
    # 2.2.3: assets the page itself declares as THIS article's image. Used later as
    # evidence only together with a lead-position body block (see media_pipeline).
    declared_page_images=[decode_media(value)[1] for value in jsonld_images]
    if jsonld_images:
        existing=set(media)
        # 2.2.3: schema.org Article.image commonly lists ONE photo in several aspect
        # ratios (16:9, 4:3, 1:1). Renditions of one asset are not a gallery; only
        # distinct uploaded assets are. The first listed rendition is kept.
        existing_assets={canonical_asset_key(decode_media(value)[1]) for value in media}
        unique_assets=[]
        seen_assets=set()
        for encoded in jsonld_images:
            asset=canonical_asset_key(decode_media(encoded)[1])
            if asset in seen_assets:
                continue
            seen_assets.add(asset)
            unique_assets.append((asset, encoded))
        gallery_flag=len(unique_assets)>1
        jsonld_images=[encoded for asset, encoded in unique_assets if asset not in existing_assets]
        next_index=max([int(block.get("index") or 0) for block in blocks if block.get("type")=="media"] or [0])
        for encoded in jsonld_images:
            if encoded in existing:
                continue
            try:
                kind,url=encoded.split("|",1)
            except ValueError:
                kind,url="image",encoded
            next_index+=1
            blocks.append({
                "type":"media","index":next_index,"kind":kind,"url":url,
                "caption":"","alt":"","position":0.05,"width":0,"height":0,
                "context":"schema article gallery","gallery":gallery_flag,
                "schema_verified": True,
            })
            media.append(encoded)
            existing.add(encoded)

    # Recover JS-rendered publisher video + thumbnail from schema.org VideoObject.
    # Schema VideoObject is already bound to the current article. Raw page-level
    # og:video/twitter:player is *not* trusted until it passes article identity binding.
    jsonld_video, jsonld_video_poster = _jsonld_video_media_candidates(html, base_url, title)
    raw_page_video = parser.featured_video
    safe_page_video = _safe_page_video(
        raw_page_video,
        title=title,
        base_url=base_url,
        meta_title=parser.featured_title,
        meta_url=parser.featured_url,
        poster=parser.featured_video_poster,
        poster_alt=parser.featured_alt,
    )
    if jsonld_video:
        parser.featured_video = jsonld_video
        if parser.featured_video not in media:
            media.insert(0, parser.featured_video)
        video_provenance = "jsonld_video"
    elif safe_page_video:
        parser.featured_video = safe_page_video
        if parser.featured_video not in media:
            media.insert(0, parser.featured_video)
        video_provenance = "bound_page_video"
    else:
        parser.featured_video = ""
        video_provenance = "rejected_unbound_page_video" if raw_page_video else "none"
    if not parser.featured_video_poster and jsonld_video_poster:
        parser.featured_video_poster = jsonld_video_poster

    # Media trust order:
    #   1. media structurally inside <article>/<main>,
    #   2. schema.org Article.image tied to this article,
    #   3. a poster/thumbnail tied to this article's VideoObject/player,
    #   4. OG/Twitter image only with asset-level evidence that it belongs here.
    # Foreign/stale page cards fail closed instead of becoming Telegram artwork.
    jsonld_featured = _jsonld_article_image_candidate(html, base_url, title)
    selected_featured = ""
    # Iframe embeds are useful evidence/video links but are not uploadable Telegram
    # media. Treat an iframe-only story as still needing a verified image/poster.
    publishable_media = [item for item in media if not str(item).startswith("iframe|")]
    provenance = "body" if publishable_media else "none"
    if not publishable_media and jsonld_featured:
        selected_featured = jsonld_featured
        media.insert(0, jsonld_featured)
        provenance = "jsonld_article_image"
    elif not publishable_media:
        video_poster = parser.featured_video_poster
        if not video_poster and parser.twitter_card == "player" and parser.featured_video and parser.featured_media:
            # Twitter player cards define twitter:image as the player's own poster.
            video_poster = parser.featured_media
        if video_poster:
            selected_featured = video_poster
            media.insert(0, video_poster)
            provenance = "verified_video_poster"
        else:
            # RC113: recover a lead image that lives outside <article>/<main> when
            # the asset itself is strongly tied to the article title/URL or an
            # explicit hero/featured wrapper. This covers publishers such as
            # FastCompany without accepting arbitrary recommendation images.
            selected_featured = _page_hero_candidate(parser.page_image_candidates, title, base_url)
            if selected_featured:
                media.insert(0, selected_featured)
                provenance = "page_hero"
            else:
                selected_featured = _safe_og_featured(
                    parser.featured_media, parser.featured_alt, title,
                    meta_title=parser.featured_title, meta_url=parser.featured_url,
                    meta_type=parser.featured_type, base_url=base_url,
                )
                if selected_featured:
                    media.insert(0, selected_featured)
                    provenance = "verified_og"
                elif parser.featured_media:
                    provenance = "rejected_foreign"

    # Bind article-scoped embed blocks to canonical watch links without relying
    # on uploadable-media extraction or selecting unrelated page recommendations.
    from .video_links import scoped_video_links
    video_links = scoped_video_links({"blocks": blocks})
    if not video_links and not parser.featured_video:
        from .browser_media_249 import discover_in_html
        from .video_recovery_2381 import central_video_signal
        if central_video_signal(title,text):
            try:
                player,reason=discover_in_html(html,base_url,title)
                if player:
                    blocks.append({"type":"media","kind":"iframe","url":player,"alt":"","context":"scoped_player_candidate","caption":"","position":0.1,"index":max([int(b.get("index") or 0) for b in blocks]+[0])+1,"video_provenance":"article_iframe"})
                    video_links=[player]
            except (ImportError,ValueError,RecursionError):pass
    if parser.featured_video:
        try:
            featured_kind, featured_url = parser.featured_video.split("|", 1)
        except ValueError:
            featured_kind, featured_url = "", ""
        if featured_kind == "iframe":
            from .video_links import canonical_video_url
            featured_watch = canonical_video_url(featured_url)
            if featured_watch and featured_watch not in video_links:
                video_links.insert(0, featured_watch)

    from .media_provenance_2414 import page_receipt, KEY
    proof = page_receipt(original_html,base_url,title)
    layout_json = json.dumps({
        KEY: [proof],
        "version": 9,
        "dom_scope_246": scoped_246,
        "video_links": video_links[:10],
        "video_embed_count": len(video_links),
        "featured": selected_featured,
        "featured_video": parser.featured_video,
        "page_image_assets": sorted({
            canonical_asset_key(url) for url in [parser.featured_media, *declared_page_images] if url
        })[:12],
        "featured_meta": {
            "alt": parser.featured_alt,
            "provenance": provenance,
            "page_title": parser.featured_title,
            "page_url": parser.featured_url,
        },
        "media_diagnostics": {
            "page_image_candidates": len(parser.page_image_candidates),
            "explicit_gallery_signal": bool(parser.explicit_gallery_signal),
            "explicit_gallery_candidates": len(parser.explicit_gallery_candidates),
            "jsonld_images": len(jsonld_images),
            "body_media": len([item for item in article_media if not str(item).startswith("iframe|")]),
            "selected_provenance": provenance,
            "video_provenance": video_provenance,
            "raw_page_video_present": bool(raw_page_video),
            "featured_video_accepted": bool(parser.featured_video),
        },
        "blocks": blocks,
    }, ensure_ascii=False, separators=(",", ":"))
    return ExtractedArticle(title[:500], text[:120_000], list(dict.fromkeys(media))[:24], layout_json)


def extract_article(html: str) -> tuple[str, str]:
    result = extract_article_content(html)
    return result.title, result.text
