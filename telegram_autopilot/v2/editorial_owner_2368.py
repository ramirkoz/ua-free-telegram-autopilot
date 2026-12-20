"""Owner 2.3.68: source-only, channel-scoped admission and copy contracts.
No source rewriting, provider calls, database migration or delivery replay.
"""
from __future__ import annotations
import re
from typing import Any


def field(row: Any, name: str) -> str:
    try:
        value = row[name]
    except (KeyError, IndexError, TypeError):
        value = getattr(row, name, '')
    return str(value or '')


def role(channel: Any) -> str:
    if getattr(channel,"pipeline_v3","off")=="on":
        from .editorial_pipeline_24 import lane
        configured=lane(channel)
        if configured: return configured
    mode = str(getattr(getattr(channel, 'mode', None), 'value', getattr(channel, 'mode', '')))
    cid = getattr(channel, 'id', None)
    return {1:'science', 2:'creative'}.get(cid, '') if mode == 'editorial' else ('regional' if mode == 'monitoring' and cid == 3 else '')


def clean(text: str) -> str:
    return re.sub(r'https?://\S+|(?:t\.me/|www\.)\S+', ' ', text, flags=re.I)

# A roundup is a FORMAT, not every document containing the word 'summary'.
_DIGEST = re.compile(r'(?iu)\b(?:підсумк\w*\s+(?:дня|тижня|місяця|року)|головн\w*\s+новин\w*\s+(?:за|дня|тижня|сьогодні)|(?:збірк\w*|добірк\w*|дайджест\w*|огляд\w*)\s+(?:головн\w*\s+)?новин\w*|зiбрав\s+головн\w*\s+новин\w*|зібрал?\w*\s+головн\w*\s+новин\w*|яким\s+було\s+\d{1,2}\s+\w+|(?:daily|weekly|monthly)\s+(?:news\s+)?(?:roundup|digest)|news\s+(?:roundup|digest))\b')
# An original official result is distinct from a roundup of independent stories.
_OFFICIAL_RESULT = re.compile(r'(?iu)\b(?:підсумк\w*\s+(?:атак\w*|обстріл\w*|робот\w*)|наслідк\w*\s+(?:атак\w*|обстріл\w*)|оперативн\w*\s+зведенн\w*|за\s+добу\s+(?:ворог|окупант\w*|росіян\w*)|звіт\s+про\s+виконан\w*)\b')
_TRAFFIC = re.compile(r'(?iu)\b(?:затори?|заторів|затор\w*|тягнучк\w*|(?:рух\w*|проїзд\w*)\s+[^.!?\n]{0,110}(?:перекри\w*|віднов\w*|відкр\w*|обмеж\w*|зупин\w*)|(?:перекри\w*|віднов\w*|відкр\w*|обмеж\w*|зупин\w*)\s+[^.!?\n]{0,65}(?:рух\w*|проїзд\w*))\b')
_ROAD = re.compile(r'(?iu)\b(?:міст\w*|мост\w*|гребл\w*|дамб\w*|дніпрогес\w*|гес|дорог\w*|автошлях\w*|вулиц\w*|вул\.|проїзд\w*|транспорт\w*)\b')
_PLAN = re.compile(r'(?iu)\b(?:планов\w*|графік\w*|розклад\w*|маршрут\w*|ремонт\w*|реконструкці\w*|капітальн\w*|до\s+\d{1,2}[:.]\d{2}|з\s+\d{1,2}[:.]\d{2}|на\s+\d+\s+(?:дн\w*|тижн\w*|місяц\w*)|\d{1,2}\s+(?:січня|лютого|березня|квітня|травня|червня|липня|серпня|вересня|жовтня|листопада|грудня))\b')
_OUTCOME = re.compile(r'(?iu)\b(?:загинул\w*|загибл\w*|поранен\w*|травмован\w*|пошкоджен\w*|зруйнован\w*|знищен\w*|ліквідувал\w*|пожежу\s+ліквідовано|відремонтувал\w*|завершил\w*\s+ремонт\w*)\b')
_REMINDER = re.compile(r'(?iu)^\W*(?:нагадуємо|нагадування|ще\s+раз\s+нагадуємо|нагадали)\b')
_CHANGE = re.compile(r'(?iu)\b(?:змінено|змінили|оновлено|подовжено|продовжено|нов\w*\s+(?:умов\w*|графік\w*|адрес\w*|термін\w*|дат\w*)|відновлює\s+роботу|розпочинає\s+роботу|відкривається)\b')
_PHOTO = re.compile(r'(?iu)\b(?:фото\s*:|фотограф\w*|фотодобірк\w*|фотозвіт\w*|у\s+фото|на\s+фото|фото\s+дня)')
_EVENT = re.compile(r'(?iu)\b(?:відкрили|відкриття|відбув\w*|відбулася|відбулися|запрацювал\w*|передал\w*|знайшл\w*|затвердил\w*|ухвалил\w*|пошкоджен\w*|загинул\w*|поранен\w*|ремонт\w*|виставк\w*|конкурс\w*|перемог\w*|зіткнул\w*|аварі\w*|атак\w*|пожеж\w*)\b')
_SCI_TECH = re.compile(r'(?iu)\b(?:decoupling\s+capacitors?|bypass\s+capacitors?|breadboard|voltage\s+regulator|soldering|oscilloscope|debugging|firmware\s+configuration|розв.язувальн\w*\s+конденсатор\w*|макетн\w*\s+плат\w*|паянн\w*|стабілізатор\w*\s+напруг\w*)\b')
_SCI_TUTORIAL = re.compile(r'(?iu)\b(?:go\s+wrong|troubleshoot\w*|how\s+to\s+(?:fix|repair|configure|solder|debug|clean|install)|(?:repair|setup|debugging|soldering)\s+(?:guide|tutorial)|(?:як\s+(?:виправити|відремонтувати|налаштувати|припаяти|почистити))|несправност\w*)\b')
_SCI_NEW = re.compile(r'(?iu)\b(?:new\s+(?:material|technology|architecture|method|design)|researchers?\s+(?:discover\w*|develop\w*)|scientists?\s+(?:discover\w*|develop\w*)|(?:study|research)\s+(?:finds|reveals)|(?:safety\s+recall|mass\s+recall)|науков\w*\s+відкритт\w*|дослідник\w*\s+розробил\w*)\b')


