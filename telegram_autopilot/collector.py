from __future__ import annotations

import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from .article_extractor import editorial_media_candidate, extract_article_content
from .v2.page_publication_date_262 import published_date_from_article_html
from .models import CollectedArticle, Source
from .media import encode_media
from .network import NetworkError, fetch_url
from .source_readers import read_with_jina


class CollectorError(RuntimeError):
    pass

_SOURCE_REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/142.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "application/rss+xml, application/atom+xml, application/xml;q=0.9, "
        "text/xml;q=0.9, text/html;q=0.8, application/xhtml+xml;q=0.8, */*;q=0.5"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


def _source_fetch(url: str, **kwargs):
    """Fetch a public editorial source with normal browser-like request headers.

    A number of otherwise public RSS/news endpoints reject bare library user
    agents with HTTP 403. Keep this behavior scoped to source collection so API
    calls to Telegram and AI providers retain their own headers.
    """
    supplied = dict(kwargs.pop("headers", {}) or {})
    headers = dict(_SOURCE_REQUEST_HEADERS)
    headers.update(supplied)
    try:
        return fetch_url(url, headers=headers, **kwargs)
    except NetworkError as exc:
        # Some CDNs are stricter on the first anonymous request. A second normal
        # document-navigation profile is harmless for public GET sources and
        # fixes feeds that gate on browser navigation headers.
        if "HTTP 403" not in str(exc):
            raise
        retry_headers = dict(headers)
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname:
            retry_headers.update({
                "Referer": f"{parts.scheme}://{parts.hostname}/",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-User": "?1",
            })
        return fetch_url(url, headers=retry_headers, **kwargs)


def _network_error_for_source(exc: NetworkError) -> CollectorError:
    text = str(exc)
    if "HTTP 403" in text:
        return CollectorError(
            "Сервер джерела відхилив автоматичний запит (HTTP 403). "
            "Адреса може бути правильною, але сайт блокує автоматичне читання."
        )
    return CollectorError(text)


@dataclass(frozen=True, slots=True)
class SourceDetection:
    kind: str
    url: str
    suggested_name: str


def _telegram_username(value: str) -> str:
    raw = (value or "").strip()
    if raw.startswith("@"):
        candidate = raw[1:]
    else:
        if "://" not in raw:
            raw = "https://" + raw
        try:
            parts = urlsplit(raw)
        except ValueError:
            return ""
        host = (parts.hostname or "").casefold().rstrip(".")
        if host not in {"t.me", "www.t.me", "telegram.me", "www.telegram.me", "telegram.dog", "www.telegram.dog"}:
            return ""
        segments = [segment for segment in parts.path.split("/") if segment]
        if segments and segments[0].casefold() == "s":
            segments = segments[1:]
        if not segments:
            return ""
        candidate = segments[0]
    candidate = candidate.strip().lstrip("@").rstrip("/")
    if candidate.startswith("+") or candidate.casefold() == "joinchat":
        raise CollectorError("Підтримуються лише публічні Telegram-канали з адресою t.me/username.")
    if not re.fullmatch(r"[A-Za-z0-9_]{5,64}", candidate):
        return ""
    return candidate


def normalize_source_url(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise CollectorError("Вставте адресу джерела.")
    username = _telegram_username(raw)
    if username:
        return f"https://t.me/{username}"
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise CollectorError("Адреса джерела має неправильний формат.") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise CollectorError("Потрібна HTTP/HTTPS адреса або публічний Telegram-канал.")
    if parts.username or parts.password:
        raise CollectorError("Адреса джерела не повинна містити логін або пароль.")
    host = parts.hostname.lower().rstrip(".")
    netloc = host
    if parts.port and parts.port not in {80, 443}:
        raise CollectorError("Підтримуються лише стандартні HTTP/HTTPS порти.")
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower(), netloc, path, parts.query, ""))


class _FeedDiscoveryParser(HTMLParser):
    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base
        self.feeds: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() != "link":
            return
        values = {str(k).casefold(): str(v or "") for k, v in attrs}
        rel = {token.casefold() for token in values.get("rel", "").split()}
        media_type = values.get("type", "").casefold()
        href = values.get("href", "")
        if "alternate" not in rel or not href:
            return
        if media_type not in {"application/rss+xml", "application/atom+xml", "application/feed+json", "text/xml", "application/xml"}:
            return
        resolved = urljoin(self.base, href)
        if resolved.startswith(("http://", "https://")) and resolved not in self.feeds:
            self.feeds.append(resolved)


