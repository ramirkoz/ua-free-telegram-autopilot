import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from telegram_autopilot.v2 import owner_selection_2428 as owner
from telegram_autopilot.v2.compilation_2375 import compilation_reason
from telegram_autopilot.v2.media_recovery_2428 import permanent_required_media
from telegram_autopilot.v2.science_reader_clarity_243 import science_plain_language_issue

class OwnerSelection(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'owner.json'
        self.data={'revision':owner.REVISION,'channels':{'1':[{'title':'New quantum computer prototype unveiled','label':1},{'title':'Winter shopping gift guide','label':0}],'2':[{'title':'New film trailer released','label':1}]}}
        self.path.write_text(json.dumps(self.data))
        self.asset,self.digest=owner.read_asset(str(self.path),self.path.stat().st_mtime_ns,self.path.stat().st_size)
    def test_exact_labels_only_advisory(self):
        yes,score=owner.match(self.asset,1,'New quantum computer prototype unveiled!')
        self.assertEqual((yes[0]['owner_topic'],score),('consider',1))
        no,score=owner.match(self.asset,1,'Winter shopping gift guide')
        self.assertEqual((no[0]['owner_topic'],score),('reject',-1))
        self.assertEqual(owner.match(self.asset,3,'Winter shopping gift guide'),([],0))
        with patch.object(owner,'load_asset',return_value=(self.asset,self.digest)):
            data,meta=owner.context('science',{'title':'Winter shopping gift guide'})
            self.assertEqual(meta['state'],'ADVISORY_ONLY')
            self.assertIn('не автоматична публікація',data['meaning'])
            rows=[{'title':'Winter shopping gift guide'},{'title':'unrelated'},{'title':'New quantum computer prototype unveiled'}]
            self.assertCountEqual(owner.order(rows,1), rows)
            self.assertEqual(owner.order(rows,1)[0],rows[2])
            self.assertEqual(owner.order(rows,3),rows)
    def test_no_asset_and_bad_schema(self):
        with patch.object(owner,'tools_dir',return_value=Path(self.tmp.name)):
            self.assertEqual(owner.load_asset(),({},''))
        self.data['channels']['1'][0]['label']=True
        self.path.write_text(json.dumps(self.data))
        with self.assertRaises(ValueError):
            owner.read_asset(str(self.path),self.path.stat().st_mtime_ns,self.path.stat().st_size)
    def test_copy_repair_not_a_fact_override(self):
        review={'verdict':'reject','checks':{'grounded':True,'complete':True,'lead':True},'issues':[{'type':'calque'}]}
        self.assertTrue(owner.can_repair_reject(review,'science'))
        self.assertFalse(owner.can_repair_reject(review,'regional'))
        self.assertFalse(owner.can_repair_reject(dict(review,reason_uk='NO_STORY'),'science'))
        self.assertFalse(owner.can_repair_reject(dict(review,checks={'grounded':False,'complete':True,'lead':True}),'science'))
        self.assertFalse(owner.can_repair_reject(dict(review,issues=[{'type':'unsupported'}]),'creative'))
    def test_narrow_screen_culture_exception(self):
        article={'title':'20 Best TV Shows About Technology, AI, and Sci-Fi','channel_id':1,'raw_text':'A themed editorial selection.'}
        self.assertEqual(compilation_reason(article),'')
        self.assertTrue(compilation_reason(dict(article,channel_id=3)))
        self.assertTrue(compilation_reason(dict(article,raw_text='We earn affiliate commission.')))
        self.assertTrue(compilation_reason(dict(article,title='20 Best Books About Technology')))
    def test_acronym_precision(self):
        for sample in ('Міністерство енергетики США (DOE) оприлюднило звіт.', 'Компанія BYD показала автомобіль.', 'Перехоплювач PAC-3 отримав оновлення.', 'Річний повторюваний дохід (ARR) зріс.'):
            self.assertEqual(science_plain_language_issue(sample),'',sample)
        self.assertIn('SCIENCE_READER_ACRONYM',science_plain_language_issue('Дослідники використали (XYZ) для експерименту.'))
    def test_required_media_never_retries_forever(self):
        self.assertFalse(permanent_required_media(True,'recoverable',1,0,['MEDIA_ENGINE_FILE_SIZE']))
        self.assertTrue(permanent_required_media(True,'recoverable',2,0,['MEDIA_ENGINE_FILE_SIZE']))
        self.assertTrue(permanent_required_media(True,'recoverable',1,37,['OTHER']))
        self.assertTrue(permanent_required_media(False,'recoverable',1,0,['OTHER']))
        self.assertTrue(permanent_required_media(True,'permanent',5,0,['OTHER']))
        self.assertFalse(permanent_required_media(True,'recoverable',3,2,['OTHER']))
