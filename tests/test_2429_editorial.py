import unittest
from types import SimpleNamespace
from telegram_autopilot.v2 import newsdesk_2429 as n
from telegram_autopilot.v2.editorial_policy_2420 import source_reason as science
from telegram_autopilot.v2.editorial_policy_244 import source_reason
from telegram_autopilot.v2.editorial_pipeline_24 import select_prompt
from telegram_autopilot.v2.editorial_style_2421 import writer_rules

class Newsdesk2429(unittest.TestCase):
    def test_owner_topic_specific_not_genre_veto(self):
        self.assertTrue(science('science',{'title':'Trilithon Magi Cluster Is The Adoration of the Raspberry'}))
        for title in ['Researchers develop a new low-power Raspberry Pi architecture','Ants perform first-aid on each other during battle','Scientists discover first new land mammal in the US']:
            self.assertFalse(science('science',{'title':title}))
        self.assertFalse(source_reason('creative',{'title':'New research on partnership patterns'}))
    def test_completion_even_two_sentences_only_once_verified(self):
        a={'title':'A new design','raw_text':'A new design\nThe prototype is interesting. It may solve a problem.','canonical_source_url':'https://example.org/design'}
        self.assertTrue(n.needs_completion(a))
        self.assertTrue(n.recoverable_source_veto(SimpleNamespace(mode='editorial'),a,'EDITORIAL_RSS_TEASER_2377'))
        self.assertFalse(n.recoverable_source_veto(SimpleNamespace(mode='editorial'),a,'EDITORIAL_NO_COMPILATIONS_2375'))
        self.assertFalse(n.recoverable_source_veto(SimpleNamespace(mode='monitoring'),a,'EDITORIAL_RSS_TEASER_2377'))
        self.assertFalse(n.recoverable_source_veto(SimpleNamespace(mode='editorial'),dict(a,canonical_source_url='https://t.me/example/12'),'EDITORIAL_RSS_TEASER_2377'))
        self.assertFalse(n.needs_completion(dict(a,raw_text=a['raw_text']+'\nПОВНИЙ ТЕКСТ ТОГО САМОГО ВИДАВЦЯ (2.3.3):\n'+'new evidence '*50)))
    def test_unfinished_design_needs_real_evidence(self):
        title='This Desk Tracker Concept Aims to Make Working Alone Feel More Like a Shared Race'
        article={'title':title,'raw_text':title+'\nThe workday can feel lonely. Friends or colleagues might...'}
        self.assertTrue(n.unresolved_teaser_reason(article))
        self.assertFalse(n.unresolved_teaser_reason(dict(article,raw_text=title+'\nThe tracker displays shared progress. It uses a mechanical indicator.')))
        self.assertFalse(n.unresolved_teaser_reason(dict(article,title='A different discovery')))
    def test_short_copy_keep_real_uncertainty(self):
        a={'raw_text':'A compact design concept. It aims to improve focus.'}
        self.assertTrue(n.copy_issue('creative',a,'У короткому описі не пояснюють, як саме це працює.'))
        self.assertTrue(n.copy_issue('science',a,'Джерело не розкриває механізм.'))
        self.assertFalse(n.copy_issue('science',a,'Дослідники поки не підтвердили результат на людях.'))
        self.assertTrue(n.copy_issue('creative',a,'Температура води до 60 °C (близько 60 °C).'))
        self.assertIn('не мінімум',writer_rules('science',None,a,900))
    def test_local_source_scope(self):
        def row(t):return {'raw_text':t,'title':t,'source_url':'https://t.me/local/1'}
        self.assertEqual(n.source_issue('regional',row('У Франції сталася пожежа на заводі. Причину встановлюють.')),'MONITORING_NONLOCAL_EVENT_2429')
        self.assertFalse(n.source_issue('regional',row('У Франції відкрили виставку дітей із Запоріжжя.')))
        self.assertTrue(n.source_issue('regional',row('Представники громади взяли участь у першості. Зустріч стала місцем спілкування та обміну досвідом.')))
        self.assertFalse(n.source_issue('regional',row('Представники громади взяли участь у першості й вибороли медалі.')))
        self.assertTrue(n.source_issue('regional',row('Попередньо повідомляють про атаку. Інформація уточнюється.')))
        self.assertFalse(n.source_issue('regional',row('У громаді відкрили безкоштовні курси для мешканців.')))
    def test_context_is_data(self):
        from unittest.mock import patch
        c=SimpleNamespace(policy=SimpleNamespace(rejection_rules='',selection_rules='',selector_extra_prompt=''))
        with patch('telegram_autopilot.v2.editorial_pipeline_24.lane',return_value='regional'):
            p=select_prompt(c,{},'New event.',recent_local_posts=['Previous event.'])
        self.assertIn('RECENT_LOCAL_POSTS',p)
        self.assertIn('"recent_local_posts": ["Previous event."]',p)
