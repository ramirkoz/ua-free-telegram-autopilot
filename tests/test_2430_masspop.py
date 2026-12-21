"""Offline owner-direction regression; no AI or Telegram network calls."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from telegram_autopilot.media_pipeline import PreparedArticleMedia, PreparedMedia
from telegram_autopilot.media_provenance_2414 import KEY, receipt, filter_bundle
from telegram_autopilot.visual_story_2422 import gallery_incomplete
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode, EditorialRuntimeProfile
from telegram_autopilot.v2.media_pipeline import build_publication_media_bundle
from telegram_autopilot.v2.regional_final_facts_2430 import source_reason
from telegram_autopilot.v2.editorial_policy_244 import regional_reason
from telegram_autopilot.v2.editorial_policy_2420 import RULE as SCIENCE
from telegram_autopilot.v2.editorial_policy_2415 import RULE as CREATIVE
from telegram_autopilot.v2.monitoring_live_now import live_now_exclusion
from telegram_autopilot import telegram

URL='https://news.example.org/story'
TITLE='New sensor measures light in unusual ways'
SOURCE='Researchers demonstrate how the new sensor measures light in unusual ways.'
def fixture(n=3,video=True,proof=True,extra=False):
    imgs=[f'https://news.example.org/sensor-{i}.jpg' for i in range(n)]
    vid='https://news.example.org/sensor-demo.mp4'
    blocks=[dict(type='media',kind='image',url=u,gallery=True,index=i) for i,u in enumerate(imgs)]
    candidates=[PreparedMedia(i,'image',u,caption=TITLE,gallery=True,relevance_score=85,width=1200,height=800) for i,u in enumerate(imgs)]
    assets=[('image',u,'ARTICLE_DOM') for u in imgs]
    if video:
        blocks.append(dict(type='media',kind='video',url=vid,video_provenance='article_html5'))
        candidates.append(PreparedMedia(n,'video',vid,caption=TITLE,video_provenance='article_html5',relevance_score=85))
        assets.append(('video',vid,'ARTICLE_HTML5'))
    if extra:
        candidates.append(PreparedMedia(n+2,'image','https://news.example.org/not-ours.jpg',caption=TITLE,gallery=True,relevance_score=99))
    a=dict(id=1,title=TITLE,raw_text=SOURCE,source_url=URL,canonical_source_url=URL,media_json='[]',
        article_layout_json=json.dumps(dict(source_kind='web',blocks=blocks,**{KEY:[receipt(URL,TITLE,assets)] if proof else []})))
    return a,PreparedArticleMedia(None,candidates)
def channel(id=1):
    return ChannelConfig(id,'CTRL+UA' if id==1 else 'ПРОДАНО!','',editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL)
def build(n=3,video=True,proof=True,extra=False,id=1):
    a,p=fixture(n,video,proof,extra)
    with patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=p):
        return filter_bundle(build_publication_media_bundle(channel(id),a))

class Masspop(unittest.TestCase):
    def test_nonvisual_gallery_and_video_for_both_lanes(self):
        for lane in (1,2):
            b=build(id=lane,extra=True)
            self.assertEqual([i.kind for i in b.items],['video','image','image','image'])
            self.assertEqual(b.gallery_items_kept,3)
            self.assertTrue(b.gallery_required_2422)
            self.assertFalse(gallery_incomplete(b))
            self.assertTrue(gallery_incomplete(b,b.items[:-1]))
            self.assertNotIn('not-ours.jpg',' '.join(b.encoded_items))
    def test_cap_and_image_count(self):
        b=build(15)
        self.assertEqual(b.count,10)
        self.assertEqual(b.gallery_items_kept,9)
        self.assertEqual(b.items[0].kind,'video')
        self.assertIn('single_captioned_album_limit_2430',dict(b.drop_reasons))
    def test_image_gallery_and_single_image(self):
        self.assertEqual(build(video=False).count,3)
        self.assertEqual(build(1,video=False).count,1)
    def test_no_proof_never_authorizes_upload(self):
        self.assertEqual(build(proof=False).count,0)
    def test_mixed_album_multipart_contract(self):
        files=[SimpleNamespace(kind='video',filename='clip.mp4',mime_type='video/mp4',data=b'fake'),
               SimpleNamespace(kind='image',filename='a.jpg',mime_type='image/jpeg',data=b'fake')]
        with patch.object(telegram,'_request_files',return_value=[{'message_id':1},{'message_id':2}]) as req:
            result=telegram.send_prepared_media_group('fixture','@fixture',files,caption='News')
            self.assertEqual(len(result.message_ids),2)
            self.assertEqual(req.call_args.args[1],'sendMediaGroup')
            media=json.loads(req.call_args.args[2]['media'])
            self.assertEqual([x['type'] for x in media],['video','photo'])
            self.assertEqual(media[0]['caption'],'News');self.assertNotIn('caption',media[1])
    def test_regional_reject_source_and_ready(self):
        for value,code in [
            ('Мости щойно відкрили!','MONITORING_TRANSIENT_BRIDGE_2430'),
            ('У Запоріжжі перекрито рух транспорту мостом.','MONITORING_TRANSIENT_BRIDGE_2430'),
            ('Запрошуємо мешканців на концерт у громаді.','MONITORING_ANNOUNCEMENT_2430'),
            ('У громаді провели онлайн-конференцію. Учасники обговорили питання.','MONITORING_ONLINE_EVENT_2430'),
            ('У громаді відбудеться виставка.','MONITORING_ANNOUNCEMENT_2430'),
            ('У Запоріжжі відкриють виставку.','MONITORING_ANNOUNCEMENT_2430'),
            ('Завтра буде змінено маршрут автобуса №5.','MONITORING_ANNOUNCEMENT_2430')]:
            a=dict(title=value,raw_text=value)
            self.assertEqual(source_reason(a),code)
            self.assertTrue(regional_reason(a))
            c=ChannelConfig(3,'ГРОМАДИ','',mode=ChannelMode.MONITORING)
            c.policy.rejection_rules='[LIVE_NOW_RC96]'
            self.assertTrue(live_now_exclusion(c,a))
    def test_regional_actual_outcomes(self):
        for value in ('У громаді завершили реконструкцію мосту. Міст відкрито.',
            'Запоріжжю передали обладнання для лікарні.',
            'На онлайн-нараді затвердили програму фінансування ремонту школи.',
            'У громаді відкрили центр допомоги. Запрошуємо мешканців звертатися.',
            'У центрі міста відкрили виставку.',
            'У громаді провели фестиваль. Запрошуємо долучитися наступного року.'):
            self.assertEqual(source_reason(dict(title=value,raw_text=value)),'',value)
        self.assertEqual(source_reason(dict(title='У громаді затвердили програму допомоги.',raw_text='У громаді затвердили програму допомоги.'),'Запрошуємо мешканців на захід.'),'MONITORING_ANNOUNCEMENT_COPY_2430')
    def test_owner_direction(self):
        self.assertIn('неспеціалісту',SCIENCE)
        self.assertIn('Не вимагай сенсації чи прориву',SCIENCE)
        self.assertIn('що носять, їдять і дивляться',CREATIVE)
        self.assertIn('не вимагай фактичної вірусності',CREATIVE.lower())

if __name__=='__main__':unittest.main()
