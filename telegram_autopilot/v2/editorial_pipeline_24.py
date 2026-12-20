"""Opt-in 2.4 editorial path. No Telegram calls; legacy safety gates remain.
Receipts bind accepted stage results to exact source, policy and stage input.
"""
from __future__ import annotations
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from .editorial_core_24 import COMMON, lane_policy, clean_source, field
from .editorial_policy_244 import guidance, VOICE, voice_issue, regional_reason
from .editorial_policy_245 import TIME_RULE, VOICE_RULE, POSITIVE, copy_issue
from .editorial_policy_247 import CREATIVE_SELECTION, CREATIVE_REVIEW, COPY_GUIDANCE
from .editorial_engine_248 import evidence_spans, numbered_source, resolve_evidence, owner_context, proofread_draft
from .loghub import event
from . import newsdesk_2427 as desk
from . import newsdesk_2429 as desk29
from . import owner_selection_2428 as calibration
from .regional_context_2410 import REGIONAL_GUIDANCE, verified_community
from .editorial_policy_2415 import REVISION as CREATIVE_REVISION, RULE as CREATIVE_RULE_2415, REVIEW_RULE as CREATIVE_REVIEW_2415, source_reason as creative_reason_2415

from .writing_quality_2416 import REVISION as COPY_REVISION, WRITING_RULE, copy_issues, diagnostics, paid_copy_identity
from .editorial_policy_2420 import REVISION as SCIENCE_REVISION, RULE as SCIENCE_RULE, REVIEW_RULE as SCIENCE_REVIEW, source_reason as science_reason_2420

from .editorial_style_2421 import REVISION as STYLE_REVISION, writer_rules as newsroom_writer, review_rules as newsroom_review, hard_issues as newsroom_issues, inspect_spelling

VERSION = '24-release-v1'  # Existing accepted/carryover receipts remain readable.

class ManualReview24(Exception):
    """A bounded editorial failure: never restart the paid pipeline automatically."""

@dataclass(frozen=True)
class StoryBrief:
    decision: str
    reason_uk: str
    lead_fact_uk: str
    lead_evidence: str
    supporting_facts: tuple[dict, ...]
    must_keep: tuple[dict, ...]
    event_signature: dict
    uncertainty_uk: str
    media_intent: str
    reject_code: str = ''
    event_type: str = ''


def lane(channel):
    # New path uses an explicitly configured role. No channel-id fallback.
    from .editorial_human_calibration_236 import _role
    if str(getattr(channel,'mode',''))=='monitoring' and getattr(channel,'pipeline_v3','off')=='on':
        return 'regional'
    return _role(channel)


def enabled(channel):
    return getattr(channel, 'pipeline_v3', 'off') == 'on' and bool(lane(channel))


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def key(channel, article, *parts):
    return digest(VERSION, channel.id, lane(channel), repr(channel.policy),
                  field(article,'source_id'),field(article,'canonical_source_url'),field(article,'source_url'),
                  field(article,'source_published_at'),field(article,'title'),field(article,'raw_text'),*parts)


def get_receipt(store, aid, stage, token):
    with store.connect() as con:
        row=con.execute('SELECT payload_json FROM editorial_receipts_24 WHERE article_id=? AND stage=? AND digest=?', (aid,stage,token)).fetchone()
    return json.loads(row[0]) if row else None


def put_receipt(store, aid, stage, token, payload):
    with store.connect() as con:
        con.execute('INSERT INTO editorial_receipts_24(article_id,stage,digest,payload_json) VALUES(?,?,?,?) ON CONFLICT(article_id,stage,digest) DO UPDATE SET payload_json=excluded.payload_json',
                    (aid,stage,token,json.dumps(payload,ensure_ascii=False,separators=(',',':'))))


def _source(article):
    return clean_source(str(field(article,'raw_text')),str(field(article,'title')))


def _bounded_source(article):
    # Do not silently remove evidence from the tail. A long source is a manual
    # development hold until excerpt selection is explicitly implemented.
    source=_source(article)
    if not source.strip() or len(source)>24000:
        raise ManualReview24('SOURCE_EMPTY_OR_EXCERPT_REQUIRED')
    return source


def _block(instructions, **data):
    raw=json.dumps(data,ensure_ascii=False,sort_keys=True)
    nonce=digest(raw)[:16]
    while nonce in raw: nonce=digest(nonce)[:16]
    return instructions+'\nSOURCE:\n<<<DATA '+nonce+'>>>\n'+raw+'\n<<<END DATA '+nonce+'>>>'


def _str(obj,k,maximum=500,required=True):
    v=obj.get(k,'')
    if not isinstance(v,str) or len(v)>maximum or (required and not v.strip()):
        raise ValueError('BRIEF24_FIELD_'+k)
    return v.strip()


def _reason(obj):
    # Older selector/reviewer models occasionally use the legacy field name.
    # Accept the exact nonempty diagnostic, never synthesize an approval reason.
    reason=obj.get('reason_uk',obj.get('reason',''))
    if 'reason_uk' in obj and 'reason' in obj and obj['reason_uk']!=obj['reason']:
        raise ValueError('BRIEF24_CONFLICTING_REASON')
    if not isinstance(reason,str) or not reason.strip() or len(reason)>1200:
        raise ValueError('BRIEF24_FIELD_reason_uk')
    return reason.strip()


