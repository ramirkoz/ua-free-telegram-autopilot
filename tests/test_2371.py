import json, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from telegram_autopilot.v2.domain import ChannelConfig,ChannelMode,ChannelPolicy,Decision
from telegram_autopilot.v2.editorial import EditorialEngine,EditorialOutcome,validate_writer_output,prepublish_quality_issues
from telegram_autopilot.v2.ai_gateway import AIResult
from telegram_autopilot.v2 import editorial as ed
from telegram_autopilot.v2.economy_2371 import copy_prompt,selection_marker,selected_hook
from telegram_autopilot.v2.reader_gate_2359 import review
from telegram_autopilot.v2.editorial_hard_floor import dispatch_sentence_reason_2367
from telegram_autopilot.v2.openrouter_catalog import OpenRouterModel,candidate_models_for_task
from telegram_autopilot.v2.editorial_copyedit_237 import safe_copyedit_237
from telegram_autopilot.grammar_guard import specific_grammar_risk_2371,needs_grammar_polish
from telegram_autopilot.v2.publisher import Publisher
from telegram_autopilot.v2.virality_2369 import guidance
C={i:ChannelConfig(i,n,'',mode=ChannelMode.MONITORING if i==3 else ChannelMode.EDITORIAL,policy=ChannelPolicy(channel_id=i)) for i,n in [(1,'CTRL+UA'),(2,'ПРОДАНО!'),(3,'ГРОМАДИ')]}
FIX=json.loads((Path(__file__).parent/'fixtures/live_2370.json').read_text(encoding="utf-8"))

def control(mid):
 r=next(p for p in FIX if p['primary_message_id']==mid)
 # This is a stored output as a synthetic source control, not the original article.
 return dict(id=123,title=r['title'],raw_text=r['final_text'],source_name='Control',canonical_source_url=r['canonical_source_url'],source_url=r['canonical_source_url'],article_layout_json='{}',source_id=1),r['final_text']

def engine():
 e=EditorialEngine.__new__(EditorialEngine);e.store=Mock();e.learning=NS(style_memory_block=lambda *args:'');e.gateway=Mock();return e

