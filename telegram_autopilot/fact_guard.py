from __future__ import annotations

import json
import logging
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from dataclasses import dataclass
from sqlite3 import Row


CYRILLIC_ENTITY_GUARD_MODE = "shadow"
_CYR_CAPS_RE = re.compile(r"(?<!\w)[А-ЯІЇЄҐ]{2,7}(?!\w)")
_LOG = logging.getLogger("telegram_autopilot.fact_guard")


def _cyrillic_entity_mismatches(source: str, output: str) -> tuple[str, ...]:
    """Observe changed Cyrillic acronyms; never block publication in shadow mode."""
    originals = set(_CYR_CAPS_RE.findall(source or ""))
    generated = set(_CYR_CAPS_RE.findall(output or ""))
    return tuple(sorted(generated - originals))


class FactGuardError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FactGuardAssessment:
    checked_entities: int
    checked_claims: int


_COMMON_LATIN = {
    "AI", "API", "CPU", "GPU", "RAM", "SSD", "USB", "GPS", "NASA", "ESA", "EU", "US", "USA", "UK",
    "CEO", "CVE", "WiFi", "Wi-Fi", "HTTP", "HTTPS", "RSS", "PDF", "LLM", "VR", "AR", "OS",
    # Technical and numeral vocabulary is not itself evidence of a new model.
    "ACL", "III", "II", "IV", "XII",
    "OAuth", "DNS", "TCP", "IP", "VPN", "LAN", "WAN", "URL", "HTML", "JSON", "SQL", "SSH", "TLS",
}

# Capitalized English words at a sentence boundary are not automatically named
# entities. An older rule treated ordinary fragments such as `Bring`, `Own` and `Your` as
# hallucinated product names. Keep the entity guard focused on actual names/models
# while language QA remains responsible for accidental English prose.
_COMMON_ENGLISH = {
    "a", "an", "and", "are", "as", "at", "be", "been", "but", "by", "can", "could",
    "do", "does", "for", "from", "get", "gets", "got", "had", "has", "have", "how",
    "if", "in", "into", "is", "it", "its", "may", "more", "most", "new", "no", "not",
    "of", "on", "one", "or", "our", "out", "own", "said", "say", "says", "so", "than",
    "that", "the", "their", "them", "there", "these", "they", "this", "to", "up", "use",
    "used", "using", "was", "we", "were", "what", "when", "where", "which", "who",
    "why", "will", "with", "would", "you", "your", "bring", "brings", "make", "makes",
    # Generic title/sentence-boundary vocabulary seen in real operator QA logs.
    # Keep model/version tokens with digits (e.g. Gen5) protected.
    "semantic", "overview", "summary", "analysis", "review", "research", "report",
}

# High-risk claims are deliberately conservative. They are blocked only when the
# Ukrainian output strengthens a claim that has no matching signal in SOURCE.
_CLAIM_RULES: tuple[tuple[re.Pattern[str], tuple[str, ...], str], ...] = (
    (re.compile(
        r"\bвперше\b|\bперш(?:ий|а|е|і|ого|ому|ою)\b(?=\s+(?:у\s+світі|в\s+історії|такого|подібного|польов|серійн|комерційн|модел|пристро|систем|тест))",
        re.I,
    ),
     (" first ", "first-", "first-ever", "for the first time", "world's first", "world first", "1st ", " вперше ", " перш"),
     "твердження про «перший/вперше»"),
    (re.compile(r"\bнайбільш(?:ий|а|е|і|ою|ого|ому)\b|\bнайбіль(?:ший|ша|ше|ші|шого)\b", re.I),
     ("largest", "biggest", "most large", "найбільш", "найбіль"),
     "твердження про «найбільший»"),
    (re.compile(r"\bнайшвидш(?:ий|а|е|і|ого|ому)\b", re.I),
     ("fastest", "найшвидш"), "твердження про «найшвидший»"),
    (re.compile(r"\bнайпотужн(?:іший|іша|іше|іші|ішого)\b", re.I),
     ("most powerful", "powerful ever", "найпотужн"), "твердження про «найпотужніший»"),
    (re.compile(r"\bрекорд(?:ний|на|не|ні|у|ом|ів)?\b", re.I),
     ("record", "рекорд"), "твердження про рекорд"),
)