def regional_source_reason(article: Any) -> str:
    title = clean(field(article, 'title'))[:900]
    raw = clean(field(article, 'raw_text'))
    lead = raw[:1000]
    source = (title + '\n' + raw).strip()
    # Do not let a downstream story extracted from a roundup pass the gate.
    if _DIGEST.search(title + '\n' + lead):
        if not (_OFFICIAL_RESULT.search(title) and not _DIGEST.search(lead)):
            return 'MONITORING_NEWS_DIGEST_2368'
    # Reject transient road status as a category, even if just published.
    if re.search(r"(?iu)^\W*(?:повітряна\s+тривога|відбій\s+(?:повітряної\s+)?тривоги|відбій\s*[!！.]?$|тривога\s*[!！.]?$|(?:чути|чутно|пролунали)\s+вибухи)\b", title) and not _OUTCOME.search(source):
        return 'MONITORING_LIVE_ALERT_2368'
    from .editorial_core_24 import practical_traffic_restriction
    if _TRAFFIC.search(source) and _ROAD.search(source) and not _PLAN.search(source) and not _OUTCOME.search(source) and not practical_traffic_restriction(source):
        return 'MONITORING_TRANSIENT_TRAFFIC_2368'
    if re.search(r'(?iu)(?:так\s+сьогодні\s+виглядають|засніжен\w*\s+(?:дорог\w*|вулиц\w*))', title) and re.search(r'(?iu)заклика\w*[^.!?]{0,120}обережн\w*', source) and not _OUTCOME.search(source) and not _PLAN.search(source):
        return 'MONITORING_ROUTINE_WEATHER_PHOTO_2369'
    if _REMINDER.search(title) or _REMINDER.search(raw):
        if not _CHANGE.search(raw):
            return 'MONITORING_REMINDER_NO_CHANGE_2368'
    if len(raw.strip()) < 220 and _PHOTO.search(source) and not _EVENT.search(source):
        return 'MONITORING_PHOTO_NO_NEWS_2368'
    return ''


