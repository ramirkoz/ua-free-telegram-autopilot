"""2.3.47: source-grounded result completeness for long research articles.

A source describing a controlled study must not become an empty methods-only
Telegram post. This supplements, rather than replaces, fact/claim validation.
No new AI call, no source retrieval, no inferred conclusions. Fail closed only
when the evidence and methods-only presentation are both highly explicit.
"""
from __future__ import annotations

import re
from typing import Any

_TITLE_RESEARCH = re.compile(
    r"(?iu)\b(?:research|scientific|scientists?|study|studies|psychology|psychologists?|"
    r"neuroscience|experiment|clinical|trial|дослідженн\w*|науков\w*|"
    r"експеримент\w*|психолог\w*|вчен\w*)\b"
)
_SOURCE_METHOD = re.compile(
    r"(?i)\b(?:participants|students|subjects|experiment|control group|"
    r"randomly assigned|randomized trial)\b"
)
_SOURCE_FINDING = re.compile(
    r"(?i)\b(?:found(?:\s+no)?|reported\s+(?:higher|lower)|"
    r"showed|revealed|indicated|increased|decreased|"
    r"significant differences|not statistically significant|"
    r"no (?:evidence|effect|difference)|provided evidence favoring)\b"
)
_SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+(?=[A-ZА-ЯІЇЄҐ“«])")
_METHODS_UA = re.compile(
    r"(?iu)\b(?:експеримент\w*|дослід\w*|студент\w*|"
    r"учасник\w*|лаборатор\w*|рандомізован\w*)\b"
)
_DIRECTION_UA = re.compile(
    r"(?iu)\b(?:виявил\w*|виявлял\w*|знайшл\w*|довел\w*|"
    r"показал\w*|засвідчил\w*|встановил\w*|"
    r"зросл\w*|зростал\w*|підвищил\w*|посилил\w*|"
    r"знизил\w*|знижувал\w*|зменшил\w*|послабил\w*|послаблювал\w*|"
    r"відрізнял\w*|змінювал\w*|змінил\w*|змін\w*|залишал\w*|сповільню\w*|реагу\w*|пов.язал\w*|вважа\w*|підказу\w*|"
    r"помітніш\w*|вищ\w*|нижч\w*|частіш\w*|рідш\w*|"
    r"покращил\w*|не\s+вдалося|не\s+продемонстрував\w*|"
    r"впливал\w*|не\s+вплинул\w*|зменшував\w*|посилював\w*|полегшував\w*)\b"
)
_MEASURE_UA = re.compile(
    r"(?iu)\b(?:агресі\w*|емпаті\w*|гнів\w*|злост\w*|емоці\w*|почутт\w*|дистрес\w*|"
    r"ставленн\w*|поведінк\w*|тривож\w*|страх\w*|"
    r"відмінност\w*|різниц\w*|показник\w*|оцінк\w*|"
    r"рівн\w*|частот\w*|ризик\w*|пам.?ят\w*|"
    r"запам.?ят\w*|уваг\w*|відчутт\w*|"
    r"гачк\w*|мелоді\w*|фраз\w*|слухач\w*|"
    r"реакці\w*|активніст\w*|активност\w*|мозк\w*|серцебитт\w*|серц\w*|ритм\w*|рух\w*|ходьб\w*|ходил\w*|збудж\w*|вподобан\w*|інформаці\w*|погляд\w*|фіксаці\w*|самопочутт\w*|симптом\w*|"
    r"навчанн\w*|планарі\w*|сил\w*|витриваліст\w*|м.яз\w*|присіданн\w*|"
    r"продуктивн\w*|статистичн\w*)\b"
)


def _field(article: Any, key: str) -> str:
    try:
        return str(article[key] or "")
    except (KeyError, IndexError, TypeError):
        return str(getattr(article, key, "") or "")


def source_study_findings_2347(article: Any) -> tuple[str, ...]:
    """Extract at most 3 verbatim, early study-outcome sentences.

    With long review articles, standard relevance-scored evidence packs may
    capture sampling/methodology but omit measured results entirely.
    """
    title = _field(article, "title")
    raw = _field(article, "raw_text")
    if (len(raw) < 3000 or not _TITLE_RESEARCH.search(title)
            or not _SOURCE_METHOD.search(raw[:14000])):
        return ()
    sentences = _SENTENCE_BREAK.split(" ".join(raw[:14000].split()))
    found: list[str] = []
    for sentence in sentences:
        sentence = sentence.strip()
        if (50 <= len(sentence) <= 440
                and _SOURCE_FINDING.search(sentence)
                and sentence not in found):
            found.append(sentence)
    if len(found) < 2:
        return ()
    # An overview may first cover brief anger spikes and only later establish
    # that a longer randomized experiment found no lasting difference.
    # Keep the first measured finding, and pin the first important null result
    # as a separate, source-verbatim piece of evidence when it exists.
    chosen = [found[0]]
    null_results = [
        sentence for sentence in found[1:]
        if re.search(
            r"(?i)\b(?:no statistically significant|not statistically significant|"
            r"no significant|no evidence|none survived|absence of an effect|"
            r"no detrimental impact)\b", sentence
        )
    ]
    if null_results:
        chosen.append(null_results[0])
    for sentence in found[1:]:
        if len(chosen) >= 3:
            break
        if sentence not in chosen:
            chosen.append(sentence)
    return tuple(chosen)


