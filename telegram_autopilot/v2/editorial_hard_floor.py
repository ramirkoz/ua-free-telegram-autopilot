"""Operator P0 source-to-post hard checks (2.2.24).

No model call, channel setting mutation, or inferred second fact.
"""
from __future__ import annotations

import re
from typing import Any


def _v(row: Any, key: str) -> str:
    try:
        return str(row[key] or "")
    except (KeyError, IndexError, TypeError):
        return str(getattr(row, key, "") or "")


_ABBREVIATIONS = re.compile(r"(?iu)\b(?:м|с|вул|просп|ім|обл|р-н|ст|р|грн|тис|млн|п|т|д|ін|тощо)\.(?=\s|$)")
_SENTENCE = re.compile(r"(?s)([^.!?…]+[.!?…]+)(?=\s|$)")
_WORD = re.compile(r"[А-Яа-яІіЇїЄєҐґA-Za-z]{2,}")
_REPEAT_STOP = frozenset("про це також повідомили зазначили й та але що було стали може сьогодні вчора".split())


def facts(text: str) -> tuple[str, ...]:
    """Completed prose sentences, without headings/footer/URL/abbreviations.

    This conservative structural count is a FLOOR, not proof of entailment.
    For a real publication the independent fact-grounding gates remain required.
    """
    body = re.sub(r"https?://\S+|t\.me/\S+", " ", str(text or ""), flags=re.I)
    body = re.sub(r"(?m)^\s*(?:читати\s+у|джерело\s*[:：]|#\w+|[А-ЯІЇЄҐ A-Z]{3,}\s*\|\s*[А-ЯІЇЄҐ A-Z]{3,})[^\n]*$", "", body, flags=re.I)
    body = _ABBREVIATIONS.sub(" ", body)
    # Telegram sources frequently glue completed sentences without a space:
    # "...єВідновлення.Ворог...". This is a segmentation repair, not a fact.
    body = re.sub(r"(?<=[.!?…])(?=[А-ЯІЇЄҐ])", " ", body)
    results = []
    for match in _SENTENCE.finditer(body):
        s = match.group(1).strip(" \n\t•-—🚧⚡️🕯")
        words = _WORD.findall(s)
        if len(words) >= 3 and not s.startswith(("#", "@")):
            results.append(s)
    return tuple(results)


def two_sentence_reason(article: Any, final_text: str | None = None) -> str:
    raw = _v(article, "raw_text")
    # Source headline can only complement the BODY when original raw_text is
    # itself absent; never manufacture support by duplicating title + raw_text.
    source = raw if raw.strip() else _v(article, "title")
    if len(facts(source)) < 2:
        from .monitoring_service_facts import structured_schedule
        if not structured_schedule(article):
            return "EDITORIAL_MIN_TWO_SENTENCES: source"
    if final_text is not None and len(facts(final_text)) < 2:
        return "EDITORIAL_MIN_TWO_SENTENCES: final"
    return ""


_AIR_ALERT = re.compile(
    r"(?iu)\b(?:реактив\w*|мопед(?:и|ів|ами)?|"
    r"бандерол\w*|шахед\w*|бпла|дрон\w*|ппо|"
    r"ракет\w*|літак\w*)\b"
)
_AIR_ROUTE = re.compile(
    r"(?iu)\b(?:лет\w*|вилет\w*|полет\w*|курс\w*|"
    r"кружля\w*|крут\w*|напрям\w*|через|повз|над)\b"
)
_SETTLED = re.compile(r"(?iu)\b(?:загинул\w*|поранен\w*|пошкоджен\w*|зруйнован\w*|ліквідовано|підтвердили\s+наслідки)\b")
_TRAFFIC = re.compile(r"(?iu)\b(?:перекри\w*|обмеж\w*\s+рух\w*|об.?їзд|дорожн\w*\s+робот\w*|віднов\w*\s+рух\w*)\b")
_KIN = re.compile(r"(?iu)\b(?:одна\s+родина|однією\s+родиною|усі\s+(?:троє|три)\s+(?:однієї\s+)?родини)\b")


# A completed official daily battlefield report is not a live aerial alert.
# Require attribution, a completed reporting period and an explicit outcome.
# Never exempt a source containing live movement/alert wording.
def settled_official_summary(article: Any) -> bool:
    original = (_v(article, "raw_text") or _v(article, "title")).casefold()
    original = re.sub(r"https?://\S+", " ", original)
    return bool(re.search(r"\bгенштаб\s+зсу", original)
        and re.search(r"\b(?:минулої\s+доби|минулу\s+добу|попередньої\s+доби)\b", original)
        and re.search(r"\b(?:відбито|відбили)\b.{0,85}\bатак", original)
        and not re.search(r"\b(?:зараз|наразі|щойно|летить|летять|рухається|рухаються|курс(?:ом)?\s+на|повітряна\s+тривога)\b", original))


def source_aerial_reason(article: Any) -> str:
    original = (_v(article, "raw_text") + " " + _v(article, "title")).casefold()
    if (_AIR_ALERT.search(original) and _AIR_ROUTE.search(original)
            and not _SETTLED.search(original) and not settled_official_summary(article)):
        return "MONITORING_UNSETTLED_AERIAL_SOURCE"
    return ""


def fabricated_event_reason(article: Any, final_text: str) -> str:
    original = (_v(article, "raw_text") + " " + _v(article, "title")).casefold()
    outgoing = str(final_text or "").casefold()
    source_reason = source_aerial_reason(article)
    if source_reason:
        return source_reason
    if _AIR_ALERT.search(original) and _AIR_ROUTE.search(original) and _TRAFFIC.search(outgoing) and not _TRAFFIC.search(original):
        return "FACT_UNSUPPORTED_TRAFFIC_CLOSURE"
    if _KIN.search(outgoing) and not _KIN.search(original):
        return "FACT_UNSUPPORTED_GROUP_KINSHIP"
    # A source describing a pair as family cannot extend it to 3 people.
    if re.search(r"\b(?:троє|трьох|три)\b", outgoing) and _KIN.search(outgoing) and not re.search(r"(?iu)\b(?:троє|трьох|три)\b.{0,70}\bродин", original):
        return "FACT_UNSUPPORTED_GROUP_KINSHIP"
    return ""


def dispatch_sentence_reason_2367(article: Any, final_text: str | None = None, *, regional: bool = False) -> str:
    """One complete factual sentence may be enough for a regional dispatch.
    Source content, not punctuation count, goes to the existing selector.
    The final remains subject to independent fact, language and completeness QA.
    """
    if not regional:
        return two_sentence_reason(article, final_text)
    from .monitoring_short_material_2352 import _content_text
    source = _content_text(_v(article, "raw_text") or _v(article, "title"))
    if not re.search(r"[А-Яа-яІіЇїЄєҐґA-Za-z0-9]", source):
        return "MONITORING_CONTEXT_MISSING"
    if final_text is not None and not facts(final_text):
        from .numeric_schedule_2313 import exact_schedule_tail_2368
        if not exact_schedule_tail_2368(_v(article, "raw_text"), final_text):
            return "MONITORING_INCOMPLETE_FINAL_2367"
    return ""