def source_reason(channel: Any, article: Any) -> str:
    from .compilation_2375 import compilation_reason
    if reason := compilation_reason(article):
        return reason
    r = role(channel)
    from .editorial_policy_244 import source_reason as source_244
    if reason := source_244(r, article):
        if r == 'regional' and reason.endswith('_2430'):
            # Preserve exact old notice codes at selection, writer and
            # READY boundaries, not only inside hard_editorial_reject.
            from .editorial_owner_2332 import monitoring_source_reason_2332
            from .private_document_contact_2322 import no_announcement_reason_2322
            return monitoring_source_reason_2332(article) or no_announcement_reason_2322(article) or reason
        return reason
    from .editorial_policy_2391 import science_reason as science_2391, creative_reason as creative_2391
    if r == 'science' and (reason := science_2391(article)): return reason
    if r == 'creative' and (reason := creative_2391(article)): return reason
    from .editorial_policy_2390 import creative_reason as creative_2390, regional_reason as regional_2390
    if r == 'creative' and (reason := creative_2390(article)): return reason
    if r == 'regional' and (reason := regional_2390(article)): return reason
    from .editorial_policy_2389 import creative_reason as creative_2389, regional_reason as regional_2389
    if r == 'creative' and (reason := creative_2389(article)):
        return reason
    if r == 'regional' and (reason := regional_2389(article)):
        return reason
    from .editorial_policy_2388 import science_source_reason, regional_reason as regional_2388
    if r == 'science' and (reason := science_source_reason(article)):
        return reason
    if r == 'regional' and (reason := regional_2388(article)):
        return reason
    from .editorial_integrity_2386 import regional_reason as regional_2386
    if r == 'regional' and (reason := regional_2386(article)):
        return reason
    if r in ('science','creative'):
        from .source_integrity import headline_only_cards_2386
        if reason := headline_only_cards_2386(article): return reason
    from .editorial_integrity_2379 import editorial_reason, regional_reason
    if r in ('science', 'creative') and (reason := editorial_reason(article)):
        return reason
    if r == 'regional' and (reason := regional_reason(article)):
        return reason
    from .editorial_integrity_2385 import regional_reason as regional_2385
    if r == 'regional' and (reason := regional_2385(article)):
        return reason
    from .editorial_integrity_2384 import creative_reason as creative_2384, regional_reason as regional_2384
    if r == "creative" and (reason := creative_2384(article)):
        return reason
    if r == "regional" and (reason := regional_2384(article)):
        return reason
    from .editorial_integrity_2383 import creative_reason, regional_reason as regional_2383
    if r == 'creative' and (reason := creative_reason(article)):
        return reason
    if r == 'regional':
        from .monitoring_newsroom_2348 import _agenda_only_242
        if _agenda_only_242(field(article,'raw_text')): return 'MONITORING_PROTOCOL_MEETING_NO_RESULT_2348'
        if reason := regional_2383(article): return reason
        from .editorial_integrity_2382 import regional_source_reason as integrity_2382
        if reason := integrity_2382(article): return reason
        from .editorial_integrity_2380 import regional_reason as integrity_2380
        if reason := integrity_2380(article): return reason
        from .regional_integrity_2376 import source_reason as integrity_reason
        from .editorial_integrity_2377 import source_reason as integrity_2377
        from .regional_integrity_2378 import source_reason as integrity_2378
        return regional_source_reason(article) or integrity_reason(article) or integrity_2377(r, article) or integrity_2378(article)
    if r in ('science', 'creative'):
        from .editorial_integrity_2377 import source_reason as integrity_2377
        if reason := integrity_2377(r, article):
            return reason
    if r == 'creative':
        title = field(article, 'title')
        if re.search(r'(?i)\b(?:suitcase|luggage|carry-on)\b', title) and re.search(r'(?i)swap a wheel|replaceable wheels|interchangeable wheels', title) and not re.search(r'(?i)robot|autonomous|self-driving|wheelchair|world first|new material', title):
            return 'CREATIVE_ROUTINE_CONVENIENCE_2369'
    if r in ('science', 'creative'):
        # Exact owner-labelled negative, not a blacklist of species or countries.
        title = field(article, 'title').casefold().strip()
        if title == 'how nuclear bomb testing led to the discovery of a 100-year-old fish':
            return 'OWNER_AUDIENCE_REJECT_2370'
    if r == 'science':
        title = field(article, 'title')
        if re.search(r'(?i)\bwindows server\b', title) and re.search(r'(?i)hotpatch|patch|update', title) and re.search(r'(?i)fix|crash', title):
            return 'SCIENCE_SPECIALIST_PATCH_2369'
        if re.search(r'(?i)^Drupal warns of new (?:site takeover|access bypass) flaw exploited in attacks$', title.strip()):
            return 'SCIENCE_SPECIALIST_PATCH_2369'
        lead = field(article, 'raw_text')[:4500]
        if _SCI_TECH.search(title + '\n' + lead) and _SCI_TUTORIAL.search(title) and not _SCI_NEW.search(title + '\n' + lead):
            return 'SCIENCE_SPECIALIST_TROUBLESHOOTING_2368'
    return ''


