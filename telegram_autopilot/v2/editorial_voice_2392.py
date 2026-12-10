"""Reader-first copy: concise narrative, source-grounded payoff, no padding.
No new provider calls; narrow local checks supplement the independent reader.
"""
from __future__ import annotations
import re
from .editorial_owner_2368 import field

COPY = ("Розкажи історію, не реферуй статтю. Почни з конкретного несподіваного факту: заплатили за одне, "
        "отримали інше; відкрили явище — поясни механізм. Далі тільки потрібний контекст і результат. "
        "Не починай з назви заходу, якщо це не головний факт. Без CGI-жаргону, кальок і зайвих подробиць. "
        "Пріоритет над старими орієнтирами довжини: коротко, але всі істотні факти й умови з SOURCE.")
READER = ("Перевір не лише достовірність, а саме якість готової розповіді: чи перший абзац одразу дає "
          "головний цікавий факт і контраст, а не вступ із назвою заходу, чи мова природна для українського "
          "Telegram, чи другорядні деталі не ховають результат. Якщо найцікавіший факт заховано далі — lead=false, "
          "reason=LOST_LEAD: назви факт. Якщо є канцелярит, буквальна калька або незрозумілий жаргон — "
          "natural_ukrainian=false, reason=VOICE: назви конкретний фрагмент. Якщо текст розтягнуто повтореннями "
          "або сторонніми деталями — concise=false, reason=PADDED_COPY: назви їх. Це підстава для ремонту тексту, "
          "не відмови від цікавої теми. Не вимагай фіксованого обсягу чи всіх деталей SOURCE. "
          "Не став true лише тому, що факти збігаються. У позитивному reason назви саме центральний факт.")
REGIONAL = ("Пиши як місцеву новину, не як звіт установи: головна подія та практичні наслідки, "
            "короткі природні речення; не губи умови, суми, дати, адреси й контакти.")
# High-confidence lexical problems. Never infer that an entire field or topic is bad.
_CALQUES = (
    (re.compile(r'(?iu)[«“"]?занурювальн\w*[»”"]?\s+(?:різдвян\w*\s+)?досвід\w*'), '«занурювальний досвід» — передай зміст простими словами'),
    (re.compile(r'(?iu)\bбеззвучн\w*\s+CGI[-– ]персонаж\w*'), '«беззвучний CGI-персонаж» — поясни українською, що саме побачили й почули'),
    (re.compile(r'(?iu)\bпостраждал\w*\s+(?:гост\w*|відвідувач\w*)\s+запропонувал\w*\s+або\s+надал\w*\s+повн\w*\s+повернен\w*'), 'канцелярит про повернення коштів — передай реакцію організаторів коротко і точно'),
    (re.compile(r'(?iu)\b(?:отримати|отримал\w*)\s+(?:занурювальн\w*|імерсивн\w*)\s+досвід\w*'), 'буквальний переклад experience — поясни саму подію'),
)
# Source-proven paid-experience reversal: this is not a blanket rule for every
# price, event, or product. Require explicit payment, tickets and substitution
# in the actual body, not a generic headline or a reader's speculation.
_PAY = re.compile(r'(?i)(?:spent|paid)\s+(?:£|\$|€)\s*\d[\d,.]*(?:/\$\d+)?\s+(?:on|for)\s+tickets')
_REVERSAL = re.compile(r'(?i)\b(?:greeted by|met|given|received|got)\s+(?:a\s+)?(?:CGI|virtual|digital|computer.generated|AI)\b[^.!?\n]{0,100}\binstead of\b')
_PRICE_UA = re.compile(r'(?iu)(?:[£$€]\s*\d|\d[\d\s,.]*\s*(?:фунт\w*|долар\w*|євро|грив\w*))')
_CONTRAST_UA = re.compile(r'(?iu)\b(?:замість|але|натомість|однак)\b')
_COMPUTER_UA = re.compile(r'(?iu)\b(?:комп[’\']ютер\w*|цифров\w*|віртуальн\w*|CGI|анімаці\w*|анімован\w*|штучн\w*\s+інтелект\w*)\b')


def copy_issues(lane, article, text):
    if lane not in ('science','creative','regional'): return ()
    value=str(text or '')
    issues=[]
    # Flag a phrase for rewriting, never mutate quotations or synthesize facts.
    for regex, message in _CALQUES:
        if regex.search(value): issues.append('EDITORIAL_VOICE_2392: '+message)
    if lane=='creative':
        raw=re.split(r'(?im)^\s*(?:Related|Recommended for you|What to Read Next)\s*$', field(article,'raw_text'), maxsplit=1)[0][:8000]
        if _PAY.search(raw) and _REVERSAL.search(raw):
            lead=re.split(r'\n\s*\n',value.strip(),maxsplit=1)[0]
            if not (_PRICE_UA.search(lead) and _CONTRAST_UA.search(lead) and _COMPUTER_UA.search(lead)):
                issues.append('EDITORIAL_LOST_LEAD_2392: у першому абзаці збережи підтверджену оплату і контраст між очікуванням та отриманим цифровим персонажем')
    return tuple(issues)


def contradictory_approval(reason):
    # Prefixes are an explicit negative contract, not sentiment inference.
    return str(reason or '').strip().startswith(('LOST_LEAD:', 'VOICE:', 'PADDED_COPY:'))