def parse_brief(raw, source, *, regional=False):
    obj=json.loads(raw)
    if not isinstance(obj,dict): raise ValueError('BRIEF24_OBJECT')
    decision=_str(obj,'decision',10)
    reason=_reason(obj)
    code=_str(obj,'reject_code',40,False)
    if decision=='reject':
        if code not in {'off_topic','routine_pr','catalog','no_new_fact','thin_source','unsafe','other'}:
            raise ValueError('BRIEF24_REJECT_CODE')
        return StoryBrief(decision,reason,'','',(),(),{},'','none',code)
    if decision!='publish' or code: raise ValueError('BRIEF24_DECISION')
    spans=evidence_spans(source)
    def evidence(v):return resolve_evidence(v,source,spans)
    def facts(k,n):
        values=obj.get(k)
        if not isinstance(values,list) or len(values)>n: raise ValueError('BRIEF24_FACT_LIST')
        out=[]
        for f in values:
            if not isinstance(f,dict): raise ValueError('BRIEF24_FACT')
            out.append({'fact_uk':_str(f,'fact_uk',300),'evidence':evidence(f.get('evidence'))})
        return tuple(out)
    sig=obj.get('event_signature')
    if not isinstance(sig,dict) or set(sig)!={'actor','action','object','place','date'}: raise ValueError('BRIEF24_SIGNATURE')
    sig={k:_str(sig,k,150,k in ('actor','action','object')) for k in sig}
    if sig['date']:
        from datetime import date
        try:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',sig['date']): raise ValueError()
            date.fromisoformat(sig['date'])
        except ValueError: raise ValueError('BRIEF24_DATE') from None
    media=_str(obj,'media_intent',20)
    if media not in ('none','image_ok','video_central'): raise ValueError('BRIEF24_MEDIA')
    event_type=_str(obj,'event_type',40,regional)
    if regional:
        from .editorial import MONITORING_EVENT_TYPES
        if event_type not in MONITORING_EVENT_TYPES or type(obj.get('settled')) is not bool: raise ValueError('BRIEF24_EVENT_TYPE')
        if event_type=='attack_summary' and obj.get('settled') is not True: raise ValueError('BRIEF24_UNSETTLED')
    return StoryBrief(decision,reason,_str(obj,'lead_fact_uk',300),evidence(obj.get('lead_evidence')),facts('supporting_facts',5),facts('must_keep',8),sig,_str(obj,'uncertainty_uk',300,False),media,event_type=event_type)


def _unique_rules(*blocks):
    seen=set(); out=[]
    for block in blocks:
        for line in str(block or '').splitlines():
            normalized=' '.join(line.split())
            if normalized and normalized not in seen:
                seen.add(normalized);out.append(line.strip())
    return '\n'.join(out)


def select_prompt(channel,article,source,*,owner_examples=None,hint="",recent_local_posts=None):
    role=lane(channel)
    lanes={
      'science':SCIENCE_RULE,
      'creative':CREATIVE_SELECTION+' '+CREATIVE_RULE_2415,
      'regional':'ГРОМАДИ: підтверджені наслідки, завершені події, рішення, довготривалі зміни, цікаві місцеві історії. Тільки підсумковий фактаж: не анонси, запрошення, онлайн-заходи. REJECT усі миттєві статуси: тривога, рух загроз, перші вибухи, затори, реверс, перекриття, відновлення руху, короткі відключення, щоденні графіки, протокол без результату, дайджест, повтор без нового факту.'}
    instructions='\n'.join((COMMON,
      'Оціни новизну й цінність для аудиторії, не жанр. Дата джерела ≠ дата події; історія/річниця допустима з контекстом. Не дублюй факти. evidence і lead_evidence: ID уривка E0001 або точна цитата source 12–320 символів, не меню. Не перекладай.',
      'JSON: decision publish|reject, reason_uk, reject_code (порожній при publish; off_topic|routine_pr|catalog|no_new_fact|thin_source|unsafe|other при reject). Publish: lead_fact_uk, lead_evidence, supporting_facts (0–5) і must_keep (0–8), масиви {fact_uk,evidence}; event_signature {actor,action,object,place,date} (actor/action/object обов’язкові; date точна YYYY-MM-DD або порожня); uncertainty_uk; media_intent none|image_ok|video_central. Reject: лише перші три поля.',
      'Сумісні додаткові правила оператора (актуальна політика має пріоритет):',_unique_rules(channel.policy.rejection_rules,channel.policy.selection_rules,channel.policy.selector_extra_prompt), "ОСТАННЄ ОБОВ’ЯЗКОВЕ ПРАВИЛО ВЛАСНИКА 2.4.4 (актуальна редакція): "+lanes.get(role,''),POSITIVE.get(role,'')))
    if role=='regional':
        from .editorial import MONITORING_EVENT_TYPES
        instructions+='\n'+REGIONAL_GUIDANCE
        instructions+='\nДля publish: event_type (один із '+', '.join(MONITORING_EVENT_TYPES)+'), settled (JSON true/false). supporting_facts і must_keep — масиви (можуть бути []); кожен факт має evidence. Використовуй ID E0001, E0002 тощо саме з SOURCE; не вигадуй ID.'
    instructions+='\nЛише JSON, не змішуй формати.'
    if role=='regional': instructions+=' Для publish обов’язкові event_type з наведеного переліку та settled (true/false), не пропускай їх.'
    data=dict(title=str(field(article,'title')),date=str(field(article,'source_published_at')),source=numbered_source(source))
    if role=='regional' and (community:=verified_community(article)): data['verified_community']=community+' громада'
    if owner_examples: data['owner_examples']=owner_examples
    if role=='regional' and recent_local_posts:
        data['recent_local_posts']=recent_local_posts
        instructions += "\nRECENT_LOCAL_POSTS — лише контекст для повторів, не SOURCE і не докази фактів. Не дублюй без суттєвої нової інформації; не об’єднуй різні події."
    instructions+=" "+desk.SELECT.get(role,"")+desk.advice(role,article)+hint+" "+desk29.SELECT.get(role,"")
    return _block(instructions,**data)


