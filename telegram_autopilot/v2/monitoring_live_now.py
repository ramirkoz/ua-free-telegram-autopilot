from __future__ import annotations

import re
from typing import Any, Mapping

from .domain import ChannelConfig, ChannelMode, Decision

_POLICY_MARKER = "[LIVE_NOW_RC96]"


def _value(row: Mapping[str, Any] | Any, key: str) -> str:
    try:
        value = row[key]
    except Exception:
        value = getattr(row, key, "")
    return str(value or "")


# 2.2.4: weapon/attack vocabulary used across the gate. "КАБ" is matched as a
# whole word so "кабінет"/"кабель" never trigger it.
_WEAPON = (
    r"(?:бпла|дрон\w*|ракет\w*|бандерол\w*|s[- ]?8000|с[- ]?8000|шахед\w*|авіац\w*|реактивн\w*\s+мопед\w*|каб(?:и|ами|ом|ів|ах)?|авіабомб\w*|"
    r"керован\w*\s+авіа\w*|реактив(?:н\w*)?|рсзв|град\w*|артилері\w*|балістик\w*|ланцет\w*|fpv|фпв)"
)
_ATTACK_VERBS = re.compile(
    r"\b(?:закидають|закидують|закидали|гатять|гатили|вдарил\w*|прилеті\w*|приліт\w*|прильот\w*|"
    r"обстрілюють|обстріляли|атакують|атакували|атаковано)\b",
    re.I,
)


def civic_shelter_plan_not_alert_2318(source: str) -> bool:
    """Planned public shelter construction is not an active air-raid notice.

    A quote about where pedestrians could *wait out* a future air raid is
    background, not a current alert. Never exempt text with actual ongoing
    attack, flight, damage or active-alert reporting.
    """
    low = str(source or "").casefold()
    return bool(
        re.search(r"(?iu)\b(?:встановл\w*|облашту\w*|будівництв\w*|"
                  r"будуват\w*|монту\w*)\b", low)
        and re.search(r"(?iu)\b(?:укритт\w*|захисн\w*\s+споруд\w*)\b", low)
        and re.search(r"(?iu)\bперечекати\s+повітрян\w*\s+тривог\w*\b", low)
        and not re.search(
            r"(?iu)\b(?:зараз|щойно|цієї\s+миті|відбій|"
            r"оголосил\w*\s+тривог\w*|тривог\w*\s+оголосил\w*|"
            r"чути\s+вибух\w*|бпла|дрон\w*|шахед\w*|ракет\w*|"
            r"влучан\w*|обстріл\w*|атакувал\w*|пошкоджен\w*)\b",
            low,
        )
    )