def selector_guidance(channel: Any) -> str:
    if role(channel) in ('science', 'creative'):
        from .virality_2369 import guidance
        from .editorial_policy_2415 import RULE as creative_2415
        return guidance(channel) + (" " + creative_2415 if role(channel)=='creative' else '') + " 2.3.77: Відрізняй дату виходу статті від дати самої події. Давня історія або архівний концепт допустимі лише з новим підтвердженим приводом; не вважай передрук новиною. Не залишай порожні обіцянки пояснення, повтори одного факту чи каталог незалежних продуктів. 2.3.82: якщо колекція цікава лише переліком речей і цін, REJECT ще до написання; справді незвичайна творча концепція, культурний або бізнесовий результат лишаються допустимими."
    from .compilation_2375 import GUIDANCE
    from .regional_integrity_2376 import GUIDANCE as REGIONAL_GUIDANCE
    return {
        'science': 'ПРІОРИТЕТ 2.3.68 CTRL+UA: тематична відповідність НЕ достатня. REJECT вузькі технічні розбори несправностей, схеми паяння, ремонт, налаштування, програмні інструкції без справді нової значущої технології або наукового результату. Навіть якісний матеріал для фахівців не є новиною для широкої аудиторії. Для PUBLISH причина й доказ мають назвати конкретну новизну та інтерес для звичайного читача. Не відсікай справжню складну науку.',
        'creative': 'ПРІОРИТЕТ 2.3.68 ПРОДАНО!: оригінальний візуальний дизайн, новинка з цікавою формою, матеріалами, кольоровим рішенням або колаборацією самі по собі є достатньою редакційною цінністю. Не вимагай технічного прориву, продажів або вірусності. Ціна та дата виходу є корисними фактами, НЕ причиною для REJECT. Відхиляй лише рутинні рекламні оголошення та каталоги без цікавої ідеї.',
        'regional': 'ПРІОРИТЕТ 2.3.68 ГРОМАДИ: не служба онлайн-сповіщень. REJECT тривоги, відбої, поточний рух повітряних загроз, затори, оперативне перекриття/відновлення руху та інші хвилинні статуси навіть від офіційного джерела. REJECT усі новинні дайджести/підсумки дня чи тижня; не виділяй з них окремі новини. Не плутай з первинним офіційним звітом про підтверджені наслідки однієї події. REJECT фото без події, зокрема фото погоди з типовим закликом до обережності без підтверджених значущих наслідків або конкретних практичних обмежень. REJECT нагадування без нових фактів, протокольні заходи без результату та повідомлення про давні події без нового результату; дата публікації не є датою події. Приймай підтверджені наслідки, рішення, послуги, чинні графіки й планові зміни маршрутів. Одне повне самодостатнє речення з конкретним фактом достатньо; підпис без події, неназвані наслідки або згадка про коментар без його змісту не є новиною.'
    }.get(role(channel), '') + ('\n' + GUIDANCE + '\n' + REGIONAL_GUIDANCE + '\n2.3.77: одна подія; відхиляй незалежні інциденти в одному джерелі. Для практичного повідомлення збережи конкретні тарифи, маршрути або інші необхідні умови. Участь у форумі без нового рішення чи результату не є новиною. 2.3.78: Не вважай саму адресу зупинки або номер маршруту подією; потрібна підтверджена дія чи наслідок. Розрізняй завершене пошкодження з конкретним місцем і поточну загрозу. Не додумуй подію за фото чи відео. Представлення громади та загальні наміри співпраці без конкретного результату не є новиною.' if role(channel) == 'regional' else '')


def copy_guidance(channel: Any) -> str:
    from .editorial_policy_2389 import COPY_CREATIVE_RULE, REGIONAL_RULE
    if role(channel) == 'creative':
        return COPY_CREATIVE_RULE + ' ПРІОРИТЕТ 2.3.70: залишай у центрі історії лише універсально цікавий підтверджений факт, а не локальну або професійну довідку. Починай із підтвердженої цікавої ідеї, яку хочеться переказати; не перетворюй текст на опис товару. ПРІОРИТЕТ 2.3.68: збережи підтверджену ціну продукту з валютою та дату релізу, якщо вони є у SOURCE. Не вигадуй, не конвертуй, не округлюй. Ціна доречна; прибирай лише рекламні заклики, промокоди, купівельні посилання. Поясни оригінальний дизайн навіть якщо немає технічної інновації.'
    if role(channel) == 'science':
        return 'ПРІОРИТЕТ 2.3.70: залишай у центрі історії лише універсально цікавий підтверджений факт, а не локальну або професійну довідку. Починай з конкретного підтвердженого факту, який хочеться переказати, без клікбейту. Перше речення про новий факт для широкої аудиторії. Несуттєве невідоме скорочення прибери або поясни функцію тільки за SOURCE; не вигадуй розшифрування.'
    from .editorial_integrity_2386 import GUIDANCE as guidance_2386
    from .editorial_policy_2391 import REGIONAL as guidance_2391
    return (REGIONAL_RULE + "\n" + guidance_2391 + "\n" + guidance_2386 + "\n" + selector_guidance(channel) + ' Перевіряй числовий масштаб та одиниці виміру; при суперечності в першоджерелі не вгадуй правильну суму. Не повторюй неоднозначне подвійне масштабування, наприклад 35 550 тисяч грн. Якщо сума невідома, збережи інші підтверджені факти, а не вигадуй число.') if role(channel) == 'regional' else ''