def _suggested_name(url: str, kind: str) -> str:
    if kind == "telegram":
        username = _telegram_username(url)
        return "@" + username if username else "Telegram"
    host = (urlsplit(url).hostname or "Джерело").removeprefix("www.")
    return host


def _looks_like_feed(body: bytes, content_type: str) -> bool:
    if content_type in {"application/rss+xml", "application/atom+xml", "application/xml", "text/xml"}:
        return True
    sample = body[:2048].lstrip().lower()
    return sample.startswith(b"<?xml") or b"<rss" in sample or b"<feed" in sample


def detect_source(value: str) -> SourceDetection:
    """Resolve a pasted address into Telegram, RSS/Atom, or a normal web page.

    A normal site that advertises an RSS/Atom feed is automatically upgraded to
    that feed. This keeps setup URL-only and avoids a pointless source-type picker.
    """
    normalized = normalize_source_url(value)
    username = _telegram_username(normalized)
    if username:
        return SourceDetection("telegram", f"https://t.me/{username}", "@" + username)
    try:
        response = _source_fetch(normalized, max_bytes=8 * 1024 * 1024, timeout=35)
    except NetworkError as exc:
        raise _network_error_for_source(exc) from exc
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
    if _looks_like_feed(response.body, content_type):
        try:
            items = parse_rss(response.body)
        except CollectorError:
            items = []
        if items:
            return SourceDetection("rss", response.final_url, _suggested_name(response.final_url, "rss"))
    if content_type not in {"text/html", "application/xhtml+xml", ""}:
        raise CollectorError(f"Не вдалося визначити джерело: сервер повернув {content_type}.")
    html = response.body.decode("utf-8", errors="replace")
    feed_parser = _FeedDiscoveryParser(response.final_url)
    feed_parser.feed(html)
    for candidate in feed_parser.feeds[:4]:
        try:
            feed_response = _source_fetch(candidate, max_bytes=8 * 1024 * 1024, timeout=25)
            if parse_rss(feed_response.body):
                return SourceDetection("rss", feed_response.final_url, _suggested_name(response.final_url, "rss"))
        except Exception:
            continue
    return SourceDetection("page", response.final_url, _suggested_name(response.final_url, "page"))


