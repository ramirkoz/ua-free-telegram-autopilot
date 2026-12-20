from __future__ import annotations

import json
import re
from typing import Any

from .dedupe import DedupeResult
from .initiative_dedupe import find_initiative_duplicate
from .domain import ChannelMode, Decision, DedupeProfile, Stage
from .loghub import event
from .storage import now_iso
from .semantic_dedupe import (
    SemanticDedupeEngine,
    SemanticGuardedPublisher as _BaseSemanticGuardedPublisher,
    _concept_sequence,
    _value,
    semantic_same_event,
)

# RC56: event-identity dedupe.  The matcher deliberately distinguishes identity
# anchors (proper/scientific names, methods/mechanisms, facts) from generic topic
# vocabulary so commercial-editorial channels are not collapsed merely because two articles both discuss
# marketing while channels with scientific dedupe enabled can still catch aggressively rewritten reports of one
# scientific study/event.
_NUMBER_RE = re.compile(r"(?<![\w])\d+(?:[.,]\d+)?(?:\s*%|\s*відсот(?:ок|ки|ків)?)?", re.I)
_QUANTITY_RE = re.compile(
    r"(?<![\w])(?P<num>\d{1,3}(?:[\s\u00a0]\d{3})+|\d+(?:[.,]\d+)?)"
    r"\s*(?P<unit>млрд\.?|мільярд\w*|billion|bn|млн\.?|мільйон\w*|million|тис\.?|тисяч\w*|thousand|k)?",
    re.I,
)
_NAMED_ENTITY_RE = re.compile(r"\b(?:[A-Z][A-Za-z0-9&+.-]{2,}|[A-Z]{2,10})\b")
_SCIENTIFIC_BINOMIAL_RE = re.compile(r"\b([A-Z][a-z]{3,})\s+([a-z][a-z-]{3,})\b")

_ENTITY_STOP = {
    "the", "and", "for", "with", "from", "this", "that", "into", "about", "after", "before",
    "data", "media", "image", "images", "video", "videos", "camera", "cameras", "server", "servers",
    "company", "device", "devices", "system", "systems", "cloud", "http", "https", "www", "com", "org",
    "news", "report", "study", "research", "security", "police", "city", "cities", "state", "states",
    "according", "actually", "already", "also", "another", "around", "because", "content", "comes",
    "coming", "create", "creating", "deals", "director", "environment", "events", "execs", "fact", "feel",
    "forms", "ghost", "have", "helps", "including", "influencer", "just", "know", "latest", "like", "little",
    "looking", "marketers", "marketing", "might", "more", "other", "paid", "partner", "piece", "place",
    "provides", "real", "really", "said", "several", "show", "showing", "some", "still", "tech", "terms",
    "than", "their", "them", "there", "they", "told", "traditional", "true", "used", "very", "want", "well",
    "were", "where", "would",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "what", "people", "feeling", "when", "which", "who", "why", "how", "actually", "read", "email", "share", "related", "posts",
    "home", "view", "account", "preferred", "exclusive", "follow", "result", "reading", "time", "about", "recent", "subscribe",
}

_SCIENTIFIC_CONTEXT = (
    "species", "taxon", "genus", "scientific name", "binomial", "subspecies",
    "вид", "таксон", "рід", "латинська назва", "біологічний вид",
)
_SCIENTIFIC_CONTEXT_RE = re.compile(
    r"(?:\b(?:new|newly\s+described|undescribed|distinct)\s+species\b"
    r"|\bspecies\b|\bgenus\b|\btaxon(?:omy|omic|on)?\b|\bbinomial\b|\bscientific\s+name\b|\bsubspecies\b"
    r"|\b(?:нов(?:ий|ого|а|у)|невідом(?:ий|ого|а|у))\s+вид\w*\b|\bвид(?:у|ом|и|ів)?\b|\bтаксон\w*\b|\bрід\b"
    r"|\bлатинськ\w*\s+назв\w*\b|\bбіологічн\w*\s+вид\w*\b)",
    re.I,
)
_SCIENTIFIC_SECOND_STOP = {
    "according", "added", "after", "again", "around", "because", "comes", "could", "found", "helps", "including",
    "looking", "might", "provides", "really", "released", "said", "showing", "still", "their", "there", "these",
    "they", "told", "using", "would", "model", "hope", "science", "podcast", "media", "news", "report",
    "content", "research", "study", "system", "device", "market", "company", "people", "world",
}

_EVENT_ACTION_FAMILIES: dict[str, tuple[str, ...]] = {
    "hack": ("хакер", "злам", "hack", "breach", "hacker"),
    "dismantle": ("розібрал", "розкрив", "розібран", "disassembl", "teardown", "dismantl"),
    "discover": ("знайш", "вияв", "розкрит", "found", "discover", "reveal"),
    "camera": ("камер", "camera"),
    "capture": ("знімк", "фото", "віде", "кадр", "image", "photo", "video", "record"),
    "storage": ("зберіг", "сховищ", "файл", "filesystem", "storage", "stored", "file"),
    "transfer_data": ("передав", "сервер", "cloud", "server", "transmit", "upload"),
    "access": ("доступ", "контрол", "access", "control"),
    "privacy": ("приват", "стеж", "спостереж", "privacy", "surveillance", "tracking"),
    "law_enforcement": ("поліц", "агентств", "служб", "police", "agency", "agencies", "law enforcement"),
    "taxonomy": ("новий вид", "нового виду", "описали вид", "описан вид", "new species", "described species", "taxon"),
    "scan": ("рентген", "x-ray", "xray", "tomograph", "скан", "scan", "spectrom"),
    "digital_read": ("цифров", "розгорт", "розшифр", "unroll", "digitiz", "decipher"),
}

_RARE_STOP = {
    "дослідники", "дослідження", "науковці", "вчені", "результати", "показали",
    "researchers", "research", "scientists", "study", "results", "using", "based",
}

# Broad topic/boilerplate concepts must never become event-identity anchors by
# themselves.  Prefixes are used because ``_concept_sequence`` stems words.
_COMPOUND_GENERIC_ROOTS = (
    "research", "scient", "study", "report", "result", "analysis", "testing", "test",
    "company", "system", "device", "market", "security", "data", "cloud", "server", "access",
    "content", "product", "model", "technology", "platform", "service", "method", "process",
    "event", "unique", "user", "people", "world", "news", "article", "information",
    "дослід", "науков", "вчен", "результ", "аналіз", "тест", "компан", "систем", "пристр",
    "ринок", "безпек", "дан", "сервер", "доступ", "контент", "продукт", "модел", "технолог",
    "платформ", "сервіс", "метод", "процес", "поді", "новин", "статт", "інформац",
)


def _is_generic_identity_term(term: str) -> bool:
    value = str(term or "").casefold().strip(".'’-_")
    return (not value) or any(value.startswith(root) for root in _COMPOUND_GENERIC_ROOTS)

