import sys, json, tempfile, unittest
from types import SimpleNamespace as N
from unittest.mock import patch
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2 import editorial_policy_2420 as r
from telegram_autopilot.v2 import editorial_owner_2368 as owner
from telegram_autopilot.v2.domain import ChannelMode,DedupeProfile,EditorialRuntimeProfile,Decision
from telegram_autopilot.v2.editorial import EditorialOutcome
from telegram_autopilot.v2.cost_quality_232 import COPY_MODELS

policy=N(rejection_rules='',selection_rules='',selector_extra_prompt='',writing_rules='',style_rules='',writer_extra_prompt='')
science=N(id=1,mode=ChannelMode.EDITORIAL,dedupe_profile=DedupeProfile.SCIENTIFIC_NEWS,editorial_runtime_profile=EditorialRuntimeProfile.STANDARD,dedupe_scientific_names=True,dedupe_compound_events=True,pipeline_v3='on',policy=policy)
creative=N(**{**vars(science),'id':2,'editorial_runtime_profile':EditorialRuntimeProfile.COMMERCIAL_EDITORIAL})
regional=N(**{**vars(science),'id':3,'mode':ChannelMode.MONITORING})
model=next(iter(COPY_MODELS))
text='Дослідники встановили новий механізм збереження енергії.'
def row(title,url='',raw='A research team reports a new mechanism for storing energy. The method was measured in a laboratory experiment.'):
 return dict(id=4242,channel_id=1,title=title,canonical_source_url=url,source_url=url,raw_text=raw,source_id=1,source_published_at='2026-12-14T10:00:00Z',draft_text=text,ai_provider='openrouter',ai_model=model)
neg=[row("World's oldest wild bird and prolific mother is back on the nest at age 75",'https://newatlas.com/biology/world-oldest-wild-bird-wisdom/'),row("Your SSD Will Always Have A Lower Capacity Then You Paid For - Here's Why",'https://www.bgr.com/2341530/ssd-usable-capacity-vs-total-differences-explained/')]
positive=row('Researchers discover a new mechanism for storing energy')
brief=p.StoryBrief('publish','Новий виміряний результат','Новий механізм', 'A research team reports a new mechanism for storing energy.',(),(),{'actor':'team','action':'reports','object':'mechanism','place':'','date':''},'','image_ok')
class Store:
 def __init__(self):self.receipts={};self.updates=[]
 def update_article(self,*a,**kw):self.updates.append((a,kw))