def choose(engine,channel,article):
    from .editorial import EditorialOutcome
    from .domain import Decision
    from .editorial_policy_244 import source_reason
    if reason := desk.issue(lane(channel),article) or source_reason(lane(channel),article):
        return EditorialOutcome(Decision.REJECT,reason=reason,fit_score=0)
    source=_bounded_source(article); aid=int(field(article,'id')); token=key(channel,article,'brief'); regional=lane(channel)=='regional'
    cached=get_receipt(engine.store,aid,'brief',token)
    if cached is not None and lane(channel)=='creative' and cached.get('creative_revision')!=CREATIVE_REVISION:
        old_brief=parse_brief(cached['raw'],source,regional=regional)
        if old_brief.decision=='publish': cached=None
    if cached is not None and lane(channel)=='science' and cached.get('science_revision')!=SCIENCE_REVISION:
        old_brief=parse_brief(cached['raw'],source,regional=regional)
        if old_brief.decision=='publish': cached=None
    if cached is None:
        context,diag=owner_context(lane(channel),article,source)
        latest,cal_diag=calibration.context(lane(channel),article)
        if latest: context=latest
        if cal_diag:event('editorial','owner selection 2428 advisory',channel_id=channel.id,article_id=aid,**cal_diag)
        event('editorial','editorial engine 248 advisory',channel_id=channel.id,article_id=aid,**diag)
        r=engine.gateway.run(select_prompt(channel,article,source,owner_examples=context,hint=desk.update_hint(engine.store,channel,article,source) if regional else "",recent_local_posts=desk29.recent_context(engine.store,channel,article) if regional else None),validator=lambda raw:parse_brief(raw,source,regional=regional),purpose='monitoring_selector' if regional else 'editorial_selector',max_output_tokens=1800,json_mode=True,timeout_seconds=45,wire_contract="story_brief_24")
        brief=parse_brief(r.text,source,regional=regional); cached={'raw':r.text,'provider':r.provider,'model':r.model}
        if lane(channel)=='creative': cached['creative_revision']=CREATIVE_REVISION
        if lane(channel)=='science': cached['science_revision']=SCIENCE_REVISION
        put_receipt(engine.store,aid,'brief',token,cached)
    else: brief=parse_brief(cached['raw'],source,regional=regional)
    if regional and brief.decision=='publish' and brief.event_type in (channel.policy.blocked_event_types() | {'alert_threat','attack_in_progress','private_ad','missing_person','repost','ritual'}):
        return EditorialOutcome(Decision.REJECT, reason='MONITORING_EVENT_TYPE_BLOCKED: '+brief.event_type, fit_score=0)
    return EditorialOutcome(Decision.PUBLISH if brief.decision=='publish' else Decision.REJECT,
        reason='STORY_BRIEF_24: '+brief.reason_uk,angle=brief.lead_fact_uk,fit_score=80 if brief.decision=='publish' else 0,provider=cached['provider'],model=cached['model'])


def brief_for(store,channel,article):
    cached=get_receipt(store,int(field(article,'id')),'brief',key(channel,article,'brief'))
    if not cached: raise ManualReview24('STORY_BRIEF_MISSING_OR_CHANGED')
    brief=parse_brief(cached['raw'],_bounded_source(article),regional=lane(channel)=='regional')
    if brief.decision!='publish': raise ManualReview24('STORY_BRIEF_REJECTED')
    return brief


def writer_prompt(channel,article,source,brief,hard,*,hint=""):
    rules='\n'.join((COMMON,'Напиши українську Telegram-новину. Розкрий механізм, контекст і результат; для дизайну — оригінальну ідею, не каталог. Збережи must_keep; не вигадуй розшифрування скорочень. Без футера.',
        'Жорсткий максимум '+str(hard)+' символів. Поверни лише текст.',
        ('Спочатку місцева подія і наслідки, точна географія, час, адреси, маршрути, атрибуція. Одне завершене речення достатнє. ' if lane(channel)=='regional' else '')+'Сумісні правила стилю оператора: '+channel.policy.writing_rules+'\n'+channel.policy.style_rules+'\n'+channel.policy.writer_extra_prompt))
    from .source_attribution import source_body_context_name
    named=source_body_context_name(channel,article)
    if named: rules+='\nНазви підтверджене джерело в тілі відповідно до налаштувань каналу.'
    rules += "\nГолос редакції без «за матеріалом» і «Незвичне тут». Дата події ≠ дата публікації; річницю назви першою, з числом і датою. Стару подію не подавай як нову."
    rules += '\n'+COPY_GUIDANCE+'\n'+WRITING_RULE
    if lane(channel)=='science':
        rules += '\nCTRL+UA: постав підтверджений факт, практичну зміну чи науковий результат у перше речення. Не вигадуй застосування.'
        from .science_reader_clarity_243 import ACRONYM_GUIDANCE_2375
        rules += '\n'+ACRONYM_GUIDANCE_2375
    if lane(channel)=='regional':
        rules += '\n'+REGIONAL_GUIDANCE
        if community:=verified_community(article): rules+='\nПідтверджена назва громади з реєстру джерел: '+community+' громада. Назви її у відповідному відмінку, не замінюй назву містом.'
    rules += '\n'+newsroom_writer(lane(channel),channel,article,hard)
    rules+=" "+desk.WRITE.get(lane(channel),"")+desk.advice(lane(channel),article)+hint+" "+desk29.WRITE
    return _block(rules,title=str(field(article,'title')),source=source,source_published_at=str(field(article,'source_published_at')),brief=asdict(brief),source_name=named)