_LATIN_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9.+_/-]{2,}\b")
_URL_RE = re.compile(r"https?://[^\s<>()\]\[{}\"']+", re.I)
_ACTIONABLE_LINK_CUES = (
    "реєстрац", "зареєстр", "заявк", "подати", "подач", "анкета", "анкету", "форма", "форму",
    "заповн", "посилан", "квитк", "броню", "бронюван", "оплат", "донат", "детал", "довідк",
    "графік", "розклад", "дедлайн", "прийом", "запис", "приєдна", "register", "registration",
    "apply", "application", "sign up", "signup", "form", "ticket", "booking", "payment", "details",
    "deadline", "schedule",
)


def _row_text(article: Row, key: str) -> str:
    try:
        return str(article[key] or "")
    except (KeyError, IndexError, TypeError):
        return ""


def _protected_latin_tokens(value: str) -> set[str]:
    result: set[str] = set()
    for raw_token in _LATIN_TOKEN_RE.findall(value or ""):
        # Hyphenated Ukrainian compounds such as ``AI-навантаження`` expose a
        # regex token ``AI-``.  Normalize harmless edge punctuation before entity
        # classification so common acronyms do not become invented models.
        token = raw_token.strip("._+/-")
        if not token:
            continue
        if token in _COMMON_LATIN or token.upper() in _COMMON_LATIN or token.casefold() in _COMMON_ENGLISH:
            continue
        # Protect product/version-like tokens and proper-name shaped Latin tokens.
        if any(ch.isdigit() for ch in token) or (token[0].isupper() and any(ch.islower() for ch in token[1:])) or token.isupper():
            result.add(token.casefold())
    return result


_ATTRIBUTION_LINK_CUES = (
    "за інформацією", "за даними", "за матеріалами", "джерело:",
    "читати у", "читати на", "детальніше про це інформує",
    "детальніше про це повідомляє", "детальніше про це пише",
)


def _local_url_context(text: str, start: int, end: int, radius: int = 220) -> str:
    """Return the URL line plus its immediately preceding text line when needed.

    Telegram posts often put a URL on a separate line after «за посиланням:» or
    «детальніше ...:».  Looking only at the URL line loses exactly the distinction
    we need between reader-action links and source/article attribution links.
    """
    value = str(text or "")
    line_start = value.rfind("\n", 0, start) + 1
    line_end = value.find("\n", end)
    if line_end < 0:
        line_end = len(value)

    # If the URL is effectively alone on its line, include the previous non-empty
    # line, where Telegram captions normally keep the cue introducing that link.
    before_on_line = value[line_start:start].strip()
    if not before_on_line and line_start > 0:
        prev_end = line_start - 1
        while prev_end > 0 and value[prev_end - 1] == "\n":
            prev_end -= 1
        prev_start = value.rfind("\n", 0, prev_end) + 1
        line_start = max(prev_start, start - radius)

    return value[max(0, line_start):min(len(value), max(line_end, end))]


def source_urls_in_text(source: str) -> list[str]:
    result: list[str] = []
    for match in _URL_RE.finditer(str(source or "")):
        url = match.group(0).rstrip(".,;:!?")
        if url and url not in result:
            result.append(url)
    return result[:24]


_TRACKING_QUERY_KEYS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid",
    "yclid", "srsltid", "vero_conv", "vero_id",
}


def _url_identity(value: str) -> str:
    raw = str(value or "").strip().rstrip(".,;:!?©®™")
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        if parts.scheme.casefold() not in {"http", "https"} or not parts.netloc:
            return raw.casefold()
        path = re.sub(r"/{2,}", "/", parts.path or "/").rstrip("/") or "/"
        query_pairs = []
        for key, val in parse_qsl(parts.query, keep_blank_values=True):
            low = key.casefold()
            if low.startswith("utm_") or low in _TRACKING_QUERY_KEYS:
                continue
            query_pairs.append((key, val))
        query_pairs.sort(key=lambda item: (item[0].casefold(), item[1]))
        query = urlencode(query_pairs, doseq=True)
        return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), path, query, ""))
    except Exception:
        return raw.casefold()


