"""Owner-observed regressions; no network, live AI or Telegram traffic."""
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch, Mock

from telegram_autopilot import media_pipeline as media
from telegram_autopilot import visual_story_2422 as visual
from telegram_autopilot.media_provenance_2414 import KEY, receipt, filter_bundle, verify_prepared
from telegram_autopilot.video_recovery_2381 import central_video_signal
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2 import editorial_policy_2415 as creative
from telegram_autopilot.v2 import editorial_policy_2420 as science
from telegram_autopilot.v2 import editorial_style_2421 as style
from telegram_autopilot.v2.domain import ChannelConfig, EditorialRuntimeProfile, Decision
from telegram_autopilot.v2.editorial_core_24 import reader_prompt
from telegram_autopilot.v2.media_pipeline import MediaBundle, MediaItem, build_publication_media_bundle
from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer, MediaPreflightPending
from telegram_autopilot.v2.hardened_storage import HardenedV2Store
from telegram_autopilot.v2.regional_event_24 import same_sportcomplex_roof_repeat_2422
from telegram_autopilot.v2.writing_quality_2416 import copy_issues

CH=ChannelConfig(2,'ПРОДАНО!','fixture',editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL,pipeline_v3='on')
CH.policy.media_policy='required'
TITLE='Visit the Planet’s Most Striking Terrain with the Landscape Photographer of the Year'
URL='https://www.thisiscolossal.com/2026/12/international-landscape-photographer-of-the-year-2026-contest/'
RAW='The Landscape Photographer of the Year contest presents a portfolio of distinct landscape photographs from Yemen to Utah. The winners show remarkable terrain across different regions.'
WALK={'id':137739,'title':'The Wide Variety of Factors That Affect How Humans Walk','source_url':'https://laughingsquid.com/how-humans-walk/','raw_text':'TED-Ed lesson about ordinary walking.'}
WATCH={'title':'Piaget Honors the Fire Goat With a 38-Piece Altiplano Métiers d’Art Zodiac Watch','source_url':'https://hypebeast.com/2026/12/piaget-altiplano-metiers-dart-zodiac-collection-goat-edition-year-of-the-goat-lunar-chinese-new-year-release-indo','raw_text':'Enamel and meteorite in an unusual design.'}
BOAT='Making a Giant Working R/C Hovercraft'

def fixture(n=3,title=TITLE,raw=RAW):
    urls=[f'https://www.thisiscolossal.com/assets/landscape-{i}-terrain.jpg' for i in range(n)]
    blocks=[dict(type='media',kind='image',url=u,index=i,position=.1+i*.03,caption='Landscape photographer winning terrain',alt='Landscape photographer contest',gallery=True,width=1200,height=800) for i,u in enumerate(urls)]
    # Exact-page proof for valid originals only. Deliberately include a proven
    # foreign widget as well; its independent hard veto still wins.
    foreign='https://www.thisiscolossal.com/assets/foreign.jpg'; unproven='https://www.thisiscolossal.com/assets/unproven.jpg'
    blocks += [dict(type='media',kind='image',url=foreign,context='related posts',schema_verified=True,gallery=True),dict(type='media',kind='image',url=unproven,caption='Landscape photographer contest',gallery=True)]
    assets=[('image',u,'ARTICLE_DOM') for u in urls]+[('image',foreign,'ARTICLE_DOM')]
    return dict(id=137492,channel_id=2,source_id=206,title=title,raw_text=raw,source_url=URL,canonical_source_url=URL,source_published_at='2026-12-14T18:00:00+02:00',media_json=json.dumps(urls+[foreign,unproven]),article_layout_json=json.dumps({'source_kind':'web','blocks':blocks,KEY:[receipt(URL,title,assets)]}))

def probe(item,**kw):
    # Only substitute network bytes; the actual classifier, provenance,
    # widget filters, recurrence, storage and ranking run normally.
    item.data=item.url.encode();item.digest=hashlib.sha256(item.data).hexdigest();item.width=1200;item.height=800
    return item

def bundle(a):
    with patch.object(media,'_probe_article_image',side_effect=probe):
        return filter_bundle(build_publication_media_bundle(CH,a))