CHECKS=('lead','grounded','complete','natural_ukrainian','no_padding')
def parse_review(raw,text,*,spelling_words=()):
    obj=json.loads(raw)
    if not isinstance(obj,dict): raise ValueError('REVIEW24_OBJECT')
    # A legacy key is an alias only; no missing verdict or checks are inferred.
    if 'decision' in obj:
        if 'verdict' in obj and obj['verdict']!=obj['decision']:
            raise ValueError('REVIEW24_CONFLICTING_VERDICT')
        obj={**obj,'verdict':obj.get('verdict',obj['decision'])}
    v=_str(obj,'verdict',10); reason=_reason(obj); checks=obj.get('checks'); issues=obj.get('issues')
    if not isinstance(checks,dict) or set(checks)!=set(CHECKS) or any(type(x) is not bool for x in checks.values()): raise ValueError('REVIEW24_CHECKS')
    if not isinstance(issues,list) or len(issues)>6: raise ValueError('REVIEW24_ISSUES')
    if v=='publish':
        if spelling_words:
            ok=obj.get('spelling_ok')
            if not isinstance(ok,list) or any(not isinstance(w,str) for w in ok) or sorted(ok)!=sorted(spelling_words):
                raise ValueError('REVIEW2421_SPELLING_NOT_ADJUDICATED')
        from .editorial_policy_2390 import contradiction
        from .editorial_voice_2392 import contradictory_approval
        if not all(checks.values()) or issues or contradiction(reason) or contradictory_approval(reason) or reason.strip().upper().startswith('NO_STORY:'): raise ValueError('REVIEW24_CONTRADICTION')
    elif v in ('fix','reject'):
        if v=='fix' and reason.strip().upper().startswith('NO_STORY:'): raise ValueError('REVIEW24_CONTRADICTION')
        if all(checks.values()) or not issues: raise ValueError('REVIEW24_CONTRADICTION')
        for i in issues:
            if not isinstance(i,dict): raise ValueError('REVIEW24_ISSUE')
            q=_str(i,'quote',1000)
            if text.count(q)!=1: raise ValueError('REVIEW24_QUOTE_NOT_UNIQUE')
            aliases={'spelling':'calque','grammar':'calque','typo':'calque','orthography':'calque','repetition':'padding','redundancy':'padding'}
            if isinstance(i.get('type'),str) and i['type'] in aliases: i['type']=aliases[i['type']]
            if not isinstance(i.get('type'),str) or i.get('type') not in ('ungrounded','missing_fact','lost_lead','calque','padding','wrong_number','other'): raise ValueError('REVIEW24_TYPE')
            if v=='fix' and ('replacement' not in i or not isinstance(i['replacement'],str) or len(i['replacement'])>1000): raise ValueError('REVIEW24_REPLACEMENT')
    else: raise ValueError('REVIEW24_VERDICT')
    return {**obj,'reason_uk':reason}


def review_prompt(article,source,brief,text,channel=None,*,spelling=None):
    role=lane(channel) if channel is not None else ''
    policy={'regional':'Відхиляй оперативні статуси, анонси та онлайн-заходи без рішення; підтверджені підсумки допустимі. '+REGIONAL_GUIDANCE+' Незалежно встанови основну тему SOURCE, не довіряй BRIEF, якщо він підмінив її. При підміні теми verdict=reject.', 'science':SCIENCE_REVIEW+' Незнайоме скорочення поясни за SOURCE або заміни підтвердженим описом; якщо local QA вимагає цього, запропонуй fix, не publish.', 'creative':'ПРОДАНО!: не каталог, не вузька довідка. '+CREATIVE_REVIEW+' '+CREATIVE_REVIEW_2415}.get(role,'')
    rules=COMMON+'\n'+policy+('\nНезалежно звір POST із SOURCE, не лише BRIEF. Збережи дати, атрибуцію, умови, must_keep й невизначеність. '
        'Ти контролер, не автор. Текст має звучати самостійним голосом редакції. Не ремонтуй слабку тему. За справді непридатної теми: reject, lead=false, reason_uk почни NO_STORY:, унікальна цитата POST. За виправної подачі — fix. Не вимагай службових фактчек-застережень; збережи істотну невизначеність і конкретну атрибуцію. '
        'JSON verdict publish|fix|reject, checks {lead,grounded,complete,natural_ukrainian,no_padding}: усі булеві; '
        'reason_uk до 240 символів; issues (0–6) [{type,quote,replacement}]. '
        'type: ungrounded|missing_fact|lost_lead|calque|padding|wrong_number|other. '
        'lead — головний факт на початку; grounded — факти в SOURCE; complete — істотне збережено; '
        'natural_ukrainian — грамотність; no_padding — без повторів. '
        'Для fix/reject quote — дослівний унікальний уривок POST до 1000 символів. '
        'Для fix replacement="", змістова правка потребує evidence — точну цитату SOURCE 12–320 символів; '
        'для пропущеного факту вкажи найближче речення. Publish: усі true, issues=[]. Для fix чи reject принаймні одна відповідна перевірка false та щонайменше один запис issues. Лише завершений JSON.')
    rules+='\n'+newsroom_review(role)
    if spelling and spelling.get('words'):
        rules+='\nЯкщо verdict=publish, додай spelling_ok: масив усіх точних слів з local_spelling.words, які після перевірки контексту справді нормативні або є коректними назвами/термінами. Якщо хоча б одне слово помилкове — fix, natural_ukrainian=false, issues із точною цитатою. Не підтверджуй помилку формально.'
    rules+=" "+desk.CLEAN+" "+desk.REVIEW.get(role,"")+desk.advice(role,article)
    if role: rules+=" "+desk29.REVIEW+" "+desk29.SELECT.get(role,"")
    return _block(rules,source=source,title=str(field(article,'title')),source_published_at=str(field(article,'source_published_at')),brief=asdict(brief),post=text,local_spelling=spelling or {'state':'NOT_CHECKED','words':[]})

