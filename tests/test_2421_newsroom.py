"""Newsroom regression: actual observed copy excerpts + offline pipeline fixtures.
No live AI, Telegram, LanguageTool server, or operator database mutation.
"""
import json
import unittest
from types import SimpleNamespace as N
from unittest.mock import patch
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2 import editorial_style_2421 as style
from telegram_autopilot.v2 import editorial_policy_2420 as topic
from telegram_autopilot.v2.editorial_core_24 import lane_policy
from telegram_autopilot.v2.virality_2369 import guidance
from telegram_autopilot.v2.writing_quality_2416 import copy_issues
from telegram_autopilot.v2.domain import ChannelMode, DedupeProfile, EditorialRuntimeProfile, Decision
from telegram_autopilot.v2.cost_quality_232 import COPY_MODELS

policy=N(rejection_rules='',selection_rules='',selector_extra_prompt='',writing_rules='',style_rules='',writer_extra_prompt='',purpose='')
science=N(id=1,mode=ChannelMode.EDITORIAL,dedupe_profile=DedupeProfile.SCIENTIFIC_NEWS,editorial_runtime_profile=EditorialRuntimeProfile.STANDARD,dedupe_scientific_names=True,dedupe_compound_events=True,pipeline_v3='on',policy=policy)
creative=N(**{**vars(science),'id':2,'editorial_runtime_profile':EditorialRuntimeProfile.COMMERCIAL_EDITORIAL})
regional=N(**{**vars(science),'id':3,'mode':ChannelMode.MONITORING})
model=sorted(COPY_MODELS)[0]
SOURCE='Researchers tested a new solid-state battery. The prototype retained 90 percent of capacity after 400 cycles. The team has not yet demonstrated mass production.'
GOOD='Дослідники випробували нову твердотільну батарею. Після 400 циклів вона зберегла 90% місткості. Серійне виробництво ще не продемонстровано.'
BAD='Дослідники випробували репавовану батарею. Після 400 циклів вона зберегла 90% місткості. Серійне виробництво ще не продемонстровано.'
a=dict(id=4242,channel_id=1,title='New solid-state battery retains capacity after 400 cycles',raw_text=SOURCE,source_id=1,source_url='https://example.org/story',canonical_source_url='https://example.org/story',source_published_at='2026-12-14T10:00:00Z',draft_text=GOOD,ai_provider='openrouter',ai_model=model)
b=p.StoryBrief('publish','Новий результат','Батарея зберегла місткість','The prototype retained 90 percent of capacity after 400 cycles.',(),(),{'actor':'team','action':'tested','object':'battery','place':'','date':''},'','image_ok')
class Store:
    def __init__(self): self.receipts={}; self.updates=[]
    def update_article(self,*args,**kw): self.updates.append((args,kw))
    def source_strip_body_links(self,*args):return False

def get(s,aid,stage,key):return s.receipts.get((aid,stage,key))
def put(s,aid,stage,key,payload):s.receipts[aid,stage,key]=payload
def verdict(ok=True):
    return dict(verdict='publish' if ok else 'fix',reason_uk='Придатний текст.' if ok else 'Вигадане слово.',checks={k:(ok or k!='natural_ukrainian') for k in p.CHECKS},issues=[] if ok else [dict(type='calque',quote='репавовану',replacement='')])