class _TextAndImageParser(HTMLParser):
    def __init__(self, base: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.base = base
        self.parts: list[str] = []
        self.images: list[str] = []
        self.video_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        values = {str(k).lower(): str(v or "") for k, v in attrs}
        if tag in {"br", "p", "div", "li", "blockquote"}:
            self.parts.append("\n")
        if tag == "img":
            value = values.get("data-src") or values.get("data-lazy-src") or values.get("src") or ""
            try:
                width = int(float(values.get("width") or "0"))
                height = int(float(values.get("height") or "0"))
            except ValueError:
                width = height = 0
            url = editorial_media_candidate(
                self.base, value, alt=values.get("alt", ""),
                context=" ".join((values.get("class", ""), values.get("id", ""), values.get("title", ""))),
                width=width, height=height,
            )
            if url:
                encoded = encode_media("image", url)
                if encoded not in self.images:
                    self.images.append(encoded[:3020])
        elif tag == "video":
            self.video_depth += 1
            value = values.get("src") or ""
            if value:
                url = urljoin(self.base, value)
                encoded = encode_media("video", url)
                if url.startswith(("http://", "https://")) and encoded not in self.images:
                    self.images.append(encoded[:3020])
        elif tag == "source" and self.video_depth:
            value = values.get("src") or ""
            if value:
                url = urljoin(self.base, value)
                encoded = encode_media("video", url)
                if url.startswith(("http://", "https://")) and encoded not in self.images:
                    self.images.append(encoded[:3020])
        elif tag == "iframe":
            value = values.get("src") or ""
            low = value.casefold()
            if value and any(host in low for host in ("youtube.com", "youtu.be", "vimeo.com", "player.vimeo.com")):
                url = urljoin(self.base, value)
                encoded = encode_media("iframe", url)
                if url.startswith(("http://", "https://")) and encoded not in self.images:
                    self.images.append(encoded[:3020])

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "video" and self.video_depth:
            self.video_depth -= 1

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def text(self) -> str:
        return "\n".join(line.strip() for line in "".join(self.parts).splitlines() if line.strip())


def _strip_html(value: str, base: str = "") -> tuple[str, list[str]]:
    parser = _TextAndImageParser(base)
    parser.feed(value or "")
    return parser.text(), parser.images


def _first_text(element: ET.Element, names: set[str]) -> str:
    for child in element.iter():
        local = child.tag.rsplit("}", 1)[-1].lower()
        if local in names and child.text:
            return child.text.strip()
    return ""


def _rss_media(node: ET.Element, base: str) -> list[str]:
    result: list[str] = []
    for child in node.iter():
        local = child.tag.rsplit("}", 1)[-1].lower()
        attrs = {str(k).rsplit("}", 1)[-1].lower(): str(v) for k, v in child.attrib.items()}
        url = ""
        kind = "image"
        media_type = str(attrs.get("type", "")).casefold()
        if local in {"content", "thumbnail"}:
            url = attrs.get("url", "")
            if media_type.startswith("video/"):
                kind = "video"
        elif local == "enclosure" and (media_type.startswith("image/") or media_type.startswith("video/")):
            url = attrs.get("url", "")
            kind = "video" if media_type.startswith("video/") else "image"
        if url:
            resolved = urljoin(base, url)
            encoded = encode_media(kind, resolved)
            if resolved.startswith(("http://", "https://")) and encoded not in result:
                result.append(encoded[:3020])
    return result


def parse_rss(xml_bytes: bytes) -> list[CollectedArticle]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise CollectorError("RSS/Atom XML має неправильний формат.") from exc
    items: list[CollectedArticle] = []
    candidates = [n for n in root.iter() if n.tag.rsplit("}", 1)[-1].lower() in {"item", "entry"}]
    for node in candidates[:60]:
        title = _first_text(node, {"title"})
        link = _first_text(node, {"link"})
        if not link:
            for child in node:
                if child.tag.rsplit("}", 1)[-1].lower() == "link" and child.attrib.get("href"):
                    link = child.attrib["href"]
                    break
        guid = _first_text(node, {"guid", "id"}) or link or title
        description = _first_text(node, {"encoded", "content", "description", "summary"})
        published = _first_text(node, {"pubdate", "published", "updated", "date"}) or None
        text, embedded = _strip_html(description, link)
        media: list[str] = []
        for url in _rss_media(node, link) + embedded:
            if url not in media:
                media.append(url)
        if not guid or not (title or text):
            continue
        item = CollectedArticle(guid[:1000], title or text[:180] or "Без заголовка", link, text, published, media[:24])
        from .video_recovery_2381 import rss_video_blocks
        video_blocks = rss_video_blocks(node, link)
        from .media_provenance_2414 import feed_receipt, KEY
        item.article_layout_json = json.dumps({"blocks":video_blocks,KEY:[feed_receipt(node,link,item.title)]},ensure_ascii=False)
        items.append(item)
    return items


def _article_title_identity(left: str, right: str) -> bool:
    """Reject enrichment from a different story, not merely weakly matching site terms."""
    import re
    def terms(value: str) -> set[str]:
        return {w for w in re.findall(r"(?u)[^\W_]{4,}", (value or "").casefold())
                if w not in {"with", "from", "that", "this", "about", "what", "their", "news",
                             "campaign", "campaigns", "advertising", "official", "story", "more"}}
    a, c = terms(left), terms(right)
    if not a or not c:
        return True  # Missing title isn't evidence of a mismatch.
    shared = a & c
    return bool(len(shared) >= 2 or (len(shared) >= 1 and min(len(a), len(c)) <= 2))


def _enrich_article(item: CollectedArticle, *, timeout: float = 12.0, reader_fallback_enabled: bool = False) -> CollectedArticle:
    if not item.url:
        return item
    try:
        response = _source_fetch(
            item.url,
            max_bytes=6 * 1024 * 1024,
            allowed_content_types={"text/html", "application/xhtml+xml"},
            timeout=max(5.0, min(20.0, float(timeout))),
        )
        html = response.body.decode("utf-8", errors="replace")
        extracted = extract_article_content(html, item.url)
        if extracted.title and item.title and not _article_title_identity(item.title, extracted.title):
            # A real HTTP 200 may be a neighboring news page or malformed feed URL.
            # Keep evidence of the failure so the publisher can fail closed.
            item.article_layout_json = json.dumps({
                "article_identity": {
                    "status": "MISMATCH", "rss_title": item.title[:250],
                    "page_title": extracted.title[:250], "original_url": item.url,
                }
            }, ensure_ascii=False)
            item.media_urls = []
            return item

        # v2.2.62: only the EXACT hydrated article may supply publication
        # metadata; a missing/ambiguous date remains a strict source-date veto.
        if not item.published_at:
            page_date = published_date_from_article_html(html, item.url)
            if page_date:
                item.published_at = page_date
        if len(extracted.text) > len(item.raw_text):
            item.raw_text = extracted.text
        if extracted.layout_json:
            from .video_recovery_2381 import merge_rss_video_layout
            from .media_provenance_2414 import KEY, same_page, same_headline, page_receipt
            previous=json.loads(item.article_layout_json or "{}")
            enriched=json.loads(merge_rss_video_layout(extracted.layout_json,item.article_layout_json))
            # The media proof is invalid if an HTTP redirect reached another story.
            if not same_page(item.url,getattr(response,"final_url",None)):enriched.pop(KEY,None)
            else:
                records=list(enriched.get(KEY) or [])
                # The stored headline is often the RSS headline, while the HTML
                # title includes the publisher suffix. Re-read the ORIGINAL HTML
                # with the stored headline, never relabel an existing receipt.
                if item.title and item.title != "Без заголовка" and not any(
                    isinstance(r,dict) and r.get("assets") and same_headline(item.title,r.get("headline")) for r in records
                ):
                    records=[page_receipt(html,item.url,item.title)]
                enriched[KEY]=records[:2]+list(previous.get(KEY) or [])[:1]
            item.article_layout_json=json.dumps(enriched,ensure_ascii=False,separators=(",",":"))
        if (not item.title or item.title == "Без заголовка") and extracted.title:
            item.title = extracted.title
        # Once the actual article page is available, trust its structurally filtered
        # editorial media over images embedded in RSS descriptions, which often
        # contain ad creatives or newsletter banners. RSS media remains a fallback
        # only when the article page exposes no usable editorial media.
        preferred_media = extracted.media_urls if extracted.media_urls else item.media_urls
        item.media_urls = list(dict.fromkeys(preferred_media))[:24]
    except Exception:
        pass
    # Only the operator-enabled original article URL may be relayed to Jina.
    # Never replace verified native extraction or media with third-party text.
    if reader_fallback_enabled and len(str(item.raw_text or "").strip()) < 250:
        try:
            fallback = read_with_jina(item.url, enabled=True, timeout=timeout)
            if fallback is not None and len(fallback.text) > len(str(item.raw_text or "")):
                item.raw_text = fallback.text
                # Provenance is recorded for diagnostics without changing source URL.
                try:
                    layout = json.loads(str(item.article_layout_json or "{}"))
                    if not isinstance(layout, dict):
                        layout = {}
                except (ValueError, TypeError):
                    layout = {}
                layout["source_reader"] = {
                    "mode": "jina_fallback",
                    "original_url": item.url,
                    "external_reader": True,
                }
                item.article_layout_json = json.dumps(layout, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            # A failed optional reader must never turn a valid RSS/news item
            # into an error or delay other sources beyond their own timeout.
            pass
    return item


def hydrate_article_page(url: str, title: str = "", raw_text: str = "", media_urls: list[str] | None = None) -> CollectedArticle:
    """Re-fetch an article and attach RC7 structured article layout.

    This makes copied RC6 Data compatible without asking the user to rebuild sources.
    """
    return _enrich_article(CollectedArticle(
        external_id=url or title or "hydrate",
        title=title or "Без заголовка",
        url=url,
        raw_text=raw_text,
        published_at=None,
        media_urls=list(media_urls or []),
    ))


class _LinkParser(HTMLParser):
    # Void HTML tags never add an element level. Previously each image / br
    # incremented _depth but had no closing tag, so the enclosing <a> never
    # matched its closing depth. Image-heavy campaign sites yielded EMPTY.
    _VOID_TAGS = frozenset({
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    })

    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links: list[tuple[str, str]] = []
        self._href = ""
        self._text: list[str] = []
        self._depth = 0
        self._a_depth: int | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag not in self._VOID_TAGS:
            self._depth += 1
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href:
                self._href = urljoin(self.base, href)
                self._text = []
                self._a_depth = self._depth

    def handle_data(self, data: str) -> None:
        if self._a_depth is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._a_depth == self._depth and tag == "a":
            text = " ".join("".join(self._text).split())
            if text and self._href.startswith(("http://", "https://")):
                self.links.append((self._href, text))
            self._href = ""; self._text = []; self._a_depth = None
        if tag not in self._VOID_TAGS:
            self._depth = max(0, self._depth - 1)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in self._VOID_TAGS:
            self.handle_endtag(tag)


class _TelegramChannelParser(HTMLParser):
    _VOID_TAGS={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
    _NON_CONTENT={"tgme_widget_message_user_photo","tgme_widget_message_author_photo","tgme_widget_message_reaction","tgme_widget_message_link_preview","link_preview_image","emoji","reaction","avatar","user_photo","author_photo"}
    _VIDEO_THUMB={"tgme_widget_message_video_thumb","video_thumb","video_poster"}

    def __init__(self, username: str) -> None:
        super().__init__(convert_charrefs=True)
        self.username=username; self.stack=[]; self.message_depth=None; self.text_depth=None
        self.current=None; self.items=[]

    @staticmethod
    def _classes(attrs: dict[str,str]) -> set[str]: return {item for item in attrs.get("class","").split() if item}
    def _all_classes(self,current:set[str]) -> set[str]:
        out=set(current)
        for _,classes in self.stack: out.update(classes)
        return out
    @staticmethod
    def _has(classes:set[str], markers:set[str]) -> bool:
        folded={str(c).casefold() for c in classes}; return any(m in c for c in folded for m in markers)
    def _add(self,kind:str,url:str,classes:set[str]) -> None:
        if self.current is None or self._has(classes,self._NON_CONTENT): return
        if kind=="image" and self._has(classes,self._VIDEO_THUMB): return
        media=self.current["media"]; assert isinstance(media,list)
        encoded=encode_media(kind,url)
        if encoded not in media: media.append(encoded[:3020])
    def _start(self,tag,attrs,self_closing=False):
        values={str(k).casefold():str(v or "") for k,v in attrs}; classes=self._classes(values); tag=tag.casefold(); depth=len(self.stack)+1
        if tag=="div" and "tgme_widget_message" in classes and values.get("data-post"):
            self._finish_current(); self.current={"post":values["data-post"],"text":[],"published":None,"media":[]}; self.message_depth=depth
        if self.current is not None:
            if "tgme_widget_message_text" in classes: self.text_depth=depth
            if tag=="time" and values.get("datetime"): self.current["published"]=values["datetime"]
            all_classes=self._all_classes(classes)
            if tag=="img" and values.get("src"): self._add("image",values["src"],all_classes)
            if tag in {"video","source"} and values.get("src"): self._add("video",values["src"],all_classes)
            style=values.get("style","")
            if style:
                m=re.search(r"background-image\s*:\s*url\(['\"]?([^'\")]+)",style,flags=re.I)
                if m: self._add("image",m.group(1),all_classes)
        if not self_closing and tag not in self._VOID_TAGS: self.stack.append((tag,classes))
    def handle_starttag(self,tag,attrs): self._start(tag,attrs,False)
    def handle_startendtag(self,tag,attrs): self._start(tag,attrs,True)
    def handle_data(self,data):
        if self.current is not None and self.text_depth is not None and len(self.stack)>=self.text_depth:
            text=self.current["text"]; assert isinstance(text,list); text.append(data)
    def handle_endtag(self,tag):
        tag=tag.casefold(); depth=len(self.stack)
        if self.current is not None and self.text_depth==depth: self.text_depth=None
        if self.current is not None and self.message_depth==depth and tag=="div": self._finish_current()
        for idx in range(len(self.stack)-1,-1,-1):
            if self.stack[idx][0]==tag: del self.stack[idx:]; break
    def close(self): super().close(); self._finish_current(); self.stack.clear()
    def _finish_current(self):
        if not self.current:return
        post=str(self.current.get("post") or "").strip(); tp=self.current.get("text"); text=" ".join("".join(tp if isinstance(tp,list) else []).split()); media=self.current.get("media"); ml=list(media) if isinstance(media,list) else []
        if post and text:
            url="https://t.me/"+post; title=text[:220]+("…" if len(text)>220 else "")
            self.items.append(CollectedArticle(post[:1000],title,url,text,str(self.current.get("published") or "") or None,ml[:24]))
        self.current=None; self.message_depth=None; self.text_depth=None

def _collect_telegram(source: Source) -> list[CollectedArticle]:
    username = _telegram_username(source.url)
    if not username:
        raise CollectorError("Telegram-джерело має містити публічну адресу t.me/username.")
    response = _source_fetch(
        f"https://t.me/s/{username}",
        max_bytes=8 * 1024 * 1024,
        allowed_content_types={"text/html", "application/xhtml+xml"},
        timeout=35,
    )
    parser = _TelegramChannelParser(username)
    parser.feed(response.body.decode("utf-8", errors="replace"))
    parser.close()
    if not parser.items:
        raise CollectorError("Не вдалося прочитати публікації Telegram-каналу. Перевірте, що канал публічний.")
    return parser.items[-40:]


def _common_feed_candidates(url: str) -> list[str]:
    parts = urlsplit(str(url or ""))
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return []
    origin = f"{parts.scheme}://{parts.hostname}"
    return [origin + path for path in ("/feed/", "/feed", "/rss", "/rss.xml")]


def _collect_common_feed_fallback(source: Source, *, rss_enrich_eligible=None) -> list[CollectedArticle]:
    """Recover page sources whose front page rate-limits bots but public RSS still works."""
    for candidate in _common_feed_candidates(source.url):
        try:
            response = _source_fetch(
                candidate, max_bytes=8 * 1024 * 1024,
                allowed_content_types={"application/rss+xml", "application/atom+xml", "application/xml", "text/xml", "text/plain"},
                timeout=20,
            )
            items = parse_rss(response.body)
            if not items:
                continue
            deadline = time.monotonic() + 70.0
            reader_enabled = bool(getattr(source, "reader_fallback_enabled", False))
            eligible_items = [item for item in items if rss_enrich_eligible is None or rss_enrich_eligible(item)]
            for index, item in enumerate(eligible_items[:4] if reader_enabled else eligible_items[:6]):
                if time.monotonic() >= deadline:
                    break
                _enrich_article(item, timeout=8.0 if reader_enabled else 12.0, reader_fallback_enabled=reader_enabled and index < 2 and time.monotonic() < deadline - 20.0)
            return items[:40]
        except Exception:
            continue
    return []


_PAGE_NAV_WORDS = {"about","advertise","careers","contact","events","home","login","newsletter","podcast","privacy","search","shop","subscribe","terms","topics","videos"}
_PAGE_BAD_SEGMENTS = {"about","author","authors","category","contact","events","page","privacy","search","tag","tags","topics"}

def _article_link_score(url: str, text: str) -> int:
    try:
        parts = urlsplit(str(url or ""))
    except Exception:
        return -100
    path = str(parts.path or "").strip("/")
    if not path:
        return -100
    segments = [s for s in path.split("/") if s]
    low_text = " ".join(str(text or "").casefold().split())
    low_segments = [s.casefold() for s in segments]
    score = 0
    if low_text in _PAGE_NAV_WORDS or any(low_text.startswith(x + " ") for x in _PAGE_NAV_WORDS): score -= 8
    if any(seg in _PAGE_BAD_SEGMENTS for seg in low_segments[:2]): score -= 7
    if len(segments) >= 2: score += 2
    if len(segments) >= 3: score += 2
    slug = segments[-1]
    if len(slug) >= 20: score += 2
    if len(slug) >= 35: score += 2
    if "-" in slug or "_" in slug: score += 1
    if re.search(r"/(?:19|20)\d{2}/(?:0?[1-9]|1[0-2])(?:/|$)", "/" + path + "/"): score += 5
    elif re.search(r"/(?:19|20)\d{2}(?:/|$)", "/" + path + "/"): score += 3
    if 24 <= len(str(text or "").strip()) <= 220: score += 2
    if len(segments) == 1 and len(slug) < 16: score -= 3
    return score

def collect_source(source: Source, *, page_prefer_feed: bool=False, page_candidate_scan_limit: int=24, page_fetch_limit: int=8, rss_enrich_eligible=None, page_url_eligible=None) -> list[CollectedArticle]:
    try:
        if source.kind == "telegram":
            return _collect_telegram(source)
        if source.kind == "rss":
            response = _source_fetch(
                source.url,
                max_bytes=8 * 1024 * 1024,
                allowed_content_types={"application/rss+xml", "application/atom+xml", "application/xml", "text/xml", "text/plain"},
                timeout=20,
            )
            items = parse_rss(response.body)
            deadline = time.monotonic() + 70.0
            eligible_items = [item for item in items if rss_enrich_eligible is None or rss_enrich_eligible(item)]
            for item in eligible_items[:6]:
                if time.monotonic() >= deadline:
                    break
                _enrich_article(item, timeout=12.0)
            return items[:40]
        if source.kind == "page":
            if bool(page_prefer_feed):
                fallback = _collect_common_feed_fallback(source, rss_enrich_eligible=rss_enrich_eligible)
                if fallback:
                    return fallback
            try:
                response = _source_fetch(
                    source.url, max_bytes=5 * 1024 * 1024,
                    allowed_content_types={"text/html", "application/xhtml+xml"}, timeout=20,
                )
            except NetworkError as exc:
                if "HTTP 429" in str(exc) or "HTTP 403" in str(exc):
                    fallback = _collect_common_feed_fallback(source, rss_enrich_eligible=rss_enrich_eligible)
                    if fallback:
                        return fallback
                raise
            html = response.body.decode("utf-8", errors="replace")
            parser = _LinkParser(source.url); parser.feed(html)
            base_host = (urlsplit(source.url).hostname or "").lower()
            unique: dict[str, tuple[int,int,str,str]] = {}
            for order, (url, text) in enumerate(parser.links):
                parts = urlsplit(url)
                if (parts.hostname or "").lower() != base_host or len(text) < 18:
                    continue
                key = urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))
                score = _article_link_score(url, text)
                prior = unique.get(key)
                if prior is None or score > prior[0]:
                    unique[key] = (score, order, url, text)
            scan_limit = max(8, min(120, int(page_candidate_scan_limit or 24)))
            reader_enabled = bool(getattr(source, "reader_fallback_enabled", False))
            # Explicitly recovered high-cost publishers may request two
            # bounded hydrations; all existing defaults/configs >=4 unchanged.
            fetch_limit = max(2, min(40, int(page_fetch_limit or 8)))
            if reader_enabled:
                fetch_limit = min(fetch_limit, 2)
            ranked = sorted(unique.values(), key=lambda row: (-row[0], row[1]))
            if page_url_eligible is None:
                candidates = ranked[:scan_limit]
            else:
                # 2.2.64: previously ingested high-ranked listing links can
                # consume the whole top-N window. Scan a bounded wider set
                # of links BEFORE applying the new-article scan limit.
                # Expensive page hydration and its deadline stay unchanged.
                candidates = []
                check_limit = min(len(ranked), max(48, min(160, scan_limit * 4)))
                for entry in ranked[:check_limit]:
                    if entry[0] < -4 or not page_url_eligible(entry[2]):
                        continue
                    candidates.append(entry)
                    if len(candidates) >= scan_limit:
                        break
            result: list[CollectedArticle] = []
            deadline = time.monotonic() + 75.0
            attempted = 0
            for score, _order, url, text in candidates:
                if time.monotonic() >= deadline or attempted >= fetch_limit:
                    break
                if score < -4:
                    continue
                # Commercial PAGE only: skip network hydration of known URLs.
                # Keep iterating the source's listing for genuinely new links.
                if page_url_eligible is not None and not page_url_eligible(url):
                    continue
                attempted += 1
                item = _enrich_article(CollectedArticle(hashlib.sha256(url.encode("utf-8")).hexdigest(), text[:500], url, "", None, []), timeout=8.0 if reader_enabled else 12.0, reader_fallback_enabled=reader_enabled and attempted <= 2 and time.monotonic() < deadline - 20.0)
                if len(item.raw_text) < 250:
                    continue
                result.append(item)
                if len(result) >= fetch_limit:
                    break
            return result
    except NetworkError as exc:
        raise _network_error_for_source(exc) from exc
    raise CollectorError(f"Непідтримуваний тип джерела: {source.kind}")
