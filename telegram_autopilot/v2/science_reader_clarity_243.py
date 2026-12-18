"""Fail-closed, high-precision reader-first sentinel for general science news.

This deliberately only checks patterns that are reliably harmful without trying to
judge scientific importance from keywords. All semantic rewrites stay source-grounded
in the existing final editor; this gate adds NO paid AI calls.
"""
from __future__ import annotations

import re

_VAGUE_EXPERIMENT_LEAD = re.compile(
    r"^\s*[«“\"']?\s*(?:автор(?:и|ка)?|учасник(?:и)?)\s+"
    r"(?:експерименту|дослідження|статті|роботи)\b",
    re.IGNORECASE,
)
_ACRONYM = re.compile(r"(?<![A-Za-z])([A-Z]{3,7})(?![A-Za-z])")
_FAMILIAR = {
    "NASA", "ESA", "CERN", "IEEE", "MIT", "IBM", "WHO", "UNESCO",
    "GPT", "HTML", "HTTP", "HTTPS", "USB", "GPU", "CPU", "DNA",
    "RNA", "OLED", "GPS", "COVID", "UFO", "ISS", "USA", "USDT",
    "AMD", "NVIDIA", "ASUS", "INTEL", "ARM", "SSD", "RAM", "DDR",
    "API", "BYD", "SSH", "FPS", "VRAM",
}
_SIMPLE_EXPLANATION = re.compile(
    r"^\s*(?:"
    r"(?:[-—–:]\s*(?:це|система|технологія|метод|спосіб|"
    r"модель|інструмент|програма|пристрій)\b[^.!?]{0,115}"
    r"(?:що|який|яка|для|щоб|дозволяє|показує|визначає|порівнює))"
    r"|(?:\(\s*[а-яіїєґА-ЯІЇЄҐ][^).!?]{8,90}\s*\))"
    r")",
    re.IGNORECASE,
)
_FINDING = re.compile(
    r"\b(?:виявил\w*|з'ясува\w*|з’ясува\w*|"
    r"довел\w*|спростува\w*|підтвердил\w*|"
    r"показал\w*|встановил\w*)\b", re.IGNORECASE
)


def science_plain_language_issue(text: str) -> str:
    """Return an actionable reason for certain abstract, empty news openings.

    Only targeted general-science channels use this, both when final-editing and
    just before Telegram.  False-confidence semantic 'understanding' scores are
    intentionally avoided: source quality and factual QA are independently enforced.
    """
    body = str(text or "").strip()
    first = re.split(r"(?<=[.!?])\s+|\n+", body, maxsplit=1)[0].strip()
    if _VAGUE_EXPERIMENT_LEAD.search(first) and not _FINDING.search(first):
        return (
            "SCIENCE_READER_LEAD: безіменний «автор експерименту» описує "
            "процес замість суті відкриття. Почни з підтвердженого результату "
            "і поясни значення простими словами."
        )
    # Opaque Latin acronyms are not self-explanatory to general readers.
    # Familiar names stay; niche methods require a plain role on first mention.
    explained = set()
    for match in _ACRONYM.finditer(body):
        acronym = match.group(1)
        if acronym in _FAMILIAR or acronym in explained or acronym in {'II','III','IV','VII','VIII','XII','XIII'}:
            continue
        explanation = body[match.end():match.end() + 140]
        # Reader understands the role when a real Ukrainian description is
        # immediately before the acronym, not only in parentheses afterwards.
        preceding = body[max(0,match.start()-95):match.start()]
        before = bool(re.search(r"(?iu)\b(?:веб[ -]?сервер\w*|серверн\w*\s+програм\w*|систем\w*\s+керування\s+веб[ -]?сайт\w*|протокол\w*\s+передавання\s+даних)\s+(?:Microsoft\s+)?(?:\(\s*)?$", preceding))
        # A descriptive Ukrainian expansion before parentheses, or an explicit
        # product/model identifier, explains the role without a second acronym gloss.
        parenthetical = bool(re.search(r'(?iu)\b(?:міністерств\w*|агентств\w*|управлінн\w*|адміністрац\w*|служб\w*|фермент\w*|дохід|доход\w*|показник\w*|систем\w*|технолог\w*|протокол\w*|регулятор\w*|випромінюван\w*)\s*(?:[а-яіїєґ’\-]{2,}\s+){0,6}\($',preceding)
                             and re.match(r'(?:-\d+)?\)',explanation))
        model_name = bool(re.search(r'(?iu)\b(?:модел\w*|набор\w*|набір|пристро\w*|перехоплювач\w*|систем\w*|фермент\w*)\s*$',preceding)
                          and (re.match(r'-\d+\b',explanation) or re.match(r'\s+(?:\d+|[A-Z][a-z]+)\b',explanation)))
        if not before and not parenthetical and not model_name and not _SIMPLE_EXPLANATION.search(explanation):
            return (
                "SCIENCE_READER_ACRONYM: невідоме скорочення " + acronym +
                " без пояснення зрозумілою мовою. Поясни його функцію "
                "лише за SOURCE або прибери назву."
            )
        explained.add(acronym)
    return ""


ACRONYM_GUIDANCE_2375 = ("На першій згадці кожного незнайомого латинського скорочення дай коротке пояснення українською в дужках, лише за SOURCE. "
    "Наприклад, якщо джерело пояснює призначення NAND, CVE або SPARC, передай його простими словами. "
    "Не вигадуй розшифрування; якщо назва необов’язкова, використовуй підтверджений опис без скорочення. "
    "Не вилучай істотний ідентифікатор, якщо це змінить факт.")