class TestNewsroom(unittest.TestCase):
    def test_real_copy_excerpt_and_owner_typo(self):
        # Live 2.4.19 article 137152, published language defect.
        self.assertTrue(style.hard_issues('Deloitte не знає доказів, що дані опублікували в мережі.'))
        self.assertTrue(copy_issues(BAD,SOURCE)[0].startswith('COPY2421_LEXICAL'))
        # Real 2.3 copy excerpts 131666 and 131885; not owner-approved ground truth.
        for s in ['Раніше матеріали часто перевіряли у спрощених «напівелементах» із літієвим електродом.', 'На білборді зі Стівеном Каррі місяць став баскетбольним м’ячем.']:
            self.assertFalse(style.hard_issues(s))
    def test_source_quote_and_terms_preserved(self):
        self.assertFalse(style.hard_issues('У цитаті було «репавовану».','У цитаті було «репавовану».'))
        self.assertFalse(style.hard_issues('Прототип батареї з графітовим анодом використовує LiFePO4.'))
    def test_science_policy_compatibility(self):
        self.assertTrue(all(len(lane_policy(x))<1200 for x in ('science','creative','regional')))
        self.assertIn('SlutWalk Miami',guidance(science));self.assertIn('Тематичність є обов’язковою',guidance(science))
        self.assertIn('Не вимагай сенсації',p.select_prompt(science,a,SOURCE))
        self.assertIn('SCIENCE_',topic.source_reason('science',{'title':"Your SSD Will Always Have A Lower Capacity Then You Paid For - Here's Why"}))
    def test_full_story_writer_role(self):
        for ch in (science,creative):
            s=p.writer_prompt(ch,a,SOURCE,b,900)
            self.assertIn('700–850',s);self.assertIn('500–850',s);self.assertIn('350+',s);self.assertIn('BRIEF — план',s)
            self.assertIn('не більше 900',s);self.assertIn(SOURCE,s)
        s=p.writer_prompt(regional,a,SOURCE,b,900);self.assertNotIn('700–850',s);self.assertIn('Коротке джерело',s)
    def test_independent_review_full_story_and_grammar(self):
        s=p.review_prompt(a,SOURCE,b,GOOD,science,spelling={'state':'CHECKED','words':['репавовану']})
        self.assertIn('не як звіт',s);self.assertIn('natural_ukrainian=false',s);self.assertIn('локального словника',s);self.assertIn('репавовану',s);self.assertIn('NO_STORY:',s)
    def test_spelling_diagnostic_utf16_no_autocorrection(self):
        t='🚗 репавовану авто'
        obj={'matches':[dict(offset=3,length=10,rule=dict(issueType='misspelling',id='MORFOLOGIK_RULE_UK_UA'),replacements=[dict(value='змінено')]),dict(offset=-1,length=10,rule=dict(issueType='misspelling')),dict(offset=3,length=10,rule=dict(issueType='misspelling'))]}
        self.assertEqual(('репавовану',),style.spelling_matches(t,obj));self.assertEqual(t,'🚗 репавовану авто')
    def test_spelling_no_remote_endpoint(self):
        with patch('telegram_autopilot.language_tool_local._endpoint',return_value='https://example.org/v2/check'),patch.dict('os.environ',{'UA_FREE_DISABLE_LANGUAGETOOL':'0'}):
            self.assertEqual('NONLOCAL_DISABLED',style.inspect_spelling(BAD)['state'])
    def test_spelling_unavailable_distinct_from_clear(self):
        with patch.dict('os.environ',{'UA_FREE_DISABLE_LANGUAGETOOL':'1'}):
            self.assertEqual({'state':'DISABLED','words':[]},style.inspect_spelling(BAD))
    def test_old_ready_rechecks_once_preserving_paid_identity(self):
        s=Store();key=p.key(science,a,'accepted',GOOD);s.receipts[4242,'accepted',key]=dict(reason='old',policy_244=True,copy_revision=p.COPY_REVISION,copy_provider='openrouter',copy_model=model,science_revision=p.SCIENCE_REVISION)
        calls=[]
        class Gateway:
            def run(self,prompt,**kw):
                calls.append(prompt);raw=json.dumps(verdict());kw['validator'](raw);return N(text=raw)
        with patch.object(p,'get_receipt',get),patch.object(p,'put_receipt',put),patch.object(p,'brief_for',return_value=b),patch.object(p,'inspect_spelling',return_value={'state':'CHECKED','words':[]}),patch.object(p,'event'):
            self.assertEqual('',p.revalidate_ready_244(s,Gateway(),science,a,GOOD));self.assertEqual(1,len(calls));self.assertEqual(style.REVISION,s.receipts[4242,'accepted',key]['style_revision']);self.assertEqual('',p.revalidate_ready_244(s,Gateway(),science,a,GOOD));self.assertEqual(1,len(calls))
            self.assertIn('COPY2421_LEXICAL',p.revalidate_ready_244(s,Gateway(),science,a,BAD));self.assertEqual(1,len(calls))
    def test_paid_repair_and_reconfirmation(self):
        s=Store();calls=[]
        class Gateway:
            def run(self,prompt,**kw):
                purpose=kw['purpose'];calls.append(purpose)
                raw=BAD if purpose=='writer' else GOOD if purpose=='final_editor' else json.dumps(verdict(len(calls)>2))
                if kw.get('validator'):kw['validator'](raw)
                return N(text=raw,provider='openrouter',model=model)
        with patch.object(p,'get_receipt',get),patch.object(p,'put_receipt',put),patch.object(p,'brief_for',return_value=b),patch.object(p,'proofread_draft',side_effect=lambda t,*args:(t,{})),patch.object(p,'inspect_spelling',side_effect=lambda t:{'state':'CHECKED','words':['репавовану'] if 'репавовану' in t else []}),patch.object(p,'event'),patch.object(p,'qa',side_effect=lambda c,a,t:style.hard_issues(t,SOURCE)),patch('telegram_autopilot.v2.editorial._rc111_prepare_candidate',side_effect=lambda c,a,t,**kw:t):
            out=p.write(N(store=s,gateway=Gateway()),science,a,N(reason='new',angle='new',fit_score=80),900)
        self.assertEqual(Decision.PUBLISH,out.decision);self.assertEqual(GOOD,out.final_text);self.assertEqual(['writer','reader_gate','final_editor','reader_gate'],calls)
        self.assertEqual(style.REVISION,s.receipts[4242,'accepted',p.key(science,a,'accepted',GOOD)]['style_revision'])
    def test_no_approval_of_known_nonword(self):
        s=Store()
        class Gateway:
            def run(self,prompt,**kw):
                raw=BAD if kw['purpose']=='writer' else json.dumps(verdict());
                if kw.get('validator'):kw['validator'](raw)
                return N(text=raw,provider='openrouter',model=model)
        with patch.object(p,'get_receipt',get),patch.object(p,'put_receipt',put),patch.object(p,'brief_for',return_value=b),patch.object(p,'proofread_draft',side_effect=lambda t,*args:(t,{})),patch.object(p,'inspect_spelling',return_value={'state':'UNAVAILABLE','words':[]}),patch.object(p,'event'),patch.object(p,'qa',side_effect=lambda c,a,t:style.hard_issues(t,SOURCE)),patch('telegram_autopilot.v2.editorial._rc111_prepare_candidate',side_effect=lambda c,a,t,**kw:t):
            with self.assertRaisesRegex(ValueError,'REVIEW24_LOCAL_QA_UNRESOLVED'):
                p.write(N(store=s,gateway=Gateway()),science,a,N(reason='new',angle='new',fit_score=80),900)
        self.assertFalse(any(k[1]=='accepted' for k in s.receipts))
    def test_spelling_candidates_require_explicit_adjudication(self):
        raw=verdict()
        with self.assertRaisesRegex(ValueError,'REVIEW2421_SPELLING_NOT_ADJUDICATED'):
            p.parse_review(json.dumps(raw),GOOD,spelling_words=('анодом',))
        raw['spelling_ok']=['анодом']
        self.assertEqual('publish',p.parse_review(json.dumps(raw),GOOD,spelling_words=('анодом',))['verdict'])
    def test_existing_copy_loss_guard(self):
        from telegram_autopilot.v2.full_story_2357 import final_story_loss_2357
        self.assertTrue(final_story_loss_2357('Деталь. '*100,'Деталь. '*20,900))

if __name__=='__main__':unittest.main(verbosity=2)