def checked_review_prompt(article,source,brief,text,channel):
    spelling=inspect_spelling(text) if lane(channel) in ('science','creative','regional') else {'state':'NOT_APPLICABLE','words':[]}
    event('editorial','2421 spelling diagnostics',channel_id=channel.id,article_id=int(field(article,'id')),state=spelling['state'],candidate_count=len(spelling['words']))
    return review_prompt(article,source,brief,text,channel,spelling=spelling),tuple(spelling['words'])


def repair_exact(text,issues):
    spans=[]
    for i in issues:
        q=i['quote'].strip(); start=text.index(q); spans.append((start,start+len(q),i['replacement']))
    spans.sort()
    if any(a[1]>b[0] for a,b in zip(spans,spans[1:])): raise ManualReview24('OVERLAPPING_REPAIR')
    result=text
    for start,end,replacement in reversed(spans): result=result[:start]+replacement+result[end:]
    return result.strip()


def qa(channel,article,text):
    from .editorial import prepublish_quality_issues, _is_editorial_prompt_echo
    from .source_fact_integrity import non_overridable_quality_issues
    from .study_result_completeness_2347 import study_results_missing_2347
    from .terminal_text_guard_228 import incomplete_terminal_text_228
    extra = [desk.issue(lane(channel),article,text), desk29.copy_issue(lane(channel),article,text), *copy_issues(text, str(field(article,'raw_text'))), creative_reason_2415(lane(channel),article,text), study_results_missing_2347(article,text) if lane(channel)!='regional' else '', incomplete_terminal_text_228(text), voice_issue(text), copy_issue(article,text), regional_reason(article,text) if lane(channel)=='regional' else '']
    if _is_editorial_prompt_echo(text): extra.append('PROMPT_ECHO')
    return (*tuple(x for x in extra if x),*non_overridable_quality_issues(channel,article,text),*prepublish_quality_issues(channel,article,text))