class Regression2422(unittest.TestCase):
    def test_owner_negative_before_paid_work_and_ready(self):
        self.assertTrue(creative.source_reason('creative',WALK).startswith('CREATIVE_'))
        self.assertEqual(Decision.REJECT,p.choose(None,CH,WALK).decision)
        self.assertEqual(Decision.REJECT,p.write(None,CH,WALK,None,900).decision)
        self.assertIn('2422',p.revalidate_ready_244(None,None,CH,WALK,'old accepted text'))
        self.assertTrue(creative.source_reason('creative',{**WALK,'title':'Alternative headline'}))
        self.assertFalse(creative.source_reason('science',WALK))
    def test_positive_topics_not_hard_rejected(self):
        self.assertFalse(creative.source_reason('creative',WATCH))
        self.assertFalse(creative.source_reason('creative',{'title':'Even low levels of air pollution linked to weaker lung function','raw_text':'A new study measured lung function.'}))
        self.assertFalse(science.source_reason('science',{'title':'Scientists discover 100 million year old volcanic arc'}))
        self.assertTrue(science.source_reason('science',{'title':'Your SSD Will Always Have A Lower Capacity Then You Paid For - Here’s Why'}))
        self.assertTrue(science.source_reason('science',{'title':'World’s oldest wild bird and prolific mother is back on the nest at age 75'}))
    def test_actual_photocontest_retains_distinct_proven_gallery(self):
        b=bundle(fixture(12));self.assertTrue(b.gallery_required_2422);self.assertEqual(b.count,10)
        self.assertTrue(b.gallery_detected);self.assertEqual(b.gallery_items_kept,10)
        self.assertTrue(all('terrain' in x.url for x in b.items));self.assertEqual(len({x.url for x in b.items}),10)
        self.assertFalse(visual.gallery_incomplete(b))
        self.assertTrue(visual.gallery_incomplete(b,b.items[:1]))
    def test_ordinary_story_still_single_lead(self):
        b=bundle(fixture(3,title='A new camera sensor measures light',raw='A new camera sensor was announced.'))
        self.assertLessEqual(b.count,1);self.assertFalse(b.gallery_required_2422)
    def test_old_one_image_gallery_incomplete(self):
        b=bundle(fixture(1));self.assertTrue(b.gallery_required_2422);self.assertEqual(b.count,1);self.assertTrue(visual.gallery_incomplete(b))
    def test_zero_proof_no_gallery_upload(self):
        a=fixture();layout=json.loads(a['article_layout_json']);layout[KEY]=[];a['article_layout_json']=json.dumps(layout)
        b=bundle(a);self.assertEqual(b.count,0);self.assertTrue(visual.gallery_incomplete(b))
    def test_foreign_or_reused_not_admitted_and_incomplete_after_filter(self):
        b=bundle(fixture(3));self.assertEqual(b.count,3)
        f=filter_bundle(b,[b.items[0].url,b.items[1].url]);self.assertEqual(f.count,1);self.assertTrue(visual.gallery_incomplete(f))
        prepared=NS(kind='image',source_url='https://elsewhere.example/wrong.jpg',data=b'wrong',digest=hashlib.sha256(b'wrong').hexdigest())
        self.assertEqual(verify_prepared(b,[prepared]),'MEDIA_PROVENANCE_MISSING_2414')
    def test_partial_legacy_selection_unchanged(self):
        with patch.object(media,'_probe_article_image',side_effect=probe):
            b=build_publication_media_bundle(CH,fixture(3),prefer_provenance=False)
        self.assertLessEqual(b.count,1);self.assertFalse(b.gallery_required_2422)
    def test_store_does_not_destroy_source_gallery(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=HardenedV2Store(Path(tmp)/'fixture.db')
            with s.connect() as con:
                con.execute("INSERT OR IGNORE INTO channels(id,name,created_at,updated_at) VALUES(2,'ПРОДАНО!','2026-12-14','2026-12-14')")
                con.execute("INSERT INTO sources(channel_id,kind,name,url) VALUES(2,'rss','Fixture','https://example.com/feed')")
                sid=con.execute('SELECT id FROM sources WHERE channel_id=2').fetchone()[0]
            ch=s.get_channel(2);ch.editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL;s.save_channel(ch)
            a=fixture(3)
            with patch.object(media,'_probe_article_image',side_effect=probe):
                aid=s.insert_collected(channel_id=2,source_id=sid,external_id='gallery',**{k:a[k] for k in ('title','source_url','raw_text','source_published_at','media_json','article_layout_json')})
                self.assertFalse(s._trim_article_to_one_media(aid))
                row=s.get_article(aid);self.assertEqual(len(json.loads(row['article_layout_json'])['blocks']),5)
                self.assertEqual(bundle(row).count,3)
    def test_prewriter_refreshes_one_image_or_blocks(self):
        a=fixture(1);b=bundle(a);fresh=fixture(3);good=bundle(fresh);store=Mock();store.recurrent_web_media_urls.return_value=set()
        with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=b),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=False),patch('telegram_autopilot.v2.publisher.Publisher._recover_missing_source_media',return_value=(fresh,good,'recovered')) as refresh:
            self.assertIs(ensure_media_for_editorial_writer(store,CH,a),fresh);refresh.assert_called_once()
        with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=b),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=False),patch('telegram_autopilot.v2.publisher.Publisher._recover_missing_source_media',return_value=(a,b,'not_recovered')):
            with self.assertRaisesRegex(MediaPreflightPending,'gallery_incomplete_2422'):ensure_media_for_editorial_writer(store,CH,a)
    def test_video_demo_requires_video(self):
        self.assertTrue(central_video_signal(BOAT,''));self.assertFalse(central_video_signal('New hovercraft design for sale',''))
        self.assertFalse(visual.essential_gallery({'title':'Official video trailer for a photography exhibition'}))
    def test_copy_regressions_and_source_quote(self):
        self.assertTrue(copy_issues('Вони знайшли репавовану модель.','Вони знайшли репавовану модель.'))
        self.assertFalse(style.hard_issues('У цитаті було «репавовану».','У цитаті було «репавовану».'))
        self.assertTrue(copy_issues('Уламки реактива впали на дах.','Уламки реактива впали на дах.'))
        sentence='Дослідники встановили новий механізм роботи системи за допомогою точних вимірювань.'
        self.assertIn('COPY2422_REPEATED_SENTENCE',copy_issues(sentence+'\n\n'+sentence))
    def test_reader_contract_stays_strict(self):
        text='Підтверджений результат. Друге речення.';good=dict(verdict='publish',checks={k:True for k in p.CHECKS},reason_uk='Факти передано коректно.',issues=[])
        with self.assertRaisesRegex(ValueError,'SPELLING_NOT_ADJUDICATED'):p.parse_review(json.dumps(good),text,spelling_words=('результат',))
        self.assertEqual('publish',p.parse_review(json.dumps(dict(good,spelling_ok=['результат'])),text,spelling_words=('результат',))['verdict'])
        checks=dict(good['checks'],natural_ukrainian=False);fix=dict(good,verdict='fix',checks=checks,issues=[dict(type='spelling',quote='Друге речення.',replacement='')])
        self.assertEqual('calque',p.parse_review(json.dumps(fix),text)['issues'][0]['type'])
        with self.assertRaisesRegex(ValueError,'QUOTE_NOT_UNIQUE'):p.parse_review(json.dumps(fix),text+' Друге речення.')
        with self.assertRaisesRegex(ValueError,'CONTRADICTION'):p.parse_review(json.dumps(dict(good,checks=checks)),text)
    def test_regional_same_event_not_new_outcome(self):
        old='У Дніпровському районі Запоріжжя уламки безпілотника впали на дах спорткомплексу: виникла пожежа. Інформація про травмованих не надходила.'
        new='У Дніпровському районі Запоріжжя уламки реактива впали на дах будівлі спорткомплексу. Без постраждалих.'
        prior=dict(title=old,raw_text=old,final_text=old,stage='PUBLISHED',source_published_at='2026-12-14T17:10:00+02:00')
        a=dict(title=new,raw_text=new,source_published_at='2026-12-14T17:18:00+02:00')
        self.assertTrue(same_sportcomplex_roof_repeat_2422(a,prior))
        self.assertFalse(same_sportcomplex_roof_repeat_2422(dict(a,raw_text=new+' Пожежу ліквідовано.'),prior))
        self.assertFalse(same_sportcomplex_roof_repeat_2422(dict(a,source_published_at='2026-12-15T17:18:00+02:00'),prior))
        self.assertFalse(same_sportcomplex_roof_repeat_2422(a,dict(prior,stage='READY')))
    def test_default_prompt_lengths_and_policy(self):
        a=fixture();b=p.StoryBrief('publish','reason','fact','evidence',(),(),{},'','image_ok')
        self.assertLessEqual(len(reader_prompt('creative','Title','source','POST',creative=True).split('<<<SOURCE')[0]),2000)
        for prompt,limit in [(p.select_prompt(CH,a,RAW),2500),(p.writer_prompt(CH,a,RAW,b,900),3000),(p.review_prompt(a,RAW,b,'POST'),2000)]:
            self.assertLessEqual(len(prompt.split('\nSOURCE:\n')[0]),limit)
            self.assertIn('<<<DATA',prompt)
        self.assertIn('Piaget',p.select_prompt(CH,a,RAW));self.assertIn('ходіння',p.review_prompt(a,RAW,b,'POST',CH))

if __name__=='__main__': unittest.main()