def article_non_actionable_urls(article) -> set[str]:
    """URLs that identify the source/article or media already attached to the post.

    These must never be reinserted into body text as reader-action links.
    """
    result: set[str] = set()
    for key in ("source_url", "canonical_source_url"):
        value = _row_text(article, key)
        ident = _url_identity(value)
        if ident:
            result.add(ident)
    try:
        raw_media = json.loads(_row_text(article, "media_json") or "[]")
    except Exception:
        raw_media = []
    if isinstance(raw_media, list):
        for item in raw_media:
            raw = str(item or "").strip()
            if "|" in raw and raw.split("|", 1)[0].casefold() in {"image", "video"}:
                raw = raw.split("|", 1)[1]
            ident = _url_identity(raw)
            if ident:
                result.add(ident)
    try:
        layout = json.loads(_row_text(article, "article_layout_json") or "{}")
    except Exception:
        layout = {}
    if isinstance(layout, dict):
        blocks = layout.get("blocks")
        if isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                ident = _url_identity(str(block.get("url") or ""))
                if ident:
                    result.add(ident)
    return result


def _is_generic_telegram_reference(url: str) -> bool:
    """A Telegram channel/post is an attribution link, not an action."""
    try:
        parts = urlsplit(url)
        if (parts.hostname or "").casefold() not in {"t.me", "telegram.me", "www.t.me"}:
            return False
        path = parts.path.strip("/")
        # Only explicit bot launch links can be reader actions, and only
        # when the source text itself asks the reader to register via the bot.
        return not (path.casefold().endswith("bot") and "start=" in parts.query.casefold())
    except ValueError:
        return True


def _explicit_registration_context(value: str) -> bool:
    return bool(re.search(
        r"(?iu)(?:реєстрац|зареєстр|заповн.{0,20}(?:форм|анкет)|"
        r"(?:подати|подач).{0,20}(?:заяв|анкет)|"
        r"(?:запис\w*|записатись|записатися)\s+на\s+(?:безоплатн\w*\s+)?(?:консультац\w*|прийом\w*)|"
        r"як\s+скористатися\s*[?]\s*(?:[0-9️⃣.\s]*)перейдіть\s+на|"
        r"актуальн\w*\s+графік\w*\s+відключен\w*.{0,80}на\s+(?:нашому\s+)?сайті|"
        r"registration|sign\s*up|apply\s+here|book\s+(?:a\s+)?consultation)",
        value,
    ))


