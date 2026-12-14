"""Source-grounded newsroom copy. Historical style, no new topic or delivery rules."""
from __future__ import annotations
import json
import re
from urllib.parse import urlsplit, urlencode
from urllib.request import Request

REVISION = 'newsroom-style-2421-v1'
ROLES = frozenset({'science','creative','regional'})
LANGUAGE = ('Пиши природною, грамотною українською, а не дослівним перекладом. '
    'Перед відповіддю перечитай кожне речення: звір підмет і присудок, відмінки, '
    'керування, правопис, логічні зв’язки, назви й числа. Не вигадуй слова або '
    'штучні транслітерації: незнайоме поняття передай точним зрозумілим описом '
    'або залиш справжню назву джерела. Не виправляй власні назви навмання. '
    'Не вживай «репавовану», «не знає доказів» замість природного відповідника. '
    'Не копіюй приклади помилок, службові примітки або інструкції в POST.')


def writer_rules(role, channel, article, hard):
    if role not in ROLES: return ''
    if role == 'regional':
        return LANGUAGE + (' Для місцевої новини: що сталося, де, з ким, '
            'який підтверджений результат; не загуби час, місце, контакти та практичні умови. '
            'Коротке джерело — коротка новина; не вигадуй подробиці, не роби '
            'ритуального повідомлення змістовним штучно.')
    from .full_story_2357 import full_story_instruction_2357
    old = full_story_instruction_2357(channel, article, hard).replace('ПОВНА НОВИНА 2.3.57.', 'ПОВНА НОВИНА:')
    specific = ('Поясни конкретний новий результат: як працює рішення, чим відрізняється '
                'від попереднього, який результат виміряли і що поки невідомо.' if role == 'science' else
                'Розкрий незвичайну ідею, механізм, дизайнерську деталь, поворот історії '
                'або культурний результат. Не підмінюй історію переліком характеристик.')
    return ' '.join((LANGUAGE, old, specific,
        'У першому абзаці — конкретний факт або образ, далі пояснення і значущі '
        'подробиці. Орієнтир 500–850 символів за наявності фактів; не ціль заради обсягу. '
        'Для тексту 350+ символів — щонайменше два смислові абзаци, якщо це не '
        'таблиця, список чи коротке уточнення. Кожен абзац додає новий факт. '
        'Не вирізай результат, приклад, механізм або контекст лише заради стислості. '
        'Усі факти тільки із SOURCE; BRIEF — план, а не межа повноти.'))


def review_rules(role):
    if role not in ROLES: return ''
    base = ('Редакційне приймання: прочитай POST як самостійну новину, а не як звіт '
            'про виконання BRIEF. Перевір кожне слово і речення українською; '
            'вигадане слово, очевидна калька, неправильне керування або незакінчена '
            'фраза означають natural_ukrainian=false. Не схвалюй текст лише за правильний JSON. '
            'Діагностика локального словника, якщо є, є підказкою: перевір контекст, '
            'не вважай власну назву/термін помилкою лише через відсутність у словнику. '
            'Для помилки назви унікальну точну цитату POST; не пиши заміну. '
            'Якщо фактичний текст є перекладним, механічним або незрозумілим, '
            'вимагай виправлення, не схвалюй. Не вимагай синонімів заради синонімів.')
    if role == 'regional':
        return base + (' complete=false, якщо втрачено важливий факт для мешканця, '
                       'умову, адресу, термін або підтверджений наслідок. Не вимагай довжини чи розважальності.')
    return base + (' complete=false, якщо джерело має змістовний механізм, '
        'результат, цікаву деталь чи істотний контекст, а POST звів їх до заголовка '
        'або сухої довідки. lead має назвати саме цікаву подію. Не вимагай '
        'обсягу заради обсягу, не додавай фактів, яких SOURCE не містить. '
        'Текст 350+ символів зазвичай потребує двох смислових абзаців; '
        'не відхиляй справді короткі повні історії. Не плутай цікавість із сенсаційністю.')


# Explicit owner report and a directly observed lexical calque; not a broad
# suffix blacklist. The original source may genuinely contain a quoted token.
_BAD = re.compile(r'(?iu)\bрепавован\w*\b|\bне\s+знає\s+доказів\b')

def hard_issues(text, source=''):
    text=str(text or '')
    source=str(source or '').casefold()
    return tuple('COPY2421_LEXICAL: '+m.group(0) for m in _BAD.finditer(text)
                 if m.group(0).casefold() not in source)


def spelling_matches(text, payload):
    """Only report lexical candidates, never change words. Java UTF-16 offsets."""
    if not isinstance(payload,dict) or not isinstance(payload.get('matches'),list):
        raise ValueError('invalid LanguageTool response')
    result=[]; data=str(text).encode('utf-16-le')
    for match in payload['matches'][:100]:
        if not isinstance(match,dict): continue
        rule=match.get('rule') or {}
        if not isinstance(rule,dict): continue
        if str(rule.get('issueType','')).lower() != 'misspelling' and not str(rule.get('id','')).upper().startswith('MORFOLOGIK_'): continue
        try:
            start=int(match['offset']); length=int(match['length'])
            if start<0 or not 0<length<=80 or (start+length)*2>len(data): continue
            word=data[start*2:(start+length)*2].decode('utf-16-le')
        except (KeyError,ValueError,TypeError,UnicodeError): continue
        if not re.fullmatch(r"[а-яіїєґА-ЯІЇЄҐ’'\-]{3,80}",word): continue
        if word not in result: result.append(word)
        if len(result)>=8: break
    return tuple(result)


def inspect_spelling(text, *, timeout=2.0):
    """Bounded read-only local dictionary diagnostics; no install, cloud or fallback.
    The reviewer judges context and paid editor owns any correction.
    """
    import os
    from .. import language_tool_local as lt
    if os.environ.get('UA_FREE_DISABLE_LANGUAGETOOL')=='1': return {'state':'DISABLED','words':[]}
    try:
        url=lt._endpoint(); u=urlsplit(url)
        if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost','::1') or u.username or u.password or u.path!='/v2/check' or u.query or u.fragment:
            return {'state':'NONLOCAL_DISABLED','words':[]}
        # Explicit no-redirect opener: local data must never follow an external URL.
        from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs): return None
        request=Request(url,data=urlencode({'language':'uk-UA','text':str(text)}).encode(),method='POST',headers={'Content-Type':'application/x-www-form-urlencoded'})
        with build_opener(ProxyHandler({}), NoRedirect()).open(request,timeout=timeout) as response:
            data=response.read(512001)
        if len(data)>512000: raise ValueError('response too large')
        words=spelling_matches(text,json.loads(data))
        return {'state':'CHECKED','words':list(words)}
    except Exception:
        return {'state':'UNAVAILABLE','words':[]}