# 2.3.87: do not count a different study's outcome as this sample's outcome.
# High-precision English source / Ukrainian output lane for emotional outcomes.
_SAMPLE_EN_2387 = re.compile(r"(?i)\b(\d{2,4})\s+(?:outpatients|patients|participants|adults|students|volunteers|subjects)\b")
_SAMPLE_UA_2387 = re.compile(r"(?iu)(?<!\d)(\d{1,3}(?:[ \u00a0\u202f]\d{3})|\d{2,4})\s+(?:(?:амбулаторн\w*|доросл\w*|здоров\w*|італійськ\w*)\s+){0,2}(?:пацієнт\w*|учасник\w*|студент\w*|добровольц\w*|людин\w*|людей|доросл\w*)\b")
_EMOTION_EN_2387 = re.compile(r"(?i)\b(?:negative emotions|negative feelings|positive emotions|positive feelings|positive ones)\b")
_EFFECT_EN_2387 = re.compile(r"(?i)\b(?:lowered|reduced|decreased|raised|increased|eased|improved|no better|no significant)\b")
_EMOTION_UA_2387 = re.compile(r"(?iu)\b(?:емоці\w*|почутт\w*|переживан\w*|дистрес\w*)\b")
_EFFECT_UA_2387 = re.compile(r"(?iu)\b(?:зменш\w*|зниз\w*|послаб\w*|зниж\w*|підвищ\w*|посил\w*|покращ\w*|зрост\w*|полегш\w*|не\s+(?:кращ\w*|ефективніш\w*|відрізня\w*))\b")


def _sample_results_2387(article: Any) -> dict[str, tuple[str, ...]]:
    raw = _field(article, "raw_text")[:14000]
    if not _TITLE_RESEARCH.search(_field(article, "title")):
        return {}
    sentences = _SENTENCE_BREAK.split(" ".join(raw.split()))
    found = {}
    for i, sentence in enumerate(sentences):
        sample = _SAMPLE_EN_2387.search(sentence)
        if not sample or not re.search(r"(?i)\b(?:experiment|trial|study|tested)\b", sentence):
            continue
        results = []
        for following in sentences[i:i+5]:
            other = _SAMPLE_EN_2387.search(following)
            if other and other.group(1) != sample.group(1):
                break
            if (_EMOTION_EN_2387.search(following) and _EFFECT_EN_2387.search(following)) or (results and re.search(r"(?i)\b(?:no better than|no more effective than|not more effective than)\b", following)):
                results.append(following)
        if results:
            found[sample.group(1)] = tuple(results[:2])
    return found


def sample_result_missing_2387(article: Any, final: str) -> str:
    samples = _sample_results_2387(article)
    if not samples:
        return ""
    # Each named sample owns the text up to the next named sample. A generic
    # change of perspective or a later survey about stress is not its result.
    text = str(final or "")
    markers = list(_SAMPLE_UA_2387.finditer(text))
    for i, marker in enumerate(markers):
        if re.sub(r"\s+", "", marker.group(1)) not in samples:
            continue
        segment = text[marker.start():markers[i+1].start() if i+1 < len(markers) else len(text)]
        if not any(_EMOTION_UA_2387.search(s) and _EFFECT_UA_2387.search(s)
                   for s in _SENTENCE_BREAK.split(" ".join(segment.split()))):
            return "STUDY_SAMPLE_RESULT_MISSING_2387: для наведеної вибірки " + marker.group(1) + " немає власного результату про емоції"
    return ""


def study_results_guidance_2347(article: Any) -> str:
    findings = source_study_findings_2347(article)
    sample_results = _sample_results_2387(article)
    if not findings and not sample_results:
        return ""
    findings = tuple(dict.fromkeys([*(q for qs in sample_results.values() for q in qs), *findings]))[:8]
    quotes = "\n".join(f"- SOURCE RESULT {i}: {s}" for i, s in enumerate(findings, 1))
    return (
        "ДЖЕРЕЛЬНІ РЕЗУЛЬТАТИ ДОСЛІДЖЕНЬ (дослівні фрагменти ORIGINAL SOURCE, "
        "НЕ готовий пост):\n"
        + quotes
        + "\nОБОВ'ЯЗКОВО: якщо описуєш вибірку/метод/тривалість експерименту, "
        "вкажи принаймні ОДИН його конкретний виміряний результат, "
        "об'єкт оцінювання та напрям/відсутність ефекту. "
        "Не підміняй результат фразою «вплив неоднозначний», «дослідники "
        "досліджували», «результати обговорювали». Якщо в обсязі 900 символів "
        "бракує місця, прибери другорядну методику, а не висновок. "
        "Передавай суттєві умови й невизначеність природною атрибуцією, без шаблонних застережень. Якщо згадуєш кілька вибірок, кожна має власний результат; не замінюй його висновком іншого дослідження.\n"
    )


def study_results_missing_2347(article: Any, final: str) -> str:
    """Reject only source-proven methods-only study coverage.

    An article without sufficiently verified source findings, or an overview
    that does not try to report the study methodology, is not hard-vetoed.
    """
    sample_issue = sample_result_missing_2387(article, final)
    if sample_issue:
        return sample_issue
    if not source_study_findings_2347(article):
        return ""
    text = str(final or "").strip()
    if not _METHODS_UA.search(text):
        return ""
    for sentence in _SENTENCE_BREAK.split(" ".join(text.split())):
        if _DIRECTION_UA.search(sentence) and _MEASURE_UA.search(sentence):
            return ""
    return "STUDY_RESULTS_MISSING_2347: описано учасників/метод, але не наведено конкретного результату дослідження"