# Single unambiguous USD retail amount; multi-product prices or ambiguous
# currencies remain an editorial instruction, not a hard guessed association.
_USD = re.compile(r'(?i)(?:\bUSD\s*|US\$\s*|(?<![A-Za-z])\$\s*)(\d+(?:[.,]\d{2})?)(?!\d|[.,]\d)|\b(\d+(?:[.,]\d{2})?)\s*(?:USD|долар\w*\s+США)\b')
_PRICE_LABEL = re.compile(r'(?i)\b(?:MSRP|retail price|price|priced at|retails? for|costs?)\s*[:=]?\s*(?:USD\s*|US\$\s*|\$\s*)\d+')


def _amounts(text: str) -> set[str]:
    return {(a or b).replace(',', '.').removesuffix('.00') for a,b in _USD.findall(text)}


def copy_issues(channel: Any, article: Any, text: str) -> tuple[str, ...]:
    from .editorial_integrity_2377 import copy_issues as integrity_2377
    from .editorial_integrity_2379 import chronology_issues
    from .editorial_integrity_2382 import copy_issues as integrity_2382
    from .editorial_integrity_2384 import copy_issues as integrity_2384
    from .editorial_integrity_2385 import regional_copy_issues as integrity_2385
    from .editorial_integrity_2386 import copy_issues as integrity_2386
    new_issues = (*integrity_2386(role(channel),article,text), *(integrity_2385(article,text) if role(channel)=="regional" else ()), *integrity_2384(role(channel), article, text), *integrity_2382(role(channel), article, text), *integrity_2377(role(channel), article, text), *(chronology_issues(article, text) if role(channel) in ('science', 'creative') else ()))
    from .editorial_policy_2390 import copy_issues as issues_2390
    from .editorial_policy_2391 import copy_issues as issues_2391
    new_issues = (*new_issues, *issues_2390(role(channel),article,text), *issues_2391(role(channel),article,text))
    from .editorial_voice_2392 import copy_issues as issues_2392
    new_issues = (*new_issues, *issues_2392(role(channel), article, text))
    from .editorial_policy_244 import voice_issue
    if role(channel) and (issue := voice_issue(text)):
        new_issues = (*new_issues, issue)
    from .editorial_policy_247 import copy_issue as copy_247
    if role(channel) and (issue := copy_247(text)):
        new_issues = (*new_issues, issue)
    if role(channel) == 'creative':
        from .editorial_policy_2388 import price_issue
        if issue := price_issue(article, text):
            new_issues = (*new_issues, issue)
        raw = re.split(r'(?i)Read Full Article|What to Read Next|Related Stories', field(article, 'raw_text'), maxsplit=1)[0]
        amounts = _amounts(raw)
        if len(amounts) == 1 and _PRICE_LABEL.search(raw) and not amounts <= _amounts(text):
            return (*new_issues, 'CREATIVE_CONFIRMED_PRICE_MISSING_2368: збережи точну підтверджену ціну USD')
    if role(channel) == 'regional':
        from .editorial_policy_2389 import empty_credit
        if empty_credit(text):
            new_issues = (*new_issues, 'MONITORING_CONTEXTLESS_CAMPAIGN_COPY_2389: назви тему або підтверджений корисний факт')
        from .numeric_schedule_2313 import schedule_row_issues_2368
        from .regional_integrity_2376 import copy_issues as integrity_issues
        from .regional_integrity_2378 import copy_issues as integrity_2378
        from .editorial_integrity_2379 import numeric_issues
        return (*numeric_issues(article, text), *schedule_row_issues_2368(field(article,'raw_text'), text), *integrity_issues(article, text), *new_issues, *integrity_2378(article, text))
    return new_issues