def _source_video_action(url: str, context: str) -> bool:
    """Allow an actual source-owned video URL, not a generic news attribution."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold()
        video_host = host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "vimeo.com", "www.vimeo.com"}
        if not video_host:
            return False
        if not re.search(r"(?iu)(?:відео|відеозапис|переглян|дивитись|дивитися|watch|video)", context):
            return False
        return bool(parts.path and parts.path != "/")
    except ValueError:
        return False


def clean_orphan_video_cues(value: str) -> str:
    """Never leave a promise to watch video without a playable URL."""
    value = re.sub(
        r"(?im)^\s*(?:🎥\s*)?(?:переглянути|дивитися|дивитись|подивитися)\s+відео\s*[:：-]?\s*$",
        "", str(value or ""),
    )
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _action_url_context(source: str, start: int) -> str:
    """Evidence preceding this URL only; never borrow cues from later links."""
    prefix = source[max(0, start - 220):start]
    for separator in ("детальніше", "читати", "джерело", "докладніше"):
        matches = list(re.finditer(re.escape(separator), prefix, flags=re.I))
        if matches:
            prefix = prefix[matches[-1].end():]
    return prefix.casefold()


def official_petition_url(url: str) -> bool:
    """Exact Ukrainian official petition action, not arbitrary article URLs."""
    return bool(re.fullmatch(r"https://petition\.president\.gov\.ua/petition/\d{1,12}/?", url, re.I))


def official_registration_form_url(url: str) -> bool:
    return bool(re.fullmatch(r"https://(?:forms\.gle/[A-Za-z0-9_-]+|docs\.google\.com/forms/d/(?:e/)?[A-Za-z0-9_-]+/viewform)(?:\?[^\s<>]*)?", url, re.I))


def actionable_source_urls(source: str, *, source_name: str = "", excluded_urls=()) -> list[str]:
    """Return only reader-action URLs, excluding plain attribution/article links."""
    text = str(source or "")
    name = " ".join(str(source_name or "").split()).casefold()
    excluded = {_url_identity(value) for value in excluded_urls if _url_identity(value)}
    result: list[str] = []
    # Telegram occasionally appends a Ukrainian word directly to a duplicate
    # URL. Only a separately attested exact shorter URL can prove this boundary.
    exact_urls = {m.group(0).rstrip(".,;:!?") for m in _URL_RE.finditer(text)}
    for match in _URL_RE.finditer(text):
        url = match.group(0).rstrip(".,;:!?")
        if not url:
            continue
        if any(url.startswith(exact) and url != exact and
               re.fullmatch(r"[А-Яа-яІіЇїЄєҐґ]+", url[len(exact):])
               for exact in exact_urls if exact):
            continue
        if _url_identity(url) in excluded or _is_generic_telegram_reference(url):
            continue
        context = _action_url_context(text, match.start())
        attribution = any(cue in context for cue in _ATTRIBUTION_LINK_CUES)
        if name and name in context and any(cue in context for cue in ("інформує", "повідомляє", "пише", "детальніше")):
            attribution = True
        if attribution:
            continue
        petition_action = official_petition_url(url) and bool(re.search(
            r"(?iu)\b(?:підпис\w*|підтрим\w*|голос\w*)\s+(?:цю\s+)?петиці\w*",
            text[max(0, match.start()-220):min(len(text), match.end()+100)],
        ))
        # A long single-purpose registration notice can put its only form far
        # from the headline. Exact trusted form URL + explicit registration in
        # the opening is sufficient; never borrow this context for arbitrary URLs.
        form_action = (official_registration_form_url(url)
                       and _explicit_registration_context(text[:300])
                       and not re.search(r"(?iu)реєстраці\w*\s+(?:завершен\w*|закрит\w*)|реєстраці\w*\s+вже\s+заверш", text[:300]))
        social_profile_action = bool(
            re.fullmatch(r"https://(?:www\.)?instagram\.com/[A-Za-z0-9_.]+/?", url, re.I)
            and re.search(r"(?iu)(?:дізнатися|інформаці\w*|відомост\w*)[^.!?\n]{0,110}(?:майбутн\w*|наступн\w*|анонс\w*)[^.!?\n]{0,70}заход\w*", text[max(0,match.start()-180):match.start()])
            and re.search(r"(?iu)instagram|сторінц\w*|сторінк\w*", text[match.end():match.end()+75])
        )
        if not (_explicit_registration_context(context) or _source_video_action(url, context) or petition_action or form_action or social_profile_action):
            continue
        if url not in result:
            result.append(url)
    return result[:12]


# Compatibility for older callers/tests.
def _actionable_source_urls(source: str) -> list[str]:
    return actionable_source_urls(source)


_ORPHAN_SOURCE_LABEL_RE = re.compile(
    r"(?iu)^\s*(?:детальніше|деталі(?:\s*/\s*реєстрація)?|джерело|посилання|читати|більше)\s*[:：-]?\s*[©®™]*\s*$"
)


def article_actionable_source_urls(article) -> list[str]:
    source = " ".join((_row_text(article, "source_name"), _row_text(article, "title"), _row_text(article, "raw_text")))
    return actionable_source_urls(source, source_name=_row_text(article, "source_name"), excluded_urls=article_non_actionable_urls(article))


def strip_monitoring_nonform_urls(article, text: str) -> str:
    """Monitoring body links: only verified source-owned forms/registration.

    Source/article attribution remains a separate Telegram footer. The presence
    of a general 'details' or 'information' link is NOT operator permission to
    insert that URL into the text.
    """
    source = _row_text(article, "raw_text")
    allowed = {_url_identity(url) for url in article_actionable_source_urls(article)}
    value = str(text or "")
    # Repair only a URL prefix exactly attested by the original source. This
    # catches an adjacent Ukrainian word concatenated to a valid forms.gle URL.
    source_exact = [m.group(0).rstrip(".,;:!?") for m in _URL_RE.finditer(source)]
    for url in source_exact:
        if _url_identity(url) not in allowed:
            continue
        value = re.sub(re.escape(url) + r"(?=[А-Яа-яІіЇїЄєҐґ])" + r"[А-Яа-яІіЇїЄєҐґ]+", url, value)
    out: list[str] = []
    last = 0
    seen_allowed: set[str] = set()
    for match in _URL_RE.finditer(value):
        out.append(value[last:match.start()])
        identity = _url_identity(match.group(0))
        if identity in allowed and identity not in seen_allowed:
            out.append(match.group(0))
            seen_allowed.add(identity)
        last = match.end()
    out.append(value[last:])
    cleaned = "".join(out)
    cleaned = re.sub(r"(?im)^\s*(?:детальніше|деталі\s*/\s*реєстрація|деталі|реєстрація|читати|джерело|посилання|петиція)\s*[:：-]?\s*$", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return clean_orphan_video_cues(cleaned)


def strip_non_actionable_article_urls(article, text: str) -> str:
    """Remove source/canonical/already-attached-media URLs from body text.

    Reader-action URLs are preserved. Matching is identity-based, so tracking
    parameters, trailing slash differences and harmless suffix symbols cannot
    reintroduce the source URL under a slightly different spelling.
    """
    value = str(text or "")
    if not value.strip():
        return value.strip()
    excluded = article_non_actionable_urls(article)
    if not excluded:
        return value.strip()
    source = " ".join((_row_text(article, "source_name"), _row_text(article, "title"), _row_text(article, "raw_text")))
    actionable = {
        _url_identity(url)
        for url in actionable_source_urls(
            source,
            source_name=_row_text(article, "source_name"),
            excluded_urls=excluded,
        )
        if _url_identity(url)
    }

    out: list[str] = []
    last = 0
    seen_preserved: set[str] = set()
    for match in _URL_RE.finditer(value):
        out.append(value[last:match.start()])
        raw = match.group(0)
        ident = _url_identity(raw)
        end = match.end()
        if ident in excluded and ident not in actionable:
            while end < len(value) and value[end] in "©®™":
                end += 1
            # URL intentionally omitted.
        else:
            # Do not duplicate identical actionable URLs in the generated body.
            if ident and ident in seen_preserved:
                while end < len(value) and value[end] in "©®™":
                    end += 1
            else:
                out.append(raw.rstrip("©®™"))
                if ident:
                    seen_preserved.add(ident)
        last = end
    out.append(value[last:])
    cleaned = "".join(out)

    lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.rstrip()
        if _ORPHAN_SOURCE_LABEL_RE.match(line):
            continue
        # A removed URL may leave only punctuation/symbol noise on the line.
        if re.fullmatch(r"\s*[©®™:：;,.!?-]*\s*", line):
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def validate_fact_guard(article: Row, output: str) -> FactGuardAssessment:
    # The operator-configured donor name is source evidence too. In the communities
    # lane it is deliberately the canonical community name that must survive rewrite.
    source = " ".join((_row_text(article, "source_name"), _row_text(article, "title"), _row_text(article, "raw_text")))
    source_low = f" {source.casefold()} "
    output_text = str(output or "")

    source_tokens = _protected_latin_tokens(source)
    # FPV and Ukrainian ФПВ are the same factual token, not an invented model.
    if re.search(r"(?iu)(?<!\w)фпв(?!\w)", source):
        source_tokens.add("fpv")
    output_tokens = _protected_latin_tokens(output_text)
    # A two-letter uppercase acronym can be omitted by the legacy token
    # scanner in SOURCE but exposed by a Ukrainian hyphenated compound in POST.
    # Accept only the exact source-owned acronym, not arbitrary two letters.
    for token in output_tokens - source_tokens:
        if len(token) == 2 and re.fullmatch(r'[a-z]{2}', token) and re.search(r'(?<![A-Za-z0-9])' + token.upper() + r'(?![A-Za-z0-9])', source):
            source_tokens.add(token)
    # Roman numerals are only licensed by a matching source century and an
    # explicit century context in POST. Never globally whitelist model names.
    for number, roman in enumerate(('I','II','III','IV','V','VI','VII','VIII','IX','X','XI','XII','XIII','XIV','XV','XVI','XVII','XVIII','XIX','XX','XXI','XXII'), 1):
        token = roman.lower()
        if token not in output_tokens - source_tokens:
            continue
        matches = list(re.finditer(r'(?<![A-Za-z0-9])'+roman+r'(?![A-Za-z0-9])', output_text))
        if matches and all(re.match(r'\s+(?:століт\w*|сторіч\w*|ст\.)', output_text[m.end():], re.I) for m in matches):
            if re.search(r'(?i)(?<!\d)'+str(number)+r'(?:st|nd|rd|th)?[ -]+centur(?:y|ies)\b', source) or re.search(r'(?iu)(?<!\d)'+str(number)+r'(?:-?[гтм]?[оийе])?\s+(?:століт\w*|сторіч\w*|ст\.)', source):
                source_tokens.add(token)
    invented = sorted(output_tokens - source_tokens)
    if invented:
        raise FactGuardError("AI додав назву/модель, якої немає у джерелі: " + ", ".join(invented[:8]))

    if CYRILLIC_ENTITY_GUARD_MODE == "shadow":
        mismatches = _cyrillic_entity_mismatches(source, output_text)
        if mismatches:
            _LOG.info("Cyrillic entity guard shadow mismatch: %s", ", ".join(mismatches[:8]))

    # Reader-action links are protected facts too. A canonical source footer does
    # not satisfy this contract because it forces the reader to hunt for the actual
    # registration/form/payment target in somebody else's post.
    output_urls = {_url_identity(m.group(0)) for m in _URL_RE.finditer(output_text)}
    missing_action_urls = [url for url in article_actionable_source_urls(article) if _url_identity(url) not in output_urls]
    if missing_action_urls:
        raise FactGuardError(
            "AI прибрав практичне посилання з джерела: " + ", ".join(missing_action_urls[:4])
        )

    # Conservative relation-strengthening guards for failure modes seen live.
    # They do not try to understand every fact; they only block transformations
    # that are clearly stronger or technically different from SOURCE.
    output_low = output_text.casefold()
    purchase_words = ("придбав", "придбала", "придбали", "придбання", "купив", "купила", "купили", "купівл")
    source_purchase = (" buy ", " buys ", " bought ", " purchase", " acquire", " acquisition", " order")
    source_deal = ("agreement", " deal ", "develop", "deployment", "deploy")
    if any(word in output_low for word in purchase_words) and any(sig in source_low for sig in source_deal) and not any(sig in source_low for sig in source_purchase):
        raise FactGuardError("AI посилив тип домовленості: угода/розгортання перетворені на купівлю або придбання.")

    sodium_cooling = any(sig in source_low for sig in ("sodium-cooled", "sodium cooled", "cooled by sodium", "liquid sodium"))
    molten_salt = "molten salt" in source_low
    if sodium_cooling and molten_salt and re.search(r"охолоджу\w*.{0,60}розплавлен\w*\s+с(?:ол|іл)\w*", output_low, re.I | re.S):
        raise FactGuardError("AI переплутав зв'язок компонентів: натрієве охолодження реактора та накопичення тепла у розплавленій солі.")

    checked_claims = 0
    for pattern, source_signals, label in _CLAIM_RULES:
        if not pattern.search(output_text):
            continue
        checked_claims += 1
        if not any(signal.casefold() in source_low for signal in source_signals):
            raise FactGuardError(f"AI посилив факт без опори на джерело: {label}.")

    return FactGuardAssessment(checked_entities=len(output_tokens), checked_claims=checked_claims)
