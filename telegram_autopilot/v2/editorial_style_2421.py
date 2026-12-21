"""Source-grounded newsroom copy. Historical style, no new topic or delivery rules."""
from __future__ import annotations
import json
import re
from urllib.parse import urlsplit, urlencode
from urllib.request import Request

REVISION = 'newsroom-style-2430-v1'
ROLES = frozenset({'science','creative','regional'})
LANGUAGE = ('Природна українська: перечитай кожне речення, звір відмінки, керування, числа, назви. '
    'Не вигадуй слова і не калькуй помилки джерела. Особові імена передавай українською, '
    'справжні назви брендів/продуктів збережи; не вигадуй транслітерацію. '
    'За потреби переведи неметричні одиниці в метричні, зберігши точність. '
    'Не повторюй факт різними словами. Не копіюй службові інструкції.')


def writer_rules(role, channel, article, hard):
    if role not in ROLES: return ''
    if role == 'regional':
        return LANGUAGE + ' Коротке джерело — коротка новина: місце, підтверджений підсумок, наслідок, практичні умови; без оголошень. Пиши зрозуміло мешканцям.'
    return LANGUAGE + (f' ПОВНА НОВИНА: обсяг визначають факти, не більше {hard}. 500–850 або 700–850 символів — лише можливі орієнтири для багатого SOURCE, не мінімум. 350+ символів: нові абзаци за думками. BRIEF — план. '
        'Першим реченням поясни факт для неспеціаліста; термін, ім’я чи число — простими словами за SOURCE. Кожен абзац додає факт. '
        'Для короткого самодостатнього SOURCE достатньо двох змістовних речень. Багату історію не стискай до підпису.')


def review_rules(role):
    if role not in ROLES: return ''
    base = ('Оцінюй новину, не як звіт. Перевір кожне слово: «репавовану», інша вигадана лексика, калька, неправильне керування або незакінчена '
        'фраза означають natural_ukrainian=false. Діагностика локального словника — підказка, власні назви перевір за SOURCE. '
        'Не схвалюй незрозумілий неспеціалісту текст, повтор думки чи втрачений ключовий факт; виправ подачу без домислів. Не вимагай штучного обсягу.')
    if role == 'regional': return base + ' Збережи адреси, дати, контакти та наслідки.'
    return base + ' Збережи механізм, результат, цікаву деталь та істотний контекст.'


# Explicit owner report and a directly observed lexical calque; not a broad
# suffix blacklist. The original source may genuinely contain a quoted token.
_BAD = re.compile(r'(?iu)\bрепавован\w*\b|\bне\s+знає\s+доказів\b')

def hard_issues(text, source=''):
    text=str(text or '')
    source=str(source or '').casefold()
    return tuple('COPY2421_LEXICAL: '+m.group(0) for m in _BAD.finditer(text)
                 if m.group(0).casefold() not in source or (m.group(0).casefold().startswith('репавован') and not any(q.group(0).casefold() in source and q.start()<=m.start()<q.end() for q in re.finditer(r'«[^»]*»|“[^”]*”|"[^"\n]*"',text)))) + tuple(
        'COPY2422_SOURCE_CALQUE: '+m.group(0) for m in re.finditer(r'(?iu)\bуламки\s+реактива\b',text))


def repeated_sentence_2422(text):
    clean=re.sub(r'«[^»]*»|“[^”]*”|"[^"\n]*"','',str(text or ''))
    seen=set()
    for part in re.split(r'(?<=[.!?])\s+|\n+',clean):
        norm=' '.join(re.findall(r'[^\W_]+',part.casefold()))
        if len(norm)<55 or len(norm.split())<8: continue
        if norm in seen: return 'COPY2422_REPEATED_SENTENCE'
        seen.add(norm)
    return ''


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