def live_now_exclusion(channel: ChannelConfig, article: Any, *, include_final_facts: bool = True) -> str:
    """Reject minute-lived or still-unsettled monitoring events when policy opts in.

    A 15-minute monitoring cycle is not a real-time alert service. The gate rejects
    explicit alerts/movement and first operational reports whose facts are still
    changing. Stable aftermath remains eligible only when the report contains a
    concrete settled result rather than merely saying that an impact occurred.
    """
    if channel.mode != ChannelMode.MONITORING:
        return ""
    rules = str(channel.policy.rejection_rules or "")
    if _POLICY_MARKER not in rules:
        return ""

    # 2.2.10: source-owned municipal editorial veto, independent of AI labels.
    from .monitoring_civic_quality import civic_relevance_exclusion
    civic_reason = civic_relevance_exclusion(channel, article)
    if civic_reason:
        return civic_reason

    # A "jam right now" clip is not a durable news report. This also runs
    # immediately before Telegram send for items left READY by older builds.
    from .traffic_incident_identity import transient_traffic_age_exclusion
    stale_traffic = transient_traffic_age_exclusion(article)
    if stale_traffic:
        return stale_traffic

    low = (_value(article, "title") + "\n" + _value(article, "raw_text")).casefold()
    # 2.3.18: remove only the incidental purpose clause from alert matching.
    # Original source and final text remain untouched.
    if civic_shelter_plan_not_alert_2318(low):
        low = re.sub(
            r"(?iu)\bперечекати\s+повітрян\w*\s+тривог\w*\b",
            "перечекати небезпеку", low,
        )

    # RC99: do not let AI invent a news item from a bare warning such as
    # "Новомиколаївка, уважно". A monitoring item must contain an actual event,
    # action, consequence or scheduled change before it reaches generative AI.
    compact = re.sub(r"\s+", " ", low).strip()
    warning_only = any(token in compact for token in ("уважно", "увага", "важливо", "терміново", "обережно"))
    concrete_context = any(token in compact for token in (
        "пошкод", "зруйн", "поран", "загин", "постраждал", "пожеж", "відключ", "ремонт",
        "віднов", "відкрит", "закрит", "перекрит", "зміни", "авар", "влучан", "обстріл",
        "тривог", "евакуац", "вода", "електро", "газ", "опален", "транспорт", "дорог", "школ",
        "лікар", "допомог", "виплат", "графік", "розклад", "рішення", "засідан", "ярмар", "поді",
    ))
    if warning_only and len(compact) <= 180 and not concrete_context:
        return "Недостатньо контексту: джерело містить лише попередження без події, факту або дії"

    settled_aftermath = any(
        token in low
        for token in (
            "внаслідок нічної атаки", "внаслідок ранкової атаки", "за підсумками атаки",
            "підсумки атаки", "підтвердили наслідки", "внаслідок обстрілу пошкоджено",
            "пошкоджено ", "зруйновано ", "госпіталізовано ", "загинул", "поранен",
            "ліквідацію пожежі завершено", "пожежу ліквідовано", "ліквідували пожеж",
            "завершили ліквідацію", "відновили після", "наслідки атаки за ніч",
        )
    )
    strong_settled_result = bool(
        re.search(r"\b(?:пошкоджено|зруйновано)\b[^.!?]{0,100}\b\d+\b", low, re.I)
        or re.search(r"\b\d+\b[^.!?]{0,80}\b(?:поранен|постраждал|загинул|будин|квартир|авто)\w*", low, re.I)
        or any(token in low for token in (
            "ліквідацію пожежі завершено", "пожежу ліквідовано", "ліквідували пожеж",
            "завершили ліквідацію", "офіційно підтвердили наслідки", "за підсумками атаки",
        ))
    )

    # 03.11 source-only unverified reactive-sound speculation: the AI had
    # invented an aircraft or missile and attributed safety advice to nobody.
    if not strong_settled_result and re.search(
        r"(?iu)\bреактив\w*\b.{0,110}\b(?:чутно|чути)\b|"
        r"\b(?:чутно|чути)\b.{0,110}\bреактив\w*\b",
        compact,
    ):
        return "Непідтверджене повідомлення про звук повітряної загрози без наслідків"

    # 2.3.2: source-owned municipal compensation/how-to text can contain
    # historical weapon + "по українських містах" without reporting a live
    # target/route. Do not let that generic background sentence masquerade as
    # an active threat. Actual route/current-time cues still trigger the gate.
    from .cost_quality_232 import civic_guidance_not_live_alert
    ordinary_civic_guidance = civic_guidance_not_live_alert(low)

    # 2.2.9: a bare weapon+place bulletin such as "Ланцет на ..." is
    # an active alert, even when it omits verbs like "летить" or "рухається".
    # 2.3.23: a reported outcome (a person wounded, a house on fire, a target
    # hit) makes it an aftermath report, not a direction-of-threat signal, even
    # without a count. "Ланцет на Оріхів" has no outcome and stays blocked.
    reported_outcome = bool(re.search(
        r"\b(?:поранен\w*|загинул\w*|загибл\w*|постраждал\w*|травмован\w*|госпіталізован\w*|"
        r"пошкоджен\w*|зруйнован\w*|знищен\w*|уражен\w*|уразил\w*|спалахну\w*|загорів\w*|загорі[вл]\w*|"
        r"ліквідува\w*|врятува\w*|евакуюва\w*)\b", compact, re.I))
    if not ordinary_civic_guidance and not strong_settled_result and not reported_outcome and re.search(
        rf"\b{_WEAPON}\b[^.!?\n]{{0,28}}\b(?:на|по|у|в|над|біля|поблизу|до|"
        rf"в\s+бік|у\s+напрямку|напрямку)\b\s+\S+", compact, re.I
    ):
        return "Оперативний сигнал про напрямок військової загрози, а не завершена новина"

    hard_unfolding_patterns = (
        r"\b(зараз|наразі|прямо\s+зараз|цієї\s+миті|у\s+ці\s+хвилини)\b.{0,140}\b(палає|горить|пожеж\w*|вибух\w*|дим\w*|задимлен\w*|летить|рухаєть\w*|загроз\w*)",
        r"\b(щойно|тільки\s+що|кілька\s+хвилин\s+тому)\b.{0,160}\b(пролетів|побачили|зафіксували|вибух\w*|загоріл\w*|палає|горить|атак\w*|удар\w*)",
        r"\b(пролунал\w*|чутно|чути)\b.{0,100}\bвибух\w*",
        r"\b(видно|помітили)\b.{0,100}\b(дим|задимлен\w*|пожеж\w*|полум.?я)",
        r"\bпопередньо\b.{0,180}\b(удар|влучан|постраждал|загибл|пошкоджен|атак|обійшл)\w*",
    )
    if any(re.search(pattern, low, re.I) for pattern in hard_unfolding_patterns):
        return "Подія ще відбувається або є первинним оперативним повідомленням; для 15-хвилинного моніторингу вона неактуальна"

    soft_unfolding_patterns = (
        r"\b(удар\w*\s+прийш|влучан\w*)\b.{0,180}\b(поблизу|район|об.?єкт|будин|міст|дим|пожеж)",
        r"\b(служб\w*|рятувальник\w*)\b.{0,100}\b(працюють|працює|виїхали|прямують|на\s+місці)\b",
    )
    if not strong_settled_result and any(re.search(pattern, low, re.I) for pattern in soft_unfolding_patterns):
        return "Первинне оперативне повідомлення без стабілізованих підсумків"

    # RC98: phrases such as "зафіксовано влучання" were slipping through when a
    # first report also contained a generic word like "пошкоджено".  A first impact
    # notice is not a settled aftermath summary unless it contains a concrete final
    # result (counts/confirmed consequences/completed response).
    first_impact_report = any(
        re.search(pattern, low, re.I)
        for pattern in (
            r"\b(?:зафіксован[оі]|зафіксували)\b.{0,100}\bвлучан\w*",
            r"\b(?:сталося|було|є)\s+влучан\w*",
            r"\b(?:під\s+ранок|сьогодні\s+вранці|цієї\s+ночі)\b.{0,140}\b(?:влучан\w*|приліт\w*|удар\w*)",
            r"\b(?:приліт\w*|влучан\w*)\b.{0,100}\b(?:по|у|в)\s+(?:район|об.?єкт|будин|міст)",
        )
    )
    if first_impact_report and not strong_settled_result:
        return "Первинне повідомлення про влучання/удар без стабілізованих підсумків"

    patterns = (
        rf"\bзагроз\w*\b.{{0,80}}\b{_WEAPON}\b",
        rf"\b{_WEAPON}\b.{{0,80}}\bзагроз\w*",
        r"\bреактивн\w*\s+мопед\w*",
        rf"\b(?:пуск|запуск)\w*\b.{{0,60}}\b{_WEAPON}\b",
        r"\b(?:будьте|перебувайте|залишайтесь|залишайтеся)\s+в\s+укритт",
        r"\bповітрян\w*\s+тривог",
        r"\bвідбій\b.*\bтривог",
        r"\bтривог\w*\s+скас",
        r"\bзагроз\w*\b.{0,80}\b(бпла|дрон\w*|ракета|шахед\w*|авіац\w*)",
        r"\b(бпла|дрон\w*|ракета|шахед\w*|авіац\w*)\b.{0,80}\bзагроз\w*",
        r"\b(бпла|дрон\w*|ракета|шахед\w*|мопед\w*|повітрян\w*\s+ціл\w*)\b.{0,120}\b(летить|летів|пролетів|пролітає|рухаєть\w*|рух\w*|курс\w*|напрям\w*)",
        r"\b(летить|летів|пролетів|пролітає|рухаєть\w*|рух\w*|курс\w*|напрям\w*)\b.{0,120}\b(бпла|дрон\w*|ракета|шахед\w*|мопед\w*|повітрян\w*\s+ціл\w*)",
        r"\b(зафіксували|побачили|чути|видно)\b.{0,120}\b(летить|пролетів|рух\w*|мопед\w*|бпла|дрон\w*|ракета|шахед\w*)",
    )
    from .editorial_integrity_2379 import completed_rescue
    threat_text = low
    if getattr(channel, "id", None) == 3 and completed_rescue(article):
        # Only suppress the retrospective hazard clause; actual alert patterns
        # elsewhere in the source remain authoritative.
        threat_text = re.sub(r"(?iu)\bпопри\s+загрозу\s+(?:повторн\w*\s+)?атак\w*\s+(?:(?:fpv|фпв)[-– ]?)?дрон\w*\b", "", low)
        threat_text = re.sub(r"(?iu)під\s+час\s+руху\s+через\s+небезпечн\w*\s+ділянк\w*", "", threat_text)
    if any(re.search(pattern, threat_text, re.I) for pattern in patterns):
        return "Оперативна live-now подія, що втрачає актуальність у 15-хвилинному циклі моніторингу"

    war_context = any(token in low for token in (
        "росій", "ворож", "бпла", "дрон", "шахед", "ракет", "обстріл", "удар", "запоріж", "орк", "рашист", "окупант",
    )) or bool(re.search(rf"\b{_WEAPON}\b", low, re.I))
    attack_now = war_context and (
        any(token in low for token in ("атакували", "атаковано", "обстріляли", "завдали удар", "вибух"))
        or bool(_ATTACK_VERBS.search(low))
    )
    if attack_now and not ordinary_civic_guidance and not settled_aftermath and not strong_settled_result:
        return "Первинне повідомлення про атаку/вибух без стабілізованих підсумків"

    # Canonical Zaporizhzhia lane: confirmed outcomes, never a notice feed.
    if include_final_facts and getattr(channel, "id", None) == 3:
        from .regional_final_facts_2430 import source_reason
        if reason := source_reason(article):
            return reason

    return ""


def install_monitoring_live_now_gate() -> None:
    """Put the deterministic channel-policy gate before the AI monitoring selector."""
    from .editorial import EditorialEngine, EditorialOutcome

    if getattr(EditorialEngine, "_live_now_rc96_installed", False):
        return
    previous = EditorialEngine._select_monitoring

    def wrapped(self, channel: ChannelConfig, article: Any):
        reason = live_now_exclusion(channel, article)
        if reason:
            return EditorialOutcome(Decision.REJECT, reason="MONITORING_LIVE_NOW_REJECT: " + reason, fit_score=0)
        return previous(self, channel, article)

    EditorialEngine._select_monitoring = wrapped
    EditorialEngine._live_now_rc96_installed = True