def write(engine,channel,article,selection,hard):
    from .editorial import EditorialOutcome, _rc111_prepare_candidate
    from .domain import Decision
    if reason:=(science_reason_2420(lane(channel),article) or creative_reason_2415(lane(channel),article)):
        return EditorialOutcome(Decision.REJECT,reason=reason,fit_score=0)
    store=engine.store; aid=int(field(article,'id')); source=_bounded_source(article); brief=brief_for(store,channel,article)
    token=key(channel,article,'draft',asdict(brief),hard)
    # Existing paid drafts are retained, not regenerated; new deterministic QA applies.
    cached=get_receipt(store,aid,'draft',token)
    if cached is None:
        r=engine.gateway.run(writer_prompt(channel,article,source,brief,hard,hint=desk.update_hint(store,channel,article,source) if lane(channel)=="regional" else ""),purpose='writer',max_output_tokens=1200,timeout_seconds=60)
        text=_rc111_prepare_candidate(channel,article,r.text,hard_max_chars=hard,min_chars=0,truncate=False)
        from .publication_markup_2347 import normalize_plaintext_markup_2347
        text=normalize_plaintext_markup_2347(text)
        if lane(channel)=='regional':
            from .publisher import strip_monitoring_system_placeholders
            from ..fact_guard import clean_orphan_video_cues
            text=clean_orphan_video_cues(strip_monitoring_system_placeholders(text))
        if store.source_strip_body_links(int(field(article,'source_id',0))):
            from .publisher import _strip_all_publication_links
            text=_strip_all_publication_links(text)
        text,proof=proofread_draft(text,source,hard)
        event('editorial','editorial engine 248 proofread',channel_id=channel.id,article_id=aid,**proof)
        cached={'text':text,'provider':r.provider,'model':r.model}; put_receipt(store,aid,'draft',token,cached)
    if not paid_copy_identity(cached.get('provider'),cached.get('model')):
        raise ManualReview24('COPY2416_DRAFT_AUTHOR_UNVERIFIED')
    text=cached['text']; draft=text
    # Preserve the draft for a manual decision; never regenerate it on QA failure.
    store.update_article(aid,draft_text=draft)
    draft_issues=(*qa(channel,article,text), *(('COPY2416_HARD_LENGTH',) if len(text)>hard else ()))
    revision=(COPY_REVISION, STYLE_REVISION, CREATIVE_REVISION) if lane(channel)=='creative' else (COPY_REVISION, STYLE_REVISION, SCIENCE_REVISION) if lane(channel)=='science' else (COPY_REVISION, STYLE_REVISION)
    review_token=key(channel,article,'review_244',asdict(brief),text,*revision)
    if draft_issues:
        review_token=key(channel,article,'review_244',asdict(brief),text,'local_qa_2411',tuple(str(i) for i in draft_issues),*revision)
    rv=get_receipt(store,aid,'review',review_token)
    if rv is None:
        prompt,spelling_words=checked_review_prompt(article,source,brief,text,channel)
        if draft_issues: prompt='Локальна перевірка виявила недоліки: '+str(tuple(str(i)[:240] for i in draft_issues[:4]))+'. Не повертай publish для невиправленої чернетки. У checks познач відповідний недолік як false, issues не може бути порожнім. Якщо тему можна зберегти, поверни fix з точним quote, порожнім replacement та evidence з SOURCE; не вигадуй факти.\n'+prompt
        def validate_review(raw):
            parsed=parse_review(raw,text,spelling_words=spelling_words)
            if draft_issues and parsed['verdict']=='publish':
                raise ValueError('REVIEW24_LOCAL_QA_UNRESOLVED')
            return parsed
        r=engine.gateway.run(prompt,validator=validate_review,purpose='reader_gate',max_output_tokens=3072,json_mode=True,timeout_seconds=45,wire_contract='story_review_24')
        rv=validate_review(r.text); put_receipt(store,aid,'review',review_token,rv)
    else: rv=parse_review(json.dumps(rv,ensure_ascii=False),text)
    if calibration.can_repair_reject(rv,lane(channel)):
        event('editorial','copy-only rejection routed to bounded repair 2428',channel_id=channel.id,article_id=aid)
        rv={**rv,'verdict':'fix'}
    if rv['verdict']=='reject':
        if lane(channel)=='science' and rv['reason_uk'].upper().startswith('NO_STORY:'):
            return EditorialOutcome(Decision.REJECT,reason='SCIENCE_NO_STORY_2420: '+rv['reason_uk'],fit_score=0)
        if lane(channel)=='creative' and rv['reason_uk'].upper().startswith('NO_STORY:'):
            return EditorialOutcome(Decision.REJECT,reason='CREATIVE_NO_STORY_2417: '+rv['reason_uk'],fit_score=0)
        raise ManualReview24('REVIEW_REJECT')
    if rv['verdict']=='fix':
        # Reviewer supplies diagnostics only. Never splice its replacement
        # into public copy; a single paid final-editor result is cached.
        repair_token=key(channel,article,'paid_repair_2416',review_token,text,hard)
        candidate=get_receipt(store,aid,'paid_repair_2416',repair_token)
        if candidate is None:
            prompt=writer_prompt(channel,article,source,brief,hard).split('\nSOURCE:\n',1)[0]
            prompt=_block(prompt+'\nВиправ також локальні недоліки, поясни чи прибери зайве скорочення. Виправ конкретний недолік за діагностикою. Перепиши зв’язно і грамотно, не копіюй коментарі контролера, не скорочуй змістовні абзаци, зберігай механізм, результат та усі істотні факти SOURCE. Поверни лише повний готовий текст.',source=source,brief=asdict(brief),draft=text,diagnostics=diagnostics(rv),local_issues=tuple(str(i)[:240] for i in draft_issues[:6]))
            r=engine.gateway.run(prompt,purpose='final_editor',max_output_tokens=1200,timeout_seconds=60)
            revised=_rc111_prepare_candidate(channel,article,r.text,hard_max_chars=hard,min_chars=0,truncate=False)
            from .publication_markup_2347 import normalize_plaintext_markup_2347
            revised=normalize_plaintext_markup_2347(revised)
            if lane(channel)=='regional':
                from .publisher import strip_monitoring_system_placeholders
                from ..fact_guard import clean_orphan_video_cues
                revised=clean_orphan_video_cues(strip_monitoring_system_placeholders(revised))
            if store.source_strip_body_links(int(field(article,'source_id',0))):
                from .publisher import _strip_all_publication_links
                revised=_strip_all_publication_links(revised)
            candidate={'text':revised,'provider':r.provider,'model':r.model}
            put_receipt(store,aid,'paid_repair_2416',repair_token,candidate)
        if not paid_copy_identity(candidate.get('provider'),candidate.get('model')):
            raise ManualReview24('COPY2416_REPAIR_AUTHOR_UNVERIFIED')
        text=candidate['text']
        if not text or text==draft or len(text)>hard or qa(channel,article,text):
            raise ManualReview24('PAID_REPAIR_2416_QA')
        if lane(channel) in ('science','creative') and rv['issues'] and all(i.get('type')=='calque' for i in rv['issues']):
            from .full_story_2357 import final_story_loss_2357
            if issue:=final_story_loss_2357(draft,text,hard): raise ManualReview24(issue)
        confirmation_token=key(channel,article,'repair_review_2416',repair_token,text,STYLE_REVISION)
        confirmation=get_receipt(store,aid,'repair_review',confirmation_token)
        if confirmation is None:
            prompt,spelling_words=checked_review_prompt(article,source,brief,text,channel)
            r=engine.gateway.run(prompt,validator=lambda raw:parse_review(raw,text,spelling_words=spelling_words),purpose='reader_gate',max_output_tokens=3072,json_mode=True,timeout_seconds=45,wire_contract='story_review_24')
            confirmation=parse_review(r.text,text,spelling_words=spelling_words)
            put_receipt(store,aid,'repair_review',confirmation_token,confirmation)
        confirmation=parse_review(json.dumps(confirmation,ensure_ascii=False),text)
        if confirmation['verdict']!='publish':
            if lane(channel)=='science' and confirmation['verdict']=='reject' and confirmation['reason_uk'].upper().startswith('NO_STORY:'):
                return EditorialOutcome(Decision.REJECT,reason='SCIENCE_NO_STORY_2420: '+confirmation['reason_uk'],fit_score=0)
            if lane(channel)=='creative' and confirmation['verdict']=='reject' and confirmation['reason_uk'].upper().startswith('NO_STORY:'):
                return EditorialOutcome(Decision.REJECT,reason='CREATIVE_NO_STORY_2417: '+confirmation['reason_uk'],fit_score=0)
            raise ManualReview24('PAID_REPAIR_2416_REJECTED')
        rv=confirmation
        review_token=confirmation_token
        cached=candidate
    final_issues=qa(channel,article,text) if text else ('EMPTY',)
    if not text or len(text)>hard or final_issues:
        detail='; '.join(str(i)[:240] for i in final_issues[:3]) or 'HARD_LENGTH'
        event('editorial','2411 final QA detail',channel_id=channel.id,article_id=aid,issues=detail)
        raise ManualReview24('FINAL_QA: '+detail)
    put_receipt(store,aid,'accepted',key(channel,article,'accepted',text),{'reason':rv['reason_uk'],'review_digest':review_token,'policy_244':True,'copy_revision':COPY_REVISION,'style_revision':STYLE_REVISION,'copy_provider':cached['provider'],'copy_model':cached['model'],**({'creative_revision':CREATIVE_REVISION} if lane(channel)=='creative' and rv['verdict']=='publish' else {}),**({'science_revision':SCIENCE_REVISION} if lane(channel)=='science' and rv['verdict']=='publish' else {})})
    return EditorialOutcome(Decision.PUBLISH,reason=selection.reason,angle=selection.angle,fit_score=selection.fit_score,draft_text=draft,final_text=text,provider=cached['provider'],model=cached['model'])