_WORD_NUMBERS = {
    "один": 1, "одна": 1, "одне": 1, "два": 2, "дві": 2, "три": 3, "чотири": 4,
    "п'ять": 5, "п’ять": 5, "пять": 5, "шість": 6, "сім": 7, "вісім": 8, "дев'ять": 9,
    "дев’ять": 9, "десять": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_DURATION_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яІіЇїЄєҐґ0-9'’.,]+")


def _value_text(row: Any) -> str:
    return "\n".join(
        str(_value(row, key, "") or "")
        for key in ("title", "raw_text", "final_text", "event_summary")
    )


def _numbers(value: str) -> list[float]:
    out: list[float] = []
    for match in _NUMBER_RE.finditer(value):
        token = match.group(0).casefold().replace("відсотків", "").replace("відсотки", "").replace("відсоток", "").replace("%", "").strip()
        try:
            number = float(token.replace(",", "."))
        except ValueError:
            continue
        if 1900 <= number <= 2100 and number.is_integer():
            continue
        if 0 < number < 1:
            continue
        out.append(number)
    return out[:24]


def _near_numeric_pairs(left: str, right: str) -> list[tuple[float, float]]:
    """Return only genuinely compatible numeric anchors.

    RC60 used an absolute tolerance of two for every small number, so unrelated
    facts such as 3 vs 1 or 12 vs 11 became corroborating evidence.  Small
    counts now need to be effectively equal; percentages / larger measurements
    still allow a narrow relative tolerance (for example 90 vs 92 percent).
    """
    pairs: list[tuple[float, float]] = []
    for a in _numbers(left):
        for b in _numbers(right):
            scale = max(abs(a), abs(b))
            if scale < 20:
                tolerance = 0.25
            elif scale <= 100:
                tolerance = max(1.0, 0.03 * scale)
            else:
                tolerance = max(1.0, 0.02 * scale)
            if abs(a - b) <= tolerance:
                pairs.append((a, b))
                break
    return pairs


def _quantity_values(value: str) -> list[float]:
    out: list[float] = []
    for match in _QUANTITY_RE.finditer(str(value or "")):
        raw = match.group("num").replace("\u00a0", " ").replace(" ", "")
        try:
            number = float(raw.replace(",", "."))
        except ValueError:
            continue
        unit = (match.group("unit") or "").casefold().rstrip(".")
        multiplier = 1.0
        if unit.startswith(("млрд", "мільярд")) or unit in {"billion", "bn"}:
            multiplier = 1_000_000_000.0
        elif unit.startswith(("млн", "мільйон")) or unit == "million":
            multiplier = 1_000_000.0
        elif unit.startswith(("тис", "тисяч")) or unit in {"thousand", "k"}:
            multiplier = 1_000.0
        normalized = number * multiplier
        if 1900 <= normalized <= 2100 and normalized.is_integer() and multiplier == 1.0:
            continue
        if normalized <= 0:
            continue
        out.append(normalized)
    unique: list[float] = []
    for number in out:
        if not any(abs(number - old) <= max(1.0, abs(number) * 0.001) for old in unique):
            unique.append(number)
    return unique[:32]


def _near_quantity_pairs(left: str, right: str) -> list[tuple[float, float]]:
    pairs: list[tuple[float, float]] = []
    used: set[int] = set()
    right_values = _quantity_values(right)
    for a in _quantity_values(left):
        for index, b in enumerate(right_values):
            if index in used:
                continue
            scale = max(abs(a), abs(b))
            if scale < 20:
                tolerance = 0.25
            elif scale <= 100:
                tolerance = max(1.0, 0.03 * scale)
            else:
                tolerance = max(1.0, 0.02 * scale)
            if abs(a - b) <= tolerance:
                pairs.append((a, b))
                used.add(index)
                break
    return pairs


def _duration_days(value: str) -> list[float]:
    tokens = [token.casefold().strip(".,") for token in _DURATION_TOKEN_RE.findall(str(value or ""))]
    out: list[float] = []
    for index in range(len(tokens) - 1):
        first, unit = tokens[index], tokens[index + 1]
        try:
            amount = float(first.replace(",", "."))
        except ValueError:
            amount = float(_WORD_NUMBERS.get(first, 0))
        if amount <= 0:
            continue
        factor = None
        if unit.startswith(("дн", "ден", "day")):
            factor = 1.0
        elif unit.startswith(("тиж", "week")):
            factor = 7.0
        elif unit.startswith(("годин", "hour")):
            factor = 1.0 / 24.0
        elif unit.startswith(("місяц", "month")):
            factor = 30.0
        if factor is not None:
            out.append(amount * factor)
    return out[:16]


def _near_duration_pairs(left: str, right: str) -> list[tuple[float, float]]:
    pairs: list[tuple[float, float]] = []
    for a in _duration_days(left):
        for b in _duration_days(right):
            tolerance = max(1.0, 0.08 * max(abs(a), abs(b)))
            if abs(a - b) <= tolerance:
                pairs.append((a, b))
                break
    return pairs


def _entity_tokens(value: str) -> set[str]:
    """Extract actual proper-name-ish entities, not every English word.

    RC53 accidentally treated all Latin words as entities.  That was useful for a
    Flock regression but caused PRODANO false positives where ordinary words like
    marketing/said/content became an enormous fake entity set.
    """
    entities: set[str] = set()
    for token in _NAMED_ENTITY_RE.findall(str(value or "")):
        normalized = token.casefold().strip(".-")
        if len(normalized) < 4 or normalized in _ENTITY_STOP or normalized.isdigit():
            continue
        entities.add(normalized)
    return entities


def _scientific_names(value: str) -> set[str]:
    """Extract a Latin binomial only when explicit taxonomy language is nearby.

    Generic research words are intentionally *not* taxonomy evidence.  That
    prevents phrases such as ``Machine Learning``, ``Read More`` or ``Share This``
    from becoming fake species merely because an article also says "researchers".
    """
    raw = str(value or "")
    out: set[str] = set()
    for match in _SCIENTIFIC_BINOMIAL_RE.finditer(raw):
        first, second = match.group(1), match.group(2)
        first_low, second_low = first.casefold(), second.casefold()
        if second_low in _SCIENTIFIC_SECOND_STOP or first_low in _ENTITY_STOP:
            continue
        start = max(0, match.start() - 150)
        end = min(len(raw), match.end() + 150)
        local = raw[start:end]
        if not _SCIENTIFIC_CONTEXT_RE.search(local):
            continue
        out.add(f"{first_low} {second_low}")
    return out


def _action_hits(value: str) -> set[str]:
    return {family for family, roots in _EVENT_ACTION_FAMILIES.items() if any(root in value for root in roots)}


def _rare_terms(value: str) -> set[str]:
    terms: set[str] = set()
    for token in _concept_sequence(value):
        term = str(token or "").casefold().strip(".'’-_")
        if len(term) < 7 or term in _RARE_STOP or term.isdigit() or _is_generic_identity_term(term):
            continue
        terms.add(term)
    return terms


def _identity_text(row: Any) -> str:
    """Compact event-bearing text used by high-precision fingerprints.

    Full scraped pages often contain navigation, recommendations and repeated
    site boilerplate.  Comparing 14k characters of that material made unrelated
    stories look similar.  Identity matching is therefore limited to the title,
    event summary and the leading editorial/source text where the event itself is
    normally stated.
    """
    from .monitoring_event_update_237 import clean_event_boilerplate_237
    title = clean_event_boilerplate_237(str(_value(row, "title", "") or "").strip())
    summary = clean_event_boilerplate_237(str(_value(row, "event_summary", "") or "").strip())
    final_text = clean_event_boilerplate_237(str(_value(row, "final_text", "") or "").strip())
    raw_text = clean_event_boilerplate_237(str(_value(row, "raw_text", "") or "").strip())
    parts = [title, summary]
    if final_text:
        parts.append(final_text[:2200])
    if raw_text:
        parts.append(raw_text[:2200])
    return "\n".join(part for part in parts if part)[:5200]


_HEADLINE_WORD = re.compile(r"[a-zа-яіїєґ0-9][a-zа-яіїєґ0-9'’\-]{3,}", re.I)
_HEADLINE_STOP = frozenset(
    "this that with from have will into about after before their there what when where which your "
    "than over under more most news його вона вони який яка яке через після перед також було буде "
    "щодо серед понад https http whatsapp instagram tiktok threads channel".split()
)


def _headline_terms(row: Any) -> set[str]:
    """Content words of the source headline (first line for Telegram posts)."""
    try:
        title = str(row["title"] or "")
    except (KeyError, IndexError, TypeError):
        title = str(getattr(row, "title", "") or "")
    title = re.sub(r"https?://\S+", " ", title).casefold()
    return {w for w in _HEADLINE_WORD.findall(title) if w not in _HEADLINE_STOP}


def _fingerprint_stats(current: Any, candidate: Any) -> dict[str, Any]:
    left_raw = _identity_text(current)
    right_raw = _identity_text(candidate)
    left = left_raw.casefold()
    right = right_raw.casefold()
    concepts_a = set(_concept_sequence(left))
    concepts_b = set(_concept_sequence(right))
    shared = concepts_a & concepts_b
    containment = len(shared) / max(1, min(len(concepts_a), len(concepts_b)))
    salient_a = {term for term in concepts_a if len(term) >= 5 and not _is_generic_identity_term(term)}
    salient_b = {term for term in concepts_b if len(term) >= 5 and not _is_generic_identity_term(term)}
    salient_shared = salient_a & salient_b
    salient_containment = len(salient_shared) / max(1, min(len(salient_a), len(salient_b)))
    return {
        "left_raw": left_raw,
        "right_raw": right_raw,
        "left": left,
        "right": right,
        "shared": shared,
        "containment": containment,
        "long_shared": {item for item in shared if len(item) >= 6},
        "salient_shared": salient_shared,
        "salient_containment": salient_containment,
        "salient_long_shared": {item for item in salient_shared if len(item) >= 6},
        "numeric_pairs": _near_numeric_pairs(left, right),
        "quantity_pairs": _near_quantity_pairs(left, right),
        "duration_pairs": _near_duration_pairs(left, right),
        "shared_entities": _entity_tokens(left_raw) & _entity_tokens(right_raw),
        "shared_scientific": _scientific_names(left_raw) & _scientific_names(right_raw),
        "shared_actions": _action_hits(left) & _action_hits(right),
        "shared_rare": _rare_terms(left) & _rare_terms(right),
        "headline_shared": _headline_terms(current) & _headline_terms(candidate),
        "headlines_known": bool(_headline_terms(current) and _headline_terms(candidate)),
    }


def _shadow_cluster_score(stats: dict[str, Any]) -> tuple[float, str]:
    """RC106 non-blocking same-event candidate score."""
    containment = float(stats.get("containment") or 0.0)
    salient_containment = float(stats.get("salient_containment") or 0.0)
    salient = len(stats.get("salient_shared") or ())
    entities = len(stats.get("shared_entities") or ())
    actions = len(stats.get("shared_actions") or ())
    rare = len(stats.get("shared_rare") or ())
    facts = len(stats.get("quantity_pairs") or ()) + len(stats.get("duration_pairs") or ()) + len(stats.get("numeric_pairs") or ())
    score = (containment * 30.0 + salient_containment * 25.0 + min(18.0, salient * 2.0) +
             min(10.0, entities * 5.0) + min(9.0, actions * 3.0) + min(6.0, facts * 2.0) + min(4.0, rare))
    score = round(min(100.0, score), 2)
    confidence = "high" if score >= 70 else ("medium" if score >= 55 else "low")
    return score, confidence


def _validated_cluster_same_event(stats: dict[str, Any], *, commercial_profile: bool = False) -> tuple[bool, str]:
    """RC107 activation lane for only the strongest RC106 shadow candidates."""
    score, confidence = _shadow_cluster_score(stats)
    salient = len(stats.get("salient_shared") or ())
    salient_containment = float(stats.get("salient_containment") or 0.0)
    entities = set(stats.get("shared_entities") or ())
    actions = set(stats.get("shared_actions") or ())
    scientific = set(stats.get("shared_scientific") or ())
    fact_pairs = (
        len(stats.get("quantity_pairs") or ())
        + len(stats.get("duration_pairs") or ())
        + len(stats.get("numeric_pairs") or ())
    )
    threshold = 74.0 if commercial_profile else 70.0
    if confidence != "high" or score < threshold:
        return False, ""
    # 2.3.23: body overlap alone is usually a shared footer or series intro of
    # one publisher (164 of 165 recorded cluster "duplicates" were same-source and
    # 134 shared no headline word). Two reports of one event share a headline
    # term; without it only an exact scientific-name anchor may confirm.
    if stats.get("headlines_known") and not stats.get("headline_shared") and not scientific:
        return False, ""
    strong_anchor = (
        bool(scientific)
        or (bool(entities) and bool(actions))
        or (bool(entities) and fact_pairs >= 1)
    )
    if not strong_anchor or salient < 6 or salient_containment < 0.45:
        return False, ""
    reason = (
        f"RC107 validated cluster duplicate score={score:.2f}; "
        f"salient={salient}/{salient_containment:.2f}; "
        f"entities={','.join(sorted(entities)) or '-'}; "
        f"actions={','.join(sorted(actions)) or '-'}; facts={fact_pairs}"
    )
    return True, reason


def event_fingerprint_same_event(
    current: Any,
    candidate: Any,
    *,
    scientific_names: bool = False,
    compound_events: bool = False,
    rare_terms: bool = False,
    commercial_profile: bool = False,
    monitoring_profile: bool = False,
) -> tuple[bool, str]:
    """High-precision event equivalence controlled only by channel settings.

    Concrete stories are regression fixtures, never production rules. The matcher
    combines generic scientific names, concepts, rare terms, proper names, actions
    and normalized facts.
    """
    if monitoring_profile:
        from .regional_integrity_2378 import distinct_event_reason
        if distinct := distinct_event_reason(current, candidate):
            return False, distinct
        # 2.3.49: a rescue republished tomorrow is the same incident when
        # independent source-owned rescue, injury, method, terrain and place
        # agree. This runs before English/title/numeric overlap shortcuts.
        from .monitoring_event_identity_2349 import rescue_same_event_2349
        rescue_same, rescue_reason = rescue_same_event_2349(current, candidate)
        if rescue_reason == "new confirmed fatal outcome":
            return False, rescue_reason
        if rescue_same:
            from .monitoring_event_update_237 import material_monitoring_update_237
            if not material_monitoring_update_237(current, candidate):
                return True, rescue_reason
        from .monitoring_event_update_237 import material_monitoring_update_237
        material_update = material_monitoring_update_237(current, candidate)
        if material_update:
            return False, material_update
        from .monitoring_no_event_2346 import (
            same_source_reflective_continuation_2346,
            same_source_telegram_thread_2346,
        )
        same_continuation, continuation_reason = same_source_reflective_continuation_2346(current, candidate)
        if same_continuation:
            return True, continuation_reason
        same_donor_story, donor_reason = same_source_telegram_thread_2346(current, candidate)
        if same_donor_story:
            return True, donor_reason

    # 2.3.33: one completed spacecraft milestone is one event, whether
    # the next source is a recap, video, or differently worded headline.
    # Evaluated before generic title-overlap and per-article event keys.
    if not monitoring_profile:
        from .mission_milestone_2333 import mission_milestone_same_event_2333
        same_milestone, milestone_reason = mission_milestone_same_event_2333(current, candidate)
        if same_milestone:
            return True, milestone_reason

    # 2.2.31: daily regional summaries use original-report day, totals and
    # independently reported victims, not English title overlap or AI captions.
    from .regional_daily_event_231 import regional_daily_relation
    daily_relation = regional_daily_relation(current, candidate)
    if daily_relation == "DUPLICATE":
        return True, "2.2.31 source-owned regional daily digest identity"
    if daily_relation == "UPDATE":
        return False, "2.2.31 confirmed regional daily update"
    # Two independently confirmed daily digests with different report dates,
    # victim counts or strike totals must not be collapsed by the generic
    # topic/semantic fallback. The absence of equivalence is meaningful here.
    from .regional_daily_event_231 import regional_daily_facts, daily_signature_2411
    if (regional_daily_facts(current) and regional_daily_facts(candidate)) or (daily_signature_2411(current) and daily_signature_2411(candidate)):
        return False, "2.2.31 distinct or unverified regional daily reports"

    # 2.2.10: civic site + action + stage can identify one local event across
    # Ukrainian-language sources before generic English-centric title heuristics.
    from .municipal_event_identity import municipal_same_event
    civic_same, civic_reason = municipal_same_event(current, candidate)
    if civic_same:
        return True, civic_reason

    # 03.11 regression #88747/#88765: two publishers described the SAME
    # Zaporizhzhia international medal digest. Require actual Ukrainian
    # full names, sports and countries, so unrelated competitions survive.
    if monitoring_profile:
        from .monitoring_sports_event_236 import sports_medal_same_event_236
        sports_same, sports_reason = sports_medal_same_event_236(current, candidate)
        if sports_same:
            return True, sports_reason

    # First-month civic-service coverage can use different headline angles
    # and copies of the same video. Original-source venue/location/milestone
    # identity is stronger evidence than similarity of generated text.
    # Only the monitoring role receives this lane.
    if monitoring_profile:
        from .civic_milestone_identity_244 import civic_milestone_same_event
        milestone_same, milestone_reason = civic_milestone_same_event(current, candidate)
        if milestone_same:
            return True, milestone_reason

    # 2.2.19: short national repatriation announcements can have different
    # headlines and photos but identical verified source-owned event facts.
    from .repatriation_event_identity import repatriation_same_event
    same_remains, remains_reason = repatriation_same_event(current, candidate)
    if same_remains:
        return True, remains_reason

    # A very short road-incident caption can omit the event facts that generic
    # news-fingerprint thresholds need. Require source-owned same crossing,
    # same named approach, accident+congestion and a bounded time window.
    # This also works against the durable PUBLISHED ledger before Telegram send.
    from .traffic_incident_identity import traffic_incident_same_event
    traffic_same, traffic_reason = traffic_incident_same_event(current, candidate)
    if traffic_same:
        return True, traffic_reason

    # Precondition for fuzzy cross-publisher decisions: shared topical labels
    # like "AI agents", "technology" and page footer vocabulary do not prove
    # that two headlines describe the same concrete event. Exact identity
    # remains valid, even when the headline was completely rewritten.
    from .dedupe import _title_words
    from .urlnorm import normalize_url
    left_url = normalize_url(str(_value(current, "canonical_source_url", "") or _value(current, "source_url", "") or ""))
    right_url = normalize_url(str(_value(candidate, "canonical_source_url", "") or _value(candidate, "source_url", "") or ""))
    left_hash = str(_value(current, "content_hash", "") or "").strip()
    right_hash = str(_value(candidate, "content_hash", "") or "").strip()
    same_exact = bool(
        (left_url and right_url and left_url == right_url)
        or (left_hash and right_hash and left_hash == right_hash)
    )
    generic_headline = {
        "ai", "agents", "agent", "new", "technology", "tech", "research",
        "study", "could", "more", "first", "world", "helps", "what",
        "reveals", "computer", "power", "using", "model", "models",
        # Boilerplate from page navigation and unrelated headlines must never
        # become a product object or a distinctive event identity.
        "here", "without", "there", "your", "ours", "these", "those",
        "much", "many", "some", "things", "after", "before", "inside",
        "read", "click", "more", "subscribe", "continue", "around", "actually", "people", "feeling", "november", "when", "which", "who", "why", "how",
    }
    a_words = _title_words(current) - generic_headline
    b_words = _title_words(candidate) - generic_headline
    anchored = a_words & b_words
    stem_anchor = any(
        len(left) >= 6 and len(right) >= 6 and left[:6] == right[:6]
        for left in a_words for right in b_words
    )
    # Two publishers can headline the same incident by different scopes
    # ("France" versus "Europe"). Permit a narrow factual exception to the
    # headline-overlap precondition only when independently named actors,
    # a matching quantitative fact, an action and substantive text all agree.
    # This is a generic cross-source matcher, never a named-story/channel rule.
    stats_early = _fingerprint_stats(current, candidate)
    incident_entities = {
        entity for entity in stats_early["shared_entities"]
        if entity not in {"facebook", "twitter", "instagram", "youtube", "google",
                          "telegram", "login", "register", "subscribe", "contact",
                          "email", "advertising", "world", "media", "news"}
    }
    matched_numbers = {
        round(float(a), 2) for a, b in stats_early["numeric_pairs"]
        if float(a) >= 10 and abs(float(a) - float(b)) <= 0.01
    }
    cross_source_incident = (
        int(_value(current, "source_id", 0) or 0) != int(_value(candidate, "source_id", 0) or 0)
        and len(incident_entities) >= 2
        and bool(matched_numbers)
        and bool(stats_early["shared_actions"])
        and len(stats_early["salient_shared"]) >= 5
        and float(stats_early["salient_containment"]) >= 0.22
        and len(stats_early["salient_long_shared"]) >= 3
    )
    if cross_source_incident:
        return True, (
            "cross-source incident actors+fact+action fingerprint "
            f"actors={','.join(sorted(incident_entities))} "
            f"numbers={','.join(map(str, sorted(matched_numbers)))} "
            f"actions={','.join(sorted(stats_early['shared_actions']))}"
        )
    if not same_exact and a_words and b_words and len(anchored) < 2 and not stem_anchor:
        return False, "insufficient independent headline event identity anchors"
    same, reason = semantic_same_event(current, candidate)
    if same:
        return True, reason
    if reason.startswith("conflicting strong event/version/product codes"):
        return False, reason

    # Cross-site template fragments ("Email", "Flipboard", "Subscribe") were
    # classified as entities/rare phrases even when the two headlines share no
    # actual event. Keep exact canonical URL/hash and scientific confirmations
    # above, but never let whole-page boilerplate alone prove a new event.
    from .dedupe import _title_words
    left_title = _title_words(current)
    right_title = _title_words(candidate)
    if left_title and right_title and not (left_title & right_title):
        return False, "event identity rejected: zero substantive headline anchors"

    same_source = int(_value(current, "source_id", 0) or 0) == int(_value(candidate, "source_id", 0) or -1)
    stats = _fingerprint_stats(current, candidate)
    shared = stats["shared"]
    containment = float(stats["containment"])
    long_shared = stats["long_shared"]
    salient_shared = stats["salient_shared"]
    salient_containment = float(stats["salient_containment"])
    salient_long_shared = stats["salient_long_shared"]
    numeric_pairs = stats["numeric_pairs"]
    quantity_pairs = stats["quantity_pairs"]
    duration_pairs = stats["duration_pairs"]
    shared_entities = stats["shared_entities"]
    shared_scientific = stats["shared_scientific"]
    shared_actions = stats["shared_actions"]
    shared_rare = stats["shared_rare"] if rare_terms else set()

    # High-precision cross-publisher product/event lane. Large syndicated body
    # boilerplate can drive whole-body containment down while two genuinely
    # identical product stories share a named actor, an uncommon title object,
    # and several independent source-owned facts. Never use a brand alone.
    if commercial_profile and not same_source and shared_entities:
        # An HTML navigation token ('here') is not a named commercial actor.
        # Shared connective words ('without') are not a concrete product object.
        # Require actor evidence in BOTH original headlines, not a shared byline, date,
        # boilerplate or a capitalized word occurring only somewhere in the page.
        headline_entities = _entity_tokens(str(_value(current, "title", ""))) & _entity_tokens(str(_value(candidate, "title", "")))
        valid_entities = {
            name for name in shared_entities & headline_entities
            if name.casefold() not in {
                "here", "without", "there", "news", "email", "author",
                "facebook", "twitter", "instagram", "subscribe", "contact",
                "advertising", "media", "world", "read", "website",
            }
        }
        common_headline = (left_title & right_title) - generic_headline
        named = {word.casefold() for word in valid_entities}
        objects = {word for word in common_headline if len(word) >= 3 and word.casefold() not in named}
        # Ignore generic commercial-story vocabulary, not the actor/object.
        objects -= {"brand", "brands", "campaign", "marketing", "advertising", "launch", "launches", "news", "new", "makes", "drops"}
        objects = {w for w in objects if w not in _ENTITY_STOP and not _is_generic_identity_term(w)}
        source_tokens = set(_concept_sequence(str(_value(current, "raw_text", "") or "")[:2200]))
        candidate_tokens = set(_concept_sequence(str(_value(candidate, "raw_text", "") or "")[:2200]))
        common_facts = (source_tokens & candidate_tokens) - {w.casefold() for w in common_headline} - named
        if (
            valid_entities and objects and len(common_facts) >= 4 and len(salient_shared) >= 6
            and salient_containment >= 0.22
            and (len(salient_long_shared) >= 3 or len(common_facts) >= 7)
        ):
            return True, (
                "cross-source actor+object+facts fingerprint "
                f"entities={','.join(sorted(valid_entities))} "
                f"objects={','.join(sorted(objects))} facts={len(common_facts)}"
            )

    # Exact Latin binomials are high-information identifiers, but only channels that
    # explicitly enable the scientific-name fingerprint use this lane.
    if scientific_names and shared_scientific:
        scientific_corroborated = bool(shared_actions) or (salient_containment >= 0.32 and len(salient_long_shared) >= 4)
        if scientific_corroborated:
            return True, (
                "scientific-name event fingerprint "
                f"taxa={','.join(sorted(shared_scientific))} actions={','.join(sorted(shared_actions)) or '-'} "
                f"concepts={len(shared)}/{containment:.2f}"
            )

    # Generic subject + method/mechanism lane. It deliberately does not contain names
    # of particular discoveries, scrolls, species or experiments. Rare shared concepts
    # and independent fact anchors provide the corroboration.
    if compound_events:
        corroboration = bool(numeric_pairs or quantity_pairs or duration_pairs) or len(shared_rare) >= 3
        strong_rare = len(shared_rare) >= 4
        if (
            len(salient_shared) >= 4
            and salient_containment >= 0.30
            and len(salient_long_shared) >= 3
            and corroboration
        ) or (
            len(salient_shared) >= 4
            and salient_containment >= 0.35
            and len(salient_long_shared) >= 3
            and strong_rare
            and len(shared_actions) >= 2
        ):
            return True, (
                "compound subject+method+mechanism fingerprint "
                f"concepts={len(shared)}/{containment:.2f} salient={len(salient_shared)}/{salient_containment:.2f} rare={len(shared_rare)} "
                f"numbers={numeric_pairs[:3]} quantities={quantity_pairs[:3]} durations={duration_pairs[:3]}"
            )

        # A proper-name incident skeleton catches heavy rewrites while still requiring
        # multiple independent actions and substantial conceptual overlap.
        if shared_entities and len(shared_actions) >= 2:
            if len(salient_shared) >= 6 and salient_containment >= 0.35 and len(salient_long_shared) >= 4:
                return True, (
                    "named-entity incident fingerprint "
                    f"entities={','.join(sorted(shared_entities))} actions={','.join(sorted(shared_actions))} "
                    f"concepts={len(shared)}/{containment:.2f} salient={len(salient_shared)}/{salient_containment:.2f}"
                )

    # 2.1.4: This broad lane merged unrelated pages sharing social-footer text
    # (Facebook/Flipboard/Email) and, separately, independent AI-agent research.
    # Exact URL/hash and high-precision subject/method lanes above remain active.
    # Generic long phrases and named entities are NEVER sufficient on their own.
    # Keep its shadow telemetry for evaluation instead of blocking new articles.
    # Repeated official public decisions are not new events simply because
    # another source repeats the same date, location and decision. Require
    # shared non-generic terms and matching numerical date to avoid merging
    # different municipalities' decisions.
    if (
        not commercial_profile
        and numeric_pairs
        and len(salient_shared) >= 3
        and len(shared) >= 4
        and "день жалоби" in stats["left"]
        and "день жалоби" in stats["right"]
    ):
        return True, "same dated and located public mourning decision"

    # Proper-name + normalized fact lane is useful globally. Commercial channels use
    # stricter thresholds, selected by their explicit dedupe profile.
    if shared_entities and (quantity_pairs or duration_pairs):
        required_actions = 4 if same_source else 3
        required_shared = 7 if same_source else 6
        min_containment = 0.28
        if commercial_profile:
            required_actions = max(required_actions, 3)
            required_shared = max(required_shared, 8)
            min_containment = 0.32
        if (
            len(shared_actions) >= required_actions
            and len(salient_shared) >= max(4, required_shared - 2)
            and salient_containment >= min_containment
            and len(salient_long_shared) >= 3
        ):
            return True, (
                "entity+fact event fingerprint "
                f"entities={','.join(sorted(shared_entities))} actions={','.join(sorted(shared_actions))} "
                f"concepts={len(shared)}/{containment:.2f} quantities={quantity_pairs[:3]} durations={duration_pairs[:3]}"
            )

    anchor_count = len(quantity_pairs) + len(duration_pairs)
    if (
        anchor_count >= 2
        and len(shared_actions) >= 3
        and len(salient_shared) >= 5
        and salient_containment >= 0.32
        and len(salient_long_shared) >= 4
    ):
        return True, (
            "multi-fact event fingerprint "
            f"actions={','.join(sorted(shared_actions))} concepts={len(shared)}/{containment:.2f} "
            f"quantities={quantity_pairs[:4]} durations={duration_pairs[:3]}"
        )

    # Broad numeric similarity is disabled only by an explicit Commercial / Editorial
    # profile. No channel ID or name is consulted here.
    if (
        not commercial_profile
        and numeric_pairs
        and len(salient_shared) >= 7
        and salient_containment >= 0.34
        and len(salient_long_shared) >= 5
    ):
        return True, (
            "concept+numeric event fingerprint "
            f"concepts={len(shared)}/{containment:.2f} long={len(long_shared)} numbers={numeric_pairs[:3]}"
        )

    return False, (
        f"{reason}; event fingerprint concepts={len(shared)}/{containment:.2f} salient={len(salient_shared)}/{salient_containment:.2f} "
        f"long={len(long_shared)} taxa={','.join(sorted(shared_scientific)) or '-'} "
        f"entities={','.join(sorted(shared_entities)) or '-'} actions={','.join(sorted(shared_actions)) or '-'} "
        f"rare={len(shared_rare)} numbers={numeric_pairs[:3]} quantities={quantity_pairs[:3]} durations={duration_pairs[:3]}"
    )


class EventFingerprintDedupeEngine(SemanticDedupeEngine):
    """Semantic dedupe plus a channel-configured durable published-event ledger."""

    LEDGER_LIMIT = 2000

    def __init__(self, store):
        super().__init__(store)
        self._ensure_ledger()

    def _ensure_ledger(self) -> None:
        with self.store.connect() as con:
            con.execute(
                """CREATE TABLE IF NOT EXISTS published_event_ledger(
                    ledger_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    article_id INTEGER NOT NULL,
                    source_id INTEGER NOT NULL DEFAULT 0,
                    published_at TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    raw_text TEXT NOT NULL DEFAULT '',
                    final_text TEXT NOT NULL DEFAULT '',
                    event_summary TEXT NOT NULL DEFAULT '',
                    source_name TEXT NOT NULL DEFAULT '',
                    UNIQUE(channel_id, article_id)
                )"""
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_published_event_ledger_channel_time ON published_event_ledger(channel_id,published_at DESC)"
            )
            con.commit()

    def _sync_ledger(self, channel_id: int, hours: int | None = None) -> None:
        """Backfill visible PUBLISHED rows using this channel's configured history window."""
        if hours is None:
            channel = self.store.get_channel(int(channel_id))
            hours = int(channel.published_dedupe_window_hours if channel else 168)
        hours = max(1, int(hours))
        with self.store.connect() as con:
            con.execute(
                """INSERT OR IGNORE INTO published_event_ledger(
                       channel_id,article_id,source_id,published_at,title,raw_text,final_text,event_summary,source_name
                   )
                   SELECT a.channel_id,a.id,a.source_id,
                          CASE WHEN a.published_at<>'' THEN a.published_at ELSE a.discovered_at END,
                          a.title,a.raw_text,a.final_text,a.event_summary,COALESCE(s.name,'')
                   FROM articles a LEFT JOIN sources s ON s.id=a.source_id
                   WHERE a.channel_id=? AND a.stage='PUBLISHED' AND a.decision<>'DUPLICATE'
                     AND datetime(CASE WHEN a.published_at<>'' THEN a.published_at ELSE a.discovered_at END)>=datetime('now',?)""",
                (int(channel_id), f"-{hours} hours"),
            )
            con.execute(
                "DELETE FROM published_event_ledger WHERE channel_id=? AND datetime(published_at)<datetime('now',?)",
                (int(channel_id), f"-{hours} hours"),
            )
            count = int(con.execute("SELECT COUNT(*) FROM published_event_ledger WHERE channel_id=?", (int(channel_id),)).fetchone()[0])
            if count > self.LEDGER_LIMIT:
                con.execute(
                    """DELETE FROM published_event_ledger
                       WHERE ledger_id IN (
                           SELECT ledger_id FROM published_event_ledger WHERE channel_id=?
                           ORDER BY datetime(published_at) ASC, ledger_id ASC LIMIT ?
                       )""",
                    (int(channel_id), count - self.LEDGER_LIMIT),
                )
            con.commit()

    def sync_all_published_ledger(self) -> int:
        total = 0
        for channel in self.store.list_channels(enabled_only=False):
            channel_id = int(channel["id"] if not hasattr(channel, "id") else channel.id)
            channel_cfg = self.store.get_channel(channel_id)
            hours = int(channel_cfg.published_dedupe_window_hours if channel_cfg else 168)
            self._sync_ledger(channel_id, hours)
        with self.store.connect() as con:
            total = int(con.execute("SELECT COUNT(*) FROM published_event_ledger").fetchone()[0])
        return total

    def record_published(self, article_id: int) -> None:
        row = self.store.get_article(article_id)
        if row is None or str(row["stage"]) != str(Stage.PUBLISHED):
            return
        channel_id = int(row["channel_id"])
        channel_cfg = self.store.get_channel(channel_id)
        hours = int(channel_cfg.published_dedupe_window_hours if channel_cfg else 168)
        self._sync_ledger(channel_id, hours)
        # Only a committed Telegram delivery can enter durable event memory.
        try:
            from .event_memory import record_committed_event
            record_committed_event(self.store, article_id)
        except Exception as exc:
            event("dedupe", "2.2.25 event-memory write failed", level=30,
                  channel_id=channel_id, article_id=article_id, detail=str(exc)[:600])

    def _ledger_candidates(self, channel_id: int, article_id: int, hours: int) -> list[Any]:
        self._sync_ledger(channel_id, hours)
        with self.store.connect() as con:
            return con.execute(
                """SELECT l.article_id AS id,l.channel_id,l.source_id,l.title,l.raw_text,l.final_text,l.event_summary,
                          l.source_name,l.published_at,'PUBLISHED' AS stage,'PUBLISH' AS decision,
                          COALESCE(a.canonical_source_url,'') AS canonical_source_url,
                          COALESCE(a.source_url,'') AS source_url,
                          COALESCE(a.source_published_at,'') AS source_published_at
                   FROM published_event_ledger AS l LEFT JOIN articles AS a ON a.id=l.article_id
                   WHERE l.channel_id=? AND l.article_id<>?
                   ORDER BY datetime(l.published_at) DESC,l.ledger_id DESC LIMIT ?""",
                (int(channel_id), int(article_id), self.LEDGER_LIMIT),
            ).fetchall()

    def _record_shadow_candidates(self, current: Any, candidates: list[Any], *, context: str) -> int:
        current_id = int(current["id"]); channel_id = int(current["channel_id"]); current_source = int(current["source_id"] or 0)
        ranked: list[tuple[float, str, Any, dict[str, Any]]] = []
        for candidate in candidates:
            candidate_source = int(candidate["source_id"] or 0)
            if current_source and candidate_source and current_source == candidate_source:
                continue
            try:
                if str(candidate["decision"]) == str(Decision.DUPLICATE):
                    continue
            except Exception:
                pass
            stats = _fingerprint_stats(current, candidate)
            score, confidence = _shadow_cluster_score(stats)
            if score < 45.0 or len(stats["salient_shared"]) < 3:
                continue
            if not (stats["shared_entities"] or stats["shared_actions"] or stats["quantity_pairs"] or stats["duration_pairs"] or len(stats["salient_shared"]) >= 6):
                continue
            ranked.append((score, confidence, candidate, stats))
        if not ranked:
            return 0
        ranked.sort(key=lambda item: item[0], reverse=True)
        stamp = now_iso(); recorded = 0
        with self.store.connect() as con:
            for score, confidence, candidate, stats in ranked[:3]:
                candidate_id = int(candidate["id"])
                features = {
                    "containment": round(float(stats["containment"]), 4),
                    "salient_containment": round(float(stats["salient_containment"]), 4),
                    "shared_concepts": len(stats["shared"]),
                    "shared_salient": len(stats["salient_shared"]),
                    "entities": sorted(stats["shared_entities"]),
                    "actions": sorted(stats["shared_actions"]),
                    "rare": sorted(stats["shared_rare"])[:12],
                    "numeric_pairs": list(stats["numeric_pairs"][:4]),
                    "quantity_pairs": list(stats["quantity_pairs"][:4]),
                    "duration_pairs": list(stats["duration_pairs"][:4]),
                }
                reason = (f"shadow same-event candidate score={score:.2f}; salient={len(stats['salient_shared'])}/"
                          f"{float(stats['salient_containment']):.2f}; entities={','.join(sorted(stats['shared_entities'])) or '-'}; "
                          f"actions={','.join(sorted(stats['shared_actions'])) or '-'}")
                con.execute(
                    """INSERT INTO dedupe_shadow_candidates(channel_id,article_id,candidate_article_id,context,score,confidence,reason,features_json,observed_at)
                       VALUES(?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(article_id,candidate_article_id,context) DO UPDATE SET
                         score=excluded.score,confidence=excluded.confidence,reason=excluded.reason,features_json=excluded.features_json,observed_at=excluded.observed_at""",
                    (channel_id,current_id,candidate_id,str(context),float(score),str(confidence),reason,
                     json.dumps(features,ensure_ascii=False,separators=(",",":"),default=str),stamp),
                )
                recorded += 1
        if recorded:
            top = ranked[0]
            event("dedupe", "RC106 shadow cluster candidate", channel_id=channel_id, article_id=current_id,
                  candidate_article_id=int(top[2]["id"]), score=float(top[0]), confidence=str(top[1]), context=str(context), blocked=False)
        return recorded

    def _find_duplicate(self, article_id: int, *, published_only: bool = False) -> DedupeResult:
        current = self.store.get_article(article_id)
        if current is None:
            raise KeyError(article_id)
        channel_id = int(current["channel_id"])
        channel = self.store.get_channel(channel_id)
        # 2.3.33: a concrete finished mission milestone has a deterministic
        # source-owned identity. Check the durable *published* ledger before
        # legacy per-article event memory can treat a recap as a new update.
        # No brand-only block, and no change to Telegram UNKNOWN handling.
        if channel is not None and channel.mode == ChannelMode.EDITORIAL:
            from .mission_milestone_2333 import (
                mission_milestone_key_2333, mission_milestone_same_event_2333,
            )
            mission_key = mission_milestone_key_2333(current)
            if mission_key:
                hours = max(24, int(channel.published_dedupe_window_hours or 24))
                for previous in self._ledger_candidates(channel_id, int(article_id), hours):
                    if mission_milestone_key_2333(previous) != mission_key:
                        continue
                    same, why = mission_milestone_same_event_2333(current, previous)
                    if same:
                        return DedupeResult("DUPLICATE", int(previous["id"]), why)
        # Narrow live-replay identities use the committed ledger before any
        # older fuzzy UPDATE early return. Never use rejected/READY anchors.
        if channel_id == 3 and channel is not None and channel.mode == ChannelMode.MONITORING:
            from .editorial_integrity_2377 import find_committed_duplicate
            match = find_committed_duplicate(self.store, current)
            if match:
                return DedupeResult("DUPLICATE", match[0], match[1])
        if channel is not None and channel.mode == ChannelMode.MONITORING:
            from .regional_daily_event_231 import daily_signature_2411, aggregate_relation_2410
            if daily_signature_2411(current):
                from .editorial_live_2339 import recent_committed_daily_duplicate_2411
                prior = recent_committed_daily_duplicate_2411(self.store, channel_id, article_id, current,
                    window_hours=int(channel.published_dedupe_window_hours))
                if prior:
                    return DedupeResult("DUPLICATE",prior,"2.4.11 source-owned committed daily aggregate")
        # 2.2.25: confirmed source-grounded event memory precedes broad
        # similarity; a material count update must not be hidden by dedupe.
        try:
            from .event_memory import find_published_event
            memory_match = find_published_event(self.store, current)
            if memory_match.relation == "DUPLICATE":
                from .monitoring_event_update_237 import material_monitoring_update_237
                prior = (self.store.get_article(memory_match.prior_article_id)
                         if channel is not None and channel.mode == ChannelMode.MONITORING
                         and memory_match.prior_article_id is not None else None)
                if prior is not None and "2373 cumulative" not in memory_match.reason and material_monitoring_update_237(current, prior):
                    event("dedupe", "2.3.7 material event update protected",
                          channel_id=channel_id, article_id=article_id,
                          prior_article_id=memory_match.prior_article_id)
                else:
                    return DedupeResult(
                        "DUPLICATE", memory_match.prior_article_id,
                        "2.2.25 event-memory: " + memory_match.reason,
                    )
            if memory_match.relation == "UPDATE":
                if str(current["event_key"] or "") != memory_match.event_id:
                    self.store.update_article(article_id, event_key=memory_match.event_id)
                event("dedupe", "2.2.25 material event update admitted",
                      channel_id=channel_id, article_id=article_id,
                      prior_article_id=memory_match.prior_article_id,
                      event_id=memory_match.event_id)
                return DedupeResult("SINGLE", None, "2.2.25 source-confirmed event update")
        except Exception as exc:
            event("dedupe", "2.2.25 event-memory read failed", level=30,
                  channel_id=channel_id, article_id=article_id, detail=str(exc)[:600])
        if channel is not None:
            # 2.2.4: one post per named initiative per channel window (channel setting).
            initiative = find_initiative_duplicate(self.store, current, channel)
            if initiative is not None:
                return DedupeResult("DUPLICATE", initiative[0], initiative[1])
        configured_hours = int(channel.dedupe_window_hours if channel else 72)
        published_hours = int(channel.published_dedupe_window_hours if channel else 168)
        hours = max(1, published_hours if published_only else configured_hours)

        if published_only:
            candidates = self._ledger_candidates(channel_id, article_id, hours)
        else:
            candidates = self._candidate_rows(channel_id, int(article_id), hours)

        if channel_id == 3 and not published_only:
            from .regional_incident_2373 import cumulative
            from .dedupe_eligible_winner_2353 import eligible_event_anchor_2353
            ready = [r for r in candidates if str(r["stage"]) == "READY" and str(r["decision"]) == "PUBLISH"
                     and str(r["blocked_by"] or "") in ("", "NONE")
                     and str(r["final_text"] or "").strip()
                     and eligible_event_anchor_2353(channel, current, r)
                     and not self.store.delivery_journal(int(r["id"]))]
            relation, prior = cumulative(current, ready)
            if relation == "DUPLICATE" and prior is not None:
                return DedupeResult("DUPLICATE",int(prior["id"]),"2373 cumulative READY regional incident facts")
        scientific_names = bool(channel.dedupe_scientific_names) if channel else False
        compound_events = bool(channel.dedupe_compound_events) if channel else False
        rare_terms = bool(channel.dedupe_rare_terms) if channel else False
        commercial_profile = bool(channel and channel.dedupe_profile == DedupeProfile.COMMERCIAL_EDITORIAL)

        best_id = 0
        best_strength = -1.0
        best_summary = ""
        for candidate in candidates:
            if channel_id == 3 and channel is not None and channel.mode == ChannelMode.MONITORING:
                from .regional_integrity_2378 import distinct_event_reason
                if distinct_event_reason(current, candidate):
                    continue
            from .compilation_2375 import compilation_reason
            if compilation_reason(candidate):
                continue
            # 2.3.53: unpublished/rejected/short material cannot act as a
            # same-event winner. Published receipts remain valid history.
            # Prefer a materially richer currently eligible source over an
            # uncommitted, shorter candidate (prepublish protects final sends).
            if channel is not None and channel.mode == ChannelMode.MONITORING and not published_only:
                from .dedupe_eligible_winner_2353 import eligible_event_anchor_2353
                if not eligible_event_anchor_2353(channel, current, candidate):
                    continue
            try:
                # A rejected/expired article is not an authoritative published
                # event; comparing it as a canonical source silences new news.
                if str(candidate["decision"]) in {str(Decision.DUPLICATE), str(Decision.REJECT)}:
                    continue
            except Exception:
                pass
            if channel is not None and channel.mode == ChannelMode.MONITORING:
                # Only an eligible READY or delivered candidate can suppress a
                # newly identified source-side event; other work stays intact.
                if str(candidate["stage"]) in {"READY", "PUBLISHED"} and str(candidate["decision"]) == "PUBLISH":
                    from .event_memory import regional_relation_2372
                    if regional_relation_2372(current, candidate) == "DUPLICATE":
                        return DedupeResult("DUPLICATE", int(candidate["id"]), "2.3.72 verified regional event identity")
                from .monitoring_event_update_237 import material_monitoring_update_237
                update_reason = material_monitoring_update_237(current, candidate)
                if update_reason:
                    continue
                if channel_id == 3 and str(candidate["stage"]) in {"READY", "PUBLISHED"} and str(candidate["decision"]) == "PUBLISH":
                    from .regional_integrity_2376 import study_duplicate
                    if study_duplicate(current, candidate):
                        return DedupeResult("DUPLICATE", int(candidate["id"]), "2376 source-confirmed study recap")
            # Material new confirmed aggregate facts are updates, not same
            # event replays; skip older-family fuzzy matcher for this pair.
            from .regional_daily_event_231 import regional_daily_relation
            daily_relation = regional_daily_relation(current, candidate)
            if daily_relation == "UPDATE":
                continue
            if daily_relation == "DUPLICATE":
                return DedupeResult(
                    "DUPLICATE", int(candidate["id"]),
                    "2.2.31 original-source daily regional event identity",
                )
            # Fail open for distinct dated regional reports: generic similarity
            # must not overrule concrete source-owned day/count differences.
            from .regional_daily_event_231 import regional_daily_facts, daily_signature_2411
            if (regional_daily_facts(current) and regional_daily_facts(candidate)) or (daily_signature_2411(current) and daily_signature_2411(candidate)):
                continue
            same, match_reason = event_fingerprint_same_event(
                current, candidate,
                scientific_names=scientific_names,
                compound_events=compound_events,
                rare_terms=rare_terms,
                commercial_profile=commercial_profile,
                monitoring_profile=bool(channel and channel.mode == ChannelMode.MONITORING),
            )
            if same:
                return DedupeResult("DUPLICATE", int(candidate["id"]), match_reason)
            stats = _fingerprint_stats(current, candidate)
            validated, validated_reason = _validated_cluster_same_event(
                stats, commercial_profile=commercial_profile
            )
            if validated:
                try:
                    self._record_shadow_candidates(
                        current, [candidate], context="prepublish" if published_only else "pre_ai"
                    )
                except Exception:
                    pass
                event(
                    "dedupe", "RC107 validated shadow cluster activated",
                    channel_id=channel_id, article_id=article_id,
                    candidate_article_id=int(candidate["id"]), reason=validated_reason,
                    published_only=bool(published_only),
                )
                return DedupeResult("DUPLICATE", int(candidate["id"]), validated_reason)
            if published_only:
                strength = float(stats["containment"]) * 10.0 + len(stats["shared"]) + 4.0 * len(stats["shared_entities"]) + 8.0 * len(stats["shared_scientific"]) + 1.5 * len(stats["shared_rare"])
                if strength > best_strength:
                    best_strength = strength
                    best_id = int(candidate["id"])
                    best_summary = (
                        f"concepts={len(stats['shared'])}/{float(stats['containment']):.2f} "
                        f"entities={','.join(sorted(stats['shared_entities'])) or '-'} "
                        f"taxa={','.join(sorted(stats['shared_scientific'])) or '-'} "
                        f"rare={len(stats['shared_rare'])}"
                    )

        try:
            self._record_shadow_candidates(current, list(candidates), context="prepublish" if published_only else "pre_ai")
        except Exception as exc:
            event("dedupe", "RC106 shadow cluster recording failed", level=30, channel_id=channel_id, article_id=article_id, detail=str(exc)[:800])
        if published_only:
            event(
                "publish", "prepublish event trace single", channel_id=channel_id, article_id=article_id,
                nearest_published_article_id=best_id, nearest=best_summary or "none",
            )
        return DedupeResult("SINGLE", None, "no confirmed same event")


class SemanticGuardedPublisher(_BaseSemanticGuardedPublisher):
    def publish_one(self, article_id: int, heartbeat=None) -> str:
        # A READY article prepared under an older policy is not permission to
        # publish. Recheck original source before a Telegram send.
        article = self.store.get_article(article_id)
        if article is not None:
            channel = self.store.get_channel(int(article["channel_id"]))
            if channel is not None:
                from .compilation_2375 import compilation_reason
                veto_2375 = compilation_reason(article)
                if not veto_2375 and channel.id == 3 and channel.mode == ChannelMode.MONITORING:
                    from .regional_integrity_2376 import source_reason
                    veto_2375 = source_reason(article)
                if (veto_2375 and str(article["stage"]) == str(Stage.READY)
                        and str(article["decision"]) == str(Decision.PUBLISH)
                        and not self.store.delivery_journal(article_id)
                        and self.store.publication_guard(article_id)[0]):
                    self.store.reject_editorial_article(article_id, veto_2375)
                    event("editorial", "source rejected before publication dedupe 2375/2376",
                          channel_id=int(article["channel_id"]), article_id=article_id, reason=veto_2375)
                    return veto_2375
                from .monitoring_live_now import live_now_exclusion
                veto = live_now_exclusion(channel, article)
                if veto and veto.endswith("_2430"):
                    # No new veto of irreversible or uncertain delivery.
                    journal = self.store.delivery_journal(article_id)
                    protected = str(journal.get("state") or "") in {"SENDING","UNKNOWN","ACKNOWLEDGED","COMMITTED"} or bool((self.store.telegram_delivery_state(article_id) or {}).get("media_message_ids"))
                    if protected:
                        veto = live_now_exclusion(channel, article, include_final_facts=False)
                if veto:
                    self.store.reject_editorial_article(article_id, "MONITORING_PREPUBLISH_VETO: " + veto)
                    event("editorial", "monitoring final source veto",
                          channel_id=int(article["channel_id"]), article_id=article_id,
                          reason=veto)
                    return "MONITORING_PREPUBLISH_VETO"
        result = super().publish_one(article_id, heartbeat=heartbeat)
        if result == "PUBLISHED" and isinstance(self.semantic_dedupe, EventFingerprintDedupeEngine):
            try:
                self.semantic_dedupe.record_published(article_id)
            except Exception as exc:
                event("publish", "published ledger record failed", level=30, article_id=article_id, detail=str(exc)[:800])
        return result


__all__ = [
    "EventFingerprintDedupeEngine",
    "SemanticGuardedPublisher",
    "event_fingerprint_same_event",
]
