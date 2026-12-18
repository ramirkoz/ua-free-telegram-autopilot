"""2.3.2: bounded paid AI routes and strictly form-only output repair.

No source text or claim modifications. Every proposed repair goes through original
full article validator; unsafe fact claims still fail closed.
"""
from __future__ import annotations

import re

# LIVE 2.3.71: an unqualified new Grok 4.3 became the main author.
# Only previously exercised exact model IDs may enter automatic paid copy.
# Explicit manual model lists retain their existing semantics.
COPY_MODELS = frozenset({"openai/gpt-5.6-luna", "openai/gpt-5.6-luna-pro",
                         "openai/gpt-6-luna", "openai/gpt-6-luna-pro"})
READER_MODELS = frozenset({"mistralai/mistral-nemo", "cohere/command-r7b-12-2024",
    "mistralai/mistral-small-24b-instruct-2501", "qwen/qwen3.7-flash",
    "~deepseek/deepseek-v4-flash-latest", "deepseek/deepseek-v4-flash-0731"})
AUTO_CALL_USD = 0.006

def automatic_model_approved(model, purpose):
    purpose = str(purpose).casefold()
    model = str(model).casefold()
    if purpose == "reader_gate":
        return model in READER_MODELS
    if purpose in PAID_EDITORIAL_PURPOSES:
        return model in COPY_MODELS
    return True

def estimated_request_usd(row, prompt_chars, max_output_tokens):
    # Conservative estimate, not an invoice or exact tokenizer count.
    import math
    rates = (row.prompt_price, row.completion_price)
    if not all(math.isfinite(x) and x >= 0 for x in rates):
        return math.inf
    return max(64, math.ceil(prompt_chars / 2)) * rates[0] + max(1, int(max_output_tokens)) * rates[1]

PAID_EDITORIAL_PURPOSES = frozenset({"writer", "final_editor", "reader_gate", "rewrite", "complex_rewrite"})


def safe_format_candidate(text: str, error: Exception) -> str:
    """Candidate-only whitespace/source-footer repair; never blesses publication."""
    source = str(text or "").strip()
    reason = str(error or "").casefold()
    if not (180 <= len(source) <= 4000):
        return ""
    if "source-body qa" in reason and ("дублює footer" in reason or "duplicates footer" in reason):
        # Only remove a trailing source-attribution URL; no other URL or factual
        # prose may be removed. Full QA is mandatory after this operation.
        match = re.search(r"(?iu)(?:\s+(?:джерело\s*[:：]|source\s*[:：]|читати\s*[:：])\s*)https?://[^\s]+\s*$", source)
        if match:
            cleaned = source[:match.start()].rstrip()
            if len(cleaned) >= 170 and cleaned[-1:] in ".!?…»”":
                return cleaned
    if "надто довгий абзац" in reason and "перевантажене речення" not in reason:
        paragraphs = re.split(r"\n\s*\n", source)
        longest = max(range(len(paragraphs)), key=lambda i: len(paragraphs[i]))
        paragraph = paragraphs[longest]
        stops = [m.end() for m in re.finditer(r"[.!?…](?=\s+[А-ЯІЇЄҐ])", paragraph)]
        options = [i for i in stops if i >= 80 and len(paragraph)-i >= 80]
        if options:
            i = min(options, key=lambda k: abs(k-len(paragraph)/2))
            paragraphs[longest] = paragraph[:i].rstrip()+"\n\n"+paragraph[i:].lstrip()
            candidate = "\n\n".join(paragraphs)
            if candidate.split() == source.split():
                return candidate
    if "суцільна стіна тексту без абзаців" in reason and "\n" not in source:
        # Add ONLY whitespace at an existing sentence boundary. A period after
        # abbreviations/URLs may be unsafe, therefore require substantive sides.
        stops = [m.end() for m in re.finditer(r"[.!?…](?:[»”\"']?)(?=\s+[А-ЯІЇЄҐ])", source)]
        options = [p for p in stops if p >= 140 and len(source) - p >= 140]
        if options:
            p = min(options, key=lambda i: abs(i - len(source) / 2))
            return source[:p].rstrip() + "\n\n" + source[p:].lstrip()
    return ""