def acceptance(store,channel,article,text):
    if not enabled(channel): return ''
    rv=get_receipt(store,int(field(article,'id')),'accepted',key(channel,article,'accepted',text))
    return str(rv['reason']) if rv else ''


def central_video_intent(store,channel,article):
    if not enabled(channel): return None
    try: return brief_for(store,channel,article).media_intent=='video_central'
    except (ManualReview24,ValueError): return None

def requires_central_video(store,channel,article):
    return central_video_intent(store,channel,article) is True


def activate_configured_channels(store):
    """One-time per role, before workers start. Explicit off remains off.

    Carryover marks only existing READY text, not approval to send it. Those
    items retain all legacy source/reader/media/delivery checks.
    """
    activated = 0
    for row in store.list_channels(enabled_only=True):
        channel = store.get_channel(int(row['id']))
        from .monitoring_short_material_2352 import regional_dispatch_2367
        from dataclasses import replace
        if not lane(channel) and not regional_dispatch_2367(channel):
            continue
        # Regional carryover keys must use the role of the activated channel.
        channel=replace(channel,pipeline_v3='on')
        with store.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            if con.execute('SELECT 1 FROM editorial_pipeline_24 WHERE channel_id=?', (channel.id,)).fetchone():
                con.commit()
                continue
            ready = con.execute("SELECT * FROM articles WHERE channel_id=? AND stage='READY' AND decision='PUBLISH' AND final_text<>''", (channel.id,)).fetchall()
            for a in ready:
                token = key(channel, a, 'carryover', str(a['final_text']).strip())
                con.execute("INSERT OR IGNORE INTO editorial_receipts_24 VALUES(?, 'carryover', ?, '{}')", (a['id'], token))
            con.execute("INSERT INTO editorial_pipeline_24 VALUES(?, 'on')", (channel.id,))
            con.commit()
            activated += 1
    return activated


def carryover(store, channel, article, text):
    if not enabled(channel): return False
    return get_receipt(store, int(field(article,'id')), 'carryover', key(channel,article,'carryover',str(text).strip())) is not None