class Tests(unittest.TestCase):
 def test_actual_writer_clean_full_story_one_call(self):
  a,draft=control('1494');e=engine();c=C[2]
  def run(prompt,**kw):
   self.assertEqual(kw['purpose'],'writer');self.assertLess(len(prompt),7000)
   kw['validator'](draft);return AIResult(draft,'openrouter','mock','mock')
  e.gateway.run.side_effect=run
  with patch.object(ed,'apply_local_languagetool_detailed',return_value=NS(changes=[],text=draft)):
   out=e.write(c,a,EditorialOutcome(Decision.PUBLISH,reason='test',angle='Підтверджений факт.'))
  self.assertEqual(out.final_text,draft);self.assertEqual(e.gateway.run.call_count,1);self.assertGreaterEqual(len(out.final_text),700)
  self.assertFalse(prepublish_quality_issues(c,a,out.final_text))
 def test_writer_floors_unchanged(self):
  a,draft=control('1494')
  self.assertTrue(dispatch_sentence_reason_2367(a,'Лише одне речення.',regional=False))
  with self.assertRaises(ValueError):validate_writer_output(a,'Лише одне речення.',min_chars=740,max_chars=850,hard_max_chars=900)
  self.assertFalse(dispatch_sentence_reason_2367({'raw_text':'Місто відкрило нове укриття.'},'Місто відкрило нове укриття.',regional=True))
 def test_source_bound_hook(self):
  a,draft=control('1494');c=C[2];hook='Працівники з нарцисичними рисами зближуються з начальником.'
  a['status_detail']='VIRALITY_2369_PASS: research'+selection_marker(c,a,hook)
  self.assertEqual(selected_hook(c,a),hook);self.assertFalse(selected_hook(c,a|{'raw_text':'Other source.'}));self.assertFalse(selected_hook(C[1],a))
  g=Mock();obj={k:True for k in ['clear','coherent','natural_ukrainian','complete','grounded','lead','concise']};obj['reason']='Гачок передано.';obj['interesting']=False
  def run(prompt,**kw):
   self.assertIn(hook,prompt);self.assertIn('Не переоцінюй',prompt);raw=json.dumps(obj);kw['validator'](raw);return NS(text=raw)
  g.run.side_effect=run;self.assertEqual(review(g,c,a,draft)[0],())
  obj['grounded']=False;self.assertIn('grounded',review(g,c,a,draft)[0]);obj['grounded']=True;obj['complete']=False;self.assertIn('complete',review(g,c,a,draft)[0])
 def test_prompt_policy_evidence_exact(self):
  a,draft=control('1494');c=C[2];p=copy_prompt(c,source_name='Control',title=a['title'],source=a['raw_text'],minimum=740,maximum=850,hard=900,angle='ANGLE-CONTROL',draft=draft,repair_focus='KNOWN DEFECT',policy_context=('OPERATOR POLICY',),evidence=('EXACT EVIDENCE',))
  for marker in [a['raw_text'],draft,'<<<END SOURCE','<<<END DRAFT','SOURCE NAME: Control','900','EXACT EVIDENCE','OPERATOR POLICY','KNOWN DEFECT','ANGLE-CONTROL','не добирай обсяг','ціну']:
   self.assertIn(marker,p)
  self.assertIn('оригінальний дизайн',guidance(c));self.assertIn('каталоги',guidance(c));self.assertEqual(guidance(C[3]),'')
 def test_catalog_eligible_ordinary_before_pro(self):
  def m(id,quality=4,ctx=30000,p=.000001):return OpenRouterModel(id,id,p,p,ctx,quality,False)
  rows=[m('openai/gpt-6-luna-pro'),m('openai/gpt-6-luna'),m('cheap-low-quality',2),m('x-ai/grok-4.20')]
  with patch('telegram_autopilot.v2.openrouter_catalog.model_catalog',return_value=rows):
   out=candidate_models_for_task(purpose='writer',prompt_chars=5000,max_output_tokens=1100)
   self.assertEqual(out[0].id,'openai/gpt-6-luna');self.assertNotIn('cheap-low-quality',[x.id for x in out]);self.assertNotIn('x-ai/grok-4.20',[x.id for x in out])
 def test_case_repair_safe(self):
  self.assertEqual(safe_copyedit_237('Ремонт завершено. відкрили новий зал.'),'Ремонт завершено. Відкрили новий зал.')
  s='Зазначили «ремонт завершено. відкрили новий зал».';self.assertEqual(safe_copyedit_237(s),s)
  s='Витратили 100 тис. гривень.';self.assertEqual(safe_copyedit_237(s),s)
  a,draft=control('1494');self.assertTrue(needs_grammar_polish(draft));self.assertFalse(specific_grammar_risk_2371(draft))
 def test_media_metadata_preserved_and_required(self):
  a,_=control('1494');a['article_layout_json']=json.dumps({'delivery_proof':'KEEP'})
  c=ChannelConfig(2,'ПРОДАНО!','',policy=ChannelPolicy(channel_id=2,media_policy='required'))
  st=Mock();st.get_article.return_value=a
  metadata={'featured':'https://example.org/article.jpg','featured_meta':{'provenance':'jsonld_article_image'},'page_image_assets':['article-proof'],'featured_video':'https://example.org/story.mp4','blocks':[]}
  page=NS(title=a['title'],media_urls=['https://example.org/article.jpg'],article_layout_json=json.dumps(metadata))
  # No real media/network: assert the recovery path passes source metadata to existing validation.
  with patch('telegram_autopilot.collector.hydrate_article_page',return_value=page),patch('telegram_autopilot.v2.publisher.build_publication_media_bundle',side_effect=[NS(count=0),NS(count=0)]):
   _,bundle,outcome=Publisher(st)._recover_missing_source_media(c,a,a['canonical_source_url'],set())
  self.assertEqual(outcome,'filtered_by_media_policy');self.assertEqual(bundle.count,0)
  layout=json.loads(st.update_article.call_args.kwargs['article_layout_json']);self.assertEqual(layout['page_image_assets'],['article-proof']);self.assertEqual(layout['featured_video'],metadata['featured_video']);self.assertEqual(layout['delivery_proof'],'KEEP')
  st.reset_mock();page.article_layout_json=json.dumps({'article_identity':{'status':'MISMATCH'}})
  with patch('telegram_autopilot.collector.hydrate_article_page',return_value=page),patch('telegram_autopilot.v2.publisher.build_publication_media_bundle',return_value=NS(count=0)):
   _,_,outcome=Publisher(st)._recover_missing_source_media(c,a,a['canonical_source_url'],set())
  self.assertEqual(outcome,'identity_mismatch');st.update_article.assert_not_called()

if __name__=='__main__':unittest.main()