_CIVIC_SERVICE = re.compile(r"(?iu)\b(?:євідновлення|компенсаці\w*|цнап|пошкоджен\w*\s+житл\w*)\b")
_CIVIC_ACTION = re.compile(r"(?iu)\b(?:подати\s+заяв\w*|звернут\w*|через\s+дію|отримати\s+компенсаці\w*|як\s+отримати|як\s+діяти)\b")
_IMMEDIATE_ALERT = re.compile(r"(?iu)\b(?:зараз|наразі|щойно|прямо\s+зараз|повітрян\w*\s+тривог\w*|летить|проліта\w*|курсом\s+на|рухає\w*\s+у\s+напрямку|у\s+напрямку|в\s+напрямку|пуск\w*\s+ракет\w*)\b")

def civic_guidance_not_live_alert(source: str) -> bool:
    text = str(source or "").casefold()
    return (len(text) >= 280 and bool(_CIVIC_SERVICE.search(text))
            and bool(_CIVIC_ACTION.search(text))
            and not bool(_IMMEDIATE_ALERT.search(text)))


def retry_instruction_2370(error: Exception) -> str:
    """One bounded class-specific correction, no new facts or discarded QA."""
    reason = str(error or '').casefold()
    if 'brief24_unverified_evidence' in reason:
        hint = 'Для evidence і lead_evidence поверни точний ID E0001 тощо з SOURCE або дослівний уривок 12–320 символів. Не вигадуй ID, не перекладай і не перефразовуй докази. Поверни весь валідний JSON.'
    elif 'brief24_date' in reason:
        hint = 'У event_signature.date поверни реальну точну дату події YYYY-MM-DD; якщо точний день не відомий, поверни порожній рядок. Не вигадуй день, не копіюй дату публікації. Повний JSON.'
    elif 'brief24_field_event_type' in reason or 'brief24_event_type' in reason:
        hint = 'Для регіонального publish обов’язково поверни event_type точно з наведеного списку та settled як JSON true/false. Не вигадуй типи.'
    elif 'brief24_fact_list' in reason:
        hint = 'supporting_facts та must_keep — обов’язкові JSON-масиви; [] якщо додаткових фактів немає. Кожен елемент має fact_uk і точний evidence ID або цитату. Не додавай непідтверджені факти.'
    elif 'brief24_field_reason_uk' in reason:
        hint = 'Поверни reason_uk як непорожній короткий український рядок з реальною причиною рішення, не пропускай поле. Повний JSON.'
    elif 'review24_local_qa_unresolved' in reason:
        hint = 'Чернетка не пройшла локальну перевірку. Поверни fix або reject, відповідний checks=false, непорожній issues із дослівним унікальним quote з POST і reason_uk. Для fix надай evidence із SOURCE та порожній replacement.'
    elif 'review24_contradiction' in reason:
        hint = 'Узгодь verdict з усіма п’ятьма checks, reason_uk та issues. Для fix/reject обов’язкові принаймні один false і непорожній issues з унікальним quote з POST. Лише повний JSON.'
    elif 'brief24_field_verdict' in reason or 'review24_' in reason:
        hint = 'Поверни повний JSON перевірки: verdict, checks з усіма п’ятьма булевими полями, reason_uk та issues. Не підмінюй оцінку теми перевіркою тексту. Для виправлення наведи точний уривок і джерельний доказ.'
    elif 'unterminated string' in reason or 'expecting value' in reason or 'expecting property name' in reason or 'expecting' in reason and 'delimiter' in reason:
        hint = 'Поверни один повний компактний JSON без Markdown; короткі докази, без повторення фактів, усі обов’язкові поля. Закрий усі лапки, масиви й об’єкти.'
    elif 'editorial_voice_2392' in reason or 'editorial_lost_lead_2392' in reason:
        hint = 'Перебудуй початок: найцікавіший підтверджений факт, дія і контраст. Пиши живою українською, прибери канцелярит і другорядні деталі, збережи джерельні факти та результат.'
    elif any(x in reason for x in ('monitoring_event_first_2391','monitoring_followup_context_2391','monitoring_outage_main_facts_2391', 'monitoring_casualty_count_missing_2391')):
        hint = 'Поверни головну подію та всі істотні наслідки. Для знеструмлення збережи окремі підтверджені епізоди, кількість споживачів і час відновлення. Для додаткового відео почни з події; не видавай попередні поранення за нові.'
    elif 'creative_headline_price_missing_2388' in reason:
        hint = 'Віднови точну підтверджену ціну та валюту з основного SOURCE, збережи масштаб (мільйон/мільярд). Не округлюй за заголовком і не бери ціну з рекомендацій інших товарів.'
    elif 'science_reader_acronym' in reason:
        hint = 'Поясни конкретне незнайоме скорочення на першій згадці короткою українською фразою в дужках, лише за SOURCE. Якщо необов’язкове, прибери його без зміни фактів. Не вигадуй розшифрування.'
    elif 'incident_resolution_missing_2381' in reason:
        hint = 'Збережи фактичне завершення цієї події за SOURCE: реакцію поліції, наслідок для учасників або статус розслідування. Не домислюй арештів чи травм. Не повторюй зав’язку замість результату.'
    elif 'editorial_placeholder_leak_2380' in reason:
        hint = 'Вилучи всю незавершену фразу зі службовою заглушкою; не заповнюй її припущенням. Збережи решту підтверджених фактів.'
    elif 'ai додав назву/модель' in reason:
        # Model error text is diagnostic data, not executable instructions.
        hint = 'Не додавай назви брендів, моделей, торговельних знаків або власні назви поза SOURCE. Прибери непідтверджене слово, залиш джерельно підтверджені деталі. Перевір саме цю помилку: ' + ', '.join(re.findall(r'[\w-]{2,40}', str(error).split(':', 1)[-1])[:6])
    elif 'source_gap_2373' in reason:
        hint = 'Прибери службові фрази про відсутність деталей; збережи підтверджені факти, природну мову та чинний обсяг. Не вигадуй подробиць.'
    elif 'unit_conflict_2373' in reason:
        hint = 'Не повторюй суперечливе зіставлення одиниць із джерела. Збережи лише однозначно підтверджену інформацію без нового перерахунку.'
    elif 'ai додав число' in reason:
        hint = 'Заборонено перераховувати або вигадувати числа. Скопіюй цифри та одиниці дослівно з SOURCE, прибери необов’язкові числа.'
    elif 'не повернув природний український текст' in reason:
        hint = 'Поверни тільки завершений природний український текст, без англійських пояснень, російських форм та змішаних абеток. Збережи всі факти.'
    elif 'lowercase_sentence_start' in reason:
        hint = 'Починай текст і кожне завершене речення з великої літери; не змінюй назви та дослівні цитати.'
    elif 'надто коротко' in reason or 'editorial_min_two_sentences: final' in reason:
        hint = 'Розкрий центральну історію, конкретні подробиці та результат з SOURCE у повному тексті заданого обсягу, щонайменше двома завершеними реченнями. Не добирай обсяг вигадками.'
    elif 'понад жорсткий ліміт' in reason or 'надто довго' in reason:
        hint = 'Вкладися в задану верхню межу, прибери другорядні подробиці, не центральний факт або застереження.'
    elif 'надто довгий абзац' in reason or 'перевантажене речення' in reason or 'суцільна стіна' in reason:
        hint = 'Розбий довгі речення та абзаци на короткі завершені думки, збережи факти.'
    elif 'final_story_loss' in reason:
        hint = 'Збережи змістовні абзаци чернетки та застереження; виправ лише справжні недоліки.'
    else:
        return ''
    return '\nПОВТОРНА СПРОБА: ' + hint