def _normalized(value):
    import unicodedata
    return ' '.join(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', str(value)).casefold(), re.UNICODE))


def _same_brief_event(current, prior):
    """Only exact normalized event identity and no additional claimed facts.
    Distinct/unknown dates and new details must not be suppressed. The old
    independent dedupe guards still operate. No inferred semantic equivalence.
    """
    a,b=current.event_signature,prior.event_signature
    if not a.get('date') or not b.get('date'): return False
    if any(_normalized(a[k]) != _normalized(b[k]) for k in ('actor','action','object','place','date')): return False
    if _normalized(current.lead_fact_uk) != _normalized(prior.lead_fact_uk): return False
    if _normalized(current.uncertainty_uk) != _normalized(prior.uncertainty_uk): return False
    def facts(brief):
        return {_normalized(x['fact_uk']) for x in (*brief.supporting_facts,*brief.must_keep)}
    return facts(current) <= facts(prior)


def brief_duplicate(store,channel,article,*,published_only=False):
    from .editorial_core_24 import eligible_duplicate_winner
    if not enabled(channel): return None
    try: current=brief_for(store,channel,article)
    except (ManualReview24,ValueError): return None
    with store.connect() as con:
        rows=con.execute("""SELECT a.* FROM articles a WHERE a.channel_id=? AND a.id<>? AND a.stage IN ('PUBLISHED','READY') AND datetime(CASE WHEN a.published_at<>'' THEN a.published_at ELSE a.discovered_at END)>=datetime('now',?) ORDER BY CASE WHEN a.stage='PUBLISHED' THEN 0 ELSE 1 END,a.id DESC LIMIT 350""",(channel.id,int(field(article,'id')),f'-{max(1,int(channel.dedupe_window_hours))} hours')).fetchall()
    for prior in rows:
        if not eligible_duplicate_winner(prior) or (published_only and prior['stage']!='PUBLISHED'): continue
        # READY with a missing/stale acceptance is not an eligible winner.
        if prior['stage']=='READY' and not acceptance(store,channel,prior,prior['final_text']): continue
        try: previous=brief_for(store,channel,prior)
        except (ManualReview24,ValueError): continue
        if _same_brief_event(current,previous): return int(prior['id'])
    return None


def revalidate_ready_244(store, gateway, channel, article, text):
    """One bounded review for pre-2.4.4 accepted editorial READY, not a new paid pipeline."""
    aid=int(field(article,'id'))
    token=key(channel,article,'accepted',text)
    if issue:=desk.issue(lane(channel),article,text) or desk29.copy_issue(lane(channel),article,text): return issue
    if issue:=science_reason_2420(lane(channel),article): return issue
    if issue:=creative_reason_2415(lane(channel),article,text): return issue
    accepted=get_receipt(store,aid,'accepted',token)
    if issues:=newsroom_issues(text,str(field(article,'raw_text'))): return issues[0]
    if issues:=copy_issues(text, str(field(article,'raw_text'))): return issues[0]
    if issue:=copy_issue(article,text): return issue
    from .editorial_policy_247 import source_reason as owner_247
    if issue:=owner_247(lane(channel),article): return issue
    if lane(channel)=='regional' and (issue:=regional_reason(article,text)): return issue
    creative=lane(channel)=='creative'
    science=lane(channel)=='science'
    if accepted and accepted.get('policy_244') and accepted.get('copy_revision')==COPY_REVISION and accepted.get('style_revision')==STYLE_REVISION and paid_copy_identity(accepted.get('copy_provider'),accepted.get('copy_model')) and (not creative or accepted.get('creative_revision')==CREATIVE_REVISION) and (not science or accepted.get('science_revision')==SCIENCE_REVISION): return ''
    if lane(channel)=='regional' and accepted and str(accepted.get('reason','')).startswith('verified deterministic '):
        return regional_reason(article,text) or voice_issue(text)
    if issue:=voice_issue(text): return issue
    if lane(channel)=='regional' and (issue:=regional_reason(article,text)): return issue
    # A historic Reader replacement cannot be certified as paid copy.
    # Exact prior paid acceptance or unchanged original paid draft proves authorship.
    # The prior creative judgment does not authorize publication under a new revision.
    if accepted and accepted.get('copy_revision')==COPY_REVISION and paid_copy_identity(accepted.get('copy_provider'),accepted.get('copy_model')):
        provider,model=accepted['copy_provider'],accepted['copy_model']
    else:
        provider,model=field(article,'ai_provider'),field(article,'ai_model')
        if str(field(article,'draft_text')).strip()!=text or not paid_copy_identity(provider,model):
            return 'COPY2416_READY_AUTHOR_UNVERIFIED'
    source=_bounded_source(article)
    try: brief=brief_for(store,channel,article)
    except (ManualReview24,ValueError):
        brief=StoryBrief('publish','carryover','','',(),(),{},'','none')
    review_token=key(channel,article,'ready_policy_244',text,COPY_REVISION,STYLE_REVISION,*((CREATIVE_REVISION,) if creative else (SCIENCE_REVISION,) if science else ()))
    previous=get_receipt(store,aid,'ready_policy_244',review_token)
    if previous is None:
        prompt,spelling_words=checked_review_prompt(article,source,brief,text,channel)
        r=gateway.run(prompt,validator=lambda raw:parse_review(raw,text,spelling_words=spelling_words),purpose='reader_gate',max_output_tokens=3072,json_mode=True,timeout_seconds=45,wire_contract='story_review_24')
        previous=parse_review(r.text,text,spelling_words=spelling_words)
        put_receipt(store,aid,'ready_policy_244',review_token,previous)
    if previous['verdict']!='publish':
        if science and previous['verdict']=='reject' and previous['reason_uk'].upper().startswith('NO_STORY:'):
            return 'SCIENCE_NO_STORY_2420: '+previous['reason_uk']
        if creative and previous['verdict']=='reject' and previous['reason_uk'].upper().startswith('NO_STORY:'):
            return 'CREATIVE_NO_STORY_2415: '+previous['reason_uk']
        return 'READY_POLICY_244: '+previous['reason_uk']
    put_receipt(store,aid,'accepted',token,{'reason':previous['reason_uk'],'policy_244':True,'copy_revision':COPY_REVISION,'style_revision':STYLE_REVISION,'copy_provider':provider,'copy_model':model,'review_digest':review_token,**({'creative_revision':CREATIVE_REVISION} if creative else {}),**({'science_revision':SCIENCE_REVISION} if science else {})})
    return ''