def get(s,aid,stage,key):return s.receipts.get((aid,stage,key))
def put(s,aid,stage,key,payload):s.receipts[aid,stage,key]=payload
class Tests(unittest.TestCase):
 def test_exact_examples(self):
  for a in neg:
   self.assertIn('SCIENCE_OWNER_REJECTED',r.source_reason('science',a));self.assertIn('2420',owner.source_reason(science,a))
 def test_url_binding(self):
  for a in neg:self.assertIn('2420',r.source_reason('science',{**a,'title':'Alternative headline','source_url':a['source_url']+'?utm=1'}))
 def test_classes(self):
  for title in ['75-year-old albatross returns to its nest','Why SSD usable capacity is lower than advertised','Actual storage of an SSD explained']:
   self.assertIn('2420',r.source_reason('science',row(title)))
 def test_innovation_not_hard_blocked(self):
  for title in ['New SSD architecture doubles usable capacity','Researchers discover a mechanism of longevity in albatrosses','New telescope reveals previously unknown stellar structures','New robot sorts waste autonomously','Researchers develop a solid state battery']:
   self.assertEqual('',r.source_reason('science',row(title)))
 def test_other_roles(self):
  for a in neg:
   for role in ['creative','regional','']:self.assertEqual('',r.source_reason(role,a))
 def test_before_ai(self):
  engine=N(store=None,gateway=None)
  for a in neg:
   self.assertEqual(Decision.REJECT,p.choose(engine,science,a).decision)
   self.assertEqual(Decision.REJECT,p.write(engine,science,a,None,900).decision)
   self.assertIn('2420',p.revalidate_ready_244(None,None,science,a,text))
 def test_prompts(self):
  self.assertIn(r.RULE,p.select_prompt(science,positive,positive['raw_text']))
  self.assertIn(r.REVIEW_RULE,p.review_prompt(positive,positive['raw_text'],brief,text,science))
  self.assertNotIn(r.RULE,p.select_prompt(creative,positive,positive['raw_text']))
  self.assertNotIn(r.REVIEW_RULE,p.review_prompt(positive,positive['raw_text'],brief,text,regional))
 def test_ready_review_revision(self):
  s=Store(); token=p.key(science,positive,'accepted',text);s.receipts[4242,'accepted',token]={'reason':'old','policy_244':True,'copy_revision':p.COPY_REVISION,'copy_provider':'openrouter','copy_model':model}
  calls=[]
  class Gateway:
   def run(self,prompt,**kw):
    calls.append(prompt);v=json.dumps({'verdict':'publish','reason_uk':'Новий підтверджений результат','checks':{k:True for k in p.CHECKS},'issues':[]});kw['validator'](v);return N(text=v)
  with patch.object(p,'get_receipt',get),patch.object(p,'put_receipt',put),patch.object(p,'brief_for',return_value=brief),patch.object(p,'copy_issues',return_value=[]),patch.object(p,'copy_issue',return_value=''),patch.object(p,'voice_issue',return_value=''):
   self.assertEqual('',p.revalidate_ready_244(s,Gateway(),science,positive,text));self.assertEqual(1,len(calls));self.assertIn(r.REVIEW_RULE,calls[0]);self.assertEqual(r.REVISION,s.receipts[4242,'accepted',token]['science_revision'])
   self.assertEqual('',p.revalidate_ready_244(s,Gateway(),science,positive,text));self.assertEqual(1,len(calls))
 def test_ready_semantic_reject(self):
  s=Store(); token=p.key(science,positive,'accepted',text);s.receipts[4242,'accepted',token]={'reason':'old','policy_244':True,'copy_revision':p.COPY_REVISION,'copy_provider':'openrouter','copy_model':model}
  class Gateway:
   def run(self,prompt,**kw):
    v=json.dumps({'verdict':'reject','reason_uk':'NO_STORY: немає новизни','checks':{**{k:True for k in p.CHECKS},'lead':False},'issues':[{'type':'other','quote':text,'replacement':''}]});kw['validator'](v);return N(text=v)
  with patch.object(p,'get_receipt',get),patch.object(p,'put_receipt',put),patch.object(p,'brief_for',return_value=brief),patch.object(p,'copy_issues',return_value=[]),patch.object(p,'copy_issue',return_value=''),patch.object(p,'voice_issue',return_value=''):
   self.assertTrue(p.revalidate_ready_244(s,Gateway(),science,positive,text).startswith('SCIENCE_NO_STORY_2420:'));self.assertNotIn('science_revision',s.receipts[4242,'accepted',token])
 def test_stale_selector_receipt(self):
  s=Store(); token=p.key(science,positive,'brief');s.receipts[4242,'brief',token]={'raw':'old','provider':'old','model':'old'};calls=[]
  class Gateway:
   def run(self,prompt,**kw):calls.append(prompt);return N(text='new',provider='new',model='new')
  with patch.object(p,'get_receipt',get),patch.object(p,'put_receipt',put),patch.object(p,'parse_brief',return_value=brief),patch.object(p,'owner_context',return_value=({},{})),patch.object(p,'event'):
   self.assertEqual(Decision.PUBLISH,p.choose(N(store=s,gateway=Gateway()),science,positive).decision);self.assertEqual(1,len(calls));self.assertEqual(r.REVISION,s.receipts[4242,'brief',token]['science_revision']);p.choose(N(store=s,gateway=Gateway()),science,positive);self.assertEqual(1,len(calls))
if __name__=='__main__':unittest.main(verbosity=2)
