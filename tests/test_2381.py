import json
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import unittest
from telegram_autopilot.article_extractor import extract_article_content
from telegram_autopilot.collector import parse_rss
from telegram_autopilot.media_pipeline import PreparedMedia, PreparedArticleMedia, prepare_article_media, _layout_items
from telegram_autopilot.source_media_2357 import choose_editorial_media, video_has_story_proof
from telegram_autopilot.video_recovery_2381 import (central_video_signal, merge_rss_video_layout, source_video_evidence,
    preserve_video_source_snapshot, original_video_source_layout, valid_video_container, video_delivery_outcome, completion_failure_kind)
from telegram_autopilot.video_links import canonical_video_url
from telegram_autopilot.v2.media_pipeline import MediaBundle, MediaItem, build_publication_media_bundle
from telegram_autopilot.v2.publisher import Publisher, _video_expected
from telegram_autopilot.v2.domain import ChannelConfig, ChannelMode
from telegram_autopilot.v2.editorial_integrity_2380 import regional_reason
from telegram_autopilot.v2.video_observability_2381 import recent_video_outcomes
from telegram_autopilot.models import CollectedArticle

URL='https://example.com/robot-story'
TITLE='Robot video shows walking machine'
BODY='The video shows a walking machine with robotic legs.'
DIRECT='https://media.example.com/8f230.mp4'
IMAGE='https://media.example.com/robot-walking.jpg'
LINK='https://www.youtube.com/watch?v=dQw4w9WgXcQ'

def article(layout,media=None,title=TITLE,body=BODY):
    return {'id':1,'title':title,'raw_text':body,'source_url':URL,'canonical_source_url':URL,'article_layout_json':json.dumps(layout),'media_json':json.dumps(media or []),'final_text':''}

def video():
    return PreparedMedia(1,'video',DIRECT,position=.8,video_provenance='article_html5',relevance_score=55)

def image():
    return PreparedMedia(2,'image',IMAGE,position=.1,relevance_score=200,caption='Robot walking machine',data=b'x')

class VideoRecoveryTests(unittest.TestCase):
    def test_html5_source_provenance_and_picture_excluded(self):
        html=f'<html><head><title>{TITLE}</title></head><body><article><h1>{TITLE}</h1><p>{BODY}</p><video><source src="{DIRECT}" type="video/mp4"></video><picture><source src="https://media.example.com/pic.webp" type="image/webp"></picture><audio><source src="https://media.example.com/a.mp3" type="audio/mp3"></audio></article></body></html>'
        a=extract_article_content(html,URL); layout=json.loads(a.layout_json)
        videos=[x for x in layout['blocks'] if x.get('kind')=='video']
        self.assertEqual([x['url'] for x in videos],[DIRECT]);self.assertEqual(videos[0]['video_provenance'],'article_html5')
        self.assertTrue(source_video_evidence(layout))
        self.assertEqual(prepare_article_media(a.layout_json,a.media_urls,title=a.title,article_text=a.text,source_url=URL).body[0].url,DIRECT)

    def test_lazy_video(self):
        a=extract_article_content(f'<title>{TITLE}</title><article><h1>{TITLE}</h1><p>{BODY}</p><video data-src="{DIRECT}"></video></article>',URL)
        self.assertIn('video|'+DIRECT,a.media_urls)

    def test_direct_proven_video_beats_high_score_photo(self):
        self.assertEqual(choose_editorial_media([image(),video()],TITLE,BODY),[video()])

    def test_unrelated_video_rejected(self):
        v=video();v.context='related posts sidebar'
        self.assertFalse(video_has_story_proof(v,TITLE,BODY))
        v.context='';v.linked_page_url='https://example.com/another-story'
        self.assertFalse(video_has_story_proof(v,TITLE,BODY))

    def test_game_not_video_signal(self):
        for title in ['New video game releases','Fast video card review','New video gaming laptop']:
            self.assertFalse(central_video_signal(title,''),title)
        self.assertTrue(central_video_signal('Costco fight','Footage of the incident shows men throwing punches.'))

    def test_rss_preserves_enclosure_with_page_photo(self):
        xml=f'<rss><channel><item><title>{TITLE}</title><link>{URL}</link><description>{BODY}</description><enclosure url="{DIRECT}" type="video/mp4"/><enclosure url="https://media.example.com/no.mp3" type="audio/mpeg"/></item></channel></rss>'
        item=parse_rss(xml.encode())[0];feed=json.loads(item.article_layout_json)
        self.assertEqual(len(feed['blocks']),1);self.assertEqual(feed['blocks'][0]['video_provenance'],'rss_enclosure')
        merged=json.loads(merge_rss_video_layout(json.dumps({'blocks':[{'type':'media','kind':'image','url':IMAGE}]}),item.article_layout_json))
        self.assertEqual([x['kind'] for x in merged['blocks']],['image','video'])

    def test_snapshot_keeps_source_proof_after_trim(self):
        layout={'blocks':[{'type':'media','kind':'video','url':DIRECT,'video_provenance':'article_html5'},{'type':'media','kind':'image','url':IMAGE}]}
        preserve_video_source_snapshot(layout,URL,TITLE,BODY)
        layout['blocks']=[{'type':'media','kind':'image','url':IMAGE}]
        # Snapshot is source bound and does not add another durable publication block.
        self.assertEqual(len(layout['blocks']),1)
        self.assertTrue(source_video_evidence(json.loads(original_video_source_layout(json.dumps(layout),URL,TITLE))))
        self.assertFalse(source_video_evidence(json.loads(original_video_source_layout(json.dumps(layout),URL+'-wrong',TITLE))))
        self.assertFalse(source_video_evidence(json.loads(original_video_source_layout(json.dumps(layout),URL,'Another title'))))

    def test_bundle_fallback_is_validated_photo(self):
        channel=ChannelConfig(1,'CTRL','@test')
        with patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=PreparedArticleMedia(image(),[video()])):
            bundle=build_publication_media_bundle(channel,article({}))
        self.assertEqual(bundle.items,(MediaItem('video',DIRECT),));self.assertEqual(bundle.video_fallback_items,(MediaItem('image',IMAGE),))

    def test_monitoring_bundle_untouched(self):
        channel=ChannelConfig(3,'REG','@test',mode=ChannelMode.MONITORING)
        layout={'source_kind':'telegram','telegram':{'media_count':2,'message_ids':['123']},'blocks':[{'type':'media','kind':'video','url':DIRECT},{'type':'media','kind':'image','url':IMAGE}]}
        bundle=build_publication_media_bundle(channel,article(layout,['video|'+DIRECT,IMAGE]))
        self.assertEqual([x.kind for x in bundle.items],['video','image']);self.assertFalse(bundle.video_fallback_items)

    def test_retry_even_if_link_found(self):
        channel=ChannelConfig(2,'PROD','@test');a=article({'video_links':[LINK]})
        old=MediaBundle((MediaItem('image',IMAGE),),video_link=LINK,video_links=(LINK,))
        new=MediaBundle((MediaItem('video',DIRECT),),video_fallback_items=(MediaItem('image',IMAGE),),provenance=(('video',DIRECT,'ARTICLE_HTML5'),('image',IMAGE,'ARTICLE_DOM')))
        r=CollectedArticle('1',TITLE,URL,BODY,None,['video|'+DIRECT],json.dumps({'blocks':[]}))
        with patch('telegram_autopilot.collector.hydrate_article_page',return_value=r) as hydrate,patch('telegram_autopilot.v2.publisher.build_publication_media_bundle',return_value=new):
            actual=Publisher(None)._recover_expected_video_2374(channel,a,URL,old,set())
        hydrate.assert_called_once();self.assertEqual(actual.items,new.items);self.assertEqual(actual.video_link,'');self.assertEqual(actual.video_links,())

    def test_recovery_does_not_touch_telegram(self):
        old=MediaBundle((MediaItem('image',IMAGE),),source_kind='telegram',video_link=LINK)
        with patch('telegram_autopilot.collector.hydrate_article_page') as hydrate:
            self.assertEqual(Publisher(None)._recover_expected_video_2374(ChannelConfig(1,'CTRL','@t'),article({}),URL,old,set()),old)
        hydrate.assert_not_called()

    def test_mismatch_recovery_not_promoted(self):
        old=MediaBundle((MediaItem('image',IMAGE),),video_link=LINK)
        a=article({'video_links':[LINK]});r=CollectedArticle('1','Different Story',URL,BODY,None,['video|'+DIRECT],json.dumps({'article_identity':{'status':'MISMATCH'}}))
        with patch('telegram_autopilot.collector.hydrate_article_page',return_value=r),patch('telegram_autopilot.v2.publisher.build_publication_media_bundle') as build:
            self.assertEqual(Publisher(None)._recover_expected_video_2374(ChannelConfig(1,'CTRL','@t'),a,URL,old,set()),old)
        build.assert_not_called()

    def test_tiktok_exact_and_spoofed_host(self):
        self.assertEqual(canonical_video_url('https://www.tiktok.com/@emmademos/video/1234567890123456789?tracking=1'),'https://www.tiktok.com/@emmademos/video/1234567890123456789')
        self.assertEqual(canonical_video_url('https://www.tiktok.com.example.com/@a/video/1234567890123456789'),'')

    def test_container_checks(self):
        self.assertTrue(valid_video_container(b'\x00\x00\x00\x14ftypisom\x00\x00\x00\x00isom','video/mp4'))
        self.assertFalse(valid_video_container(b'<html>not video</html>','video/mp4'))
        self.assertFalse(valid_video_container(b'#EXTM3U\n#EXT-X-STREAM-INF','video/mp4'))
        self.assertFalse(valid_video_container(b'\x00\x00\x00\xffftypisom','video/mp4'))

    def test_delivery_states(self):
        self.assertEqual(video_delivery_outcome(True,1,False,'COMPLETE'),'COMPLETE')
        self.assertEqual(video_delivery_outcome(True,0,True,'COMPLETE'),'VIDEO_LINK_ONLY')
        self.assertEqual(video_delivery_outcome(True,0,False,'COMPLETE'),'VIDEO_EXPECTED_NOT_DELIVERED')
        self.assertEqual(video_delivery_outcome(False,0,False,'COMPLETE'),'COMPLETE')

    def test_observability_counts_committed_not_prepared(self):
        now=datetime.now().astimezone();stamp=now.strftime('%Y-%m-%d %H:%M:%S,%f')[:-3]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            def row(message,payload):return f'{stamp} INFO telegram_autopilot.v2.media {message} {json.dumps(payload)}\n'
            (p/'media.log').write_text(row('publication media gate',{'article_id':1,'video_expected_2381':True,'selected_video_count_2381':1})+row('media prepared for telegram upload',{'article_id':1,'prepared_video_count_2381':1})+row('publication media gate',{'article_id':2,'video_expected_2381':True,'selected_video_count_2381':1}))
            (p/'publish.log').write_text(row('published local-upload media with caption',{'article_id':1,'video_expected_2381':True,'published_video_count_2381':1,'media_outcome':'COMPLETE'}))
            out=recent_video_outcomes(p,now=now)
        self.assertEqual(out['selected_video_articles_observed'],2);self.assertEqual(out['committed_video_articles_observed'],1)

    def test_actual_regional_commentary_veto_and_positive(self):
        self.assertEqual(regional_reason({'raw_text':'Запоріжжяобленерго заявляло, що "намагається уникати повторного застосування відключень". Це геть не смішно. Звертайтесь на 1545.'}),'MONITORING_OLD_UTILITY_QUOTE_COMMENTARY_2381')
        self.assertEqual(regional_reason({'raw_text':'За минулу добу працівники поліції евакуювали двох жінок та чоловіка із Кушугуму, Новомиколаївки та Лисогірки.'}),'')
        self.assertEqual(regional_reason({'raw_text':'Запоріжжяобленерго заявляло, що намагається уникати повторного застосування відключень. Це геть не смішно. Сьогодні відновили електропостачання.'}),'')

    def test_failure_kind(self):
        self.assertEqual(completion_failure_kind(ValueError('Provider returned an empty assistant response')),'PROVIDER_EMPTY_OUTPUT')
        self.assertEqual(completion_failure_kind(ValueError('QA: Readability QA')),'EDITORIAL_QA')

if __name__=='__main__': unittest.main()


def test_actual_costco_resolution_from_source():
    from telegram_autopilot.v2.full_story_2357 import missing_incident_resolution_2381
    raw='The incident began after a fight at the store. The Metropolitan Police confirmed officers responded to reports of violence, but the fighting had already stopped by the time they arrived. Minor injuries were reported but did not require medical attention, a police spokesperson said, adding that no arrests had been made and an investigation was ongoing.'
    assert missing_incident_resolution_2381(raw,'У Costco чоловіки побилися через картки Pokémon, а покупець заспівав тему аніме.')
    assert not missing_incident_resolution_2381(raw,'У Costco чоловіки побилися через картки Pokémon. Поліція повідомила, що розслідування триває.')
    assert not missing_incident_resolution_2381('Fight took place; outcome is unknown.','У Costco чоловіки побилися через картки Pokémon.')


def test_actual_store_keeps_snapshot_and_protects_unknown(tmp_path):
    from telegram_autopilot.v2.hardened_storage import HardenedV2Store
    store=HardenedV2Store(tmp_path/'test.sqlite3')
    stamp=datetime.now().astimezone().isoformat()
    with store.connect() as con:
        con.execute("INSERT INTO channels(id,name,telegram_chat_id,enabled,channel_mode,created_at,updated_at) VALUES(1,'CTRL','',1,'editorial',?,?)",(stamp,stamp))
        sid=con.execute("INSERT INTO sources(channel_id,kind,name,url,enabled) VALUES(1,'rss','Example','https://example.com/rss',1)").lastrowid
    layout={'blocks':[{'type':'media','kind':'video','url':DIRECT,'video_provenance':'article_html5'},{'type':'media','kind':'image','url':IMAGE}]}
    with patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=PreparedArticleMedia(image(),[video()])):
        aid=store.insert_collected(channel_id=1,source_id=sid,external_id='1',title=TITLE,source_url=URL,raw_text=BODY,media_json=json.dumps(['video|'+DIRECT,IMAGE]),article_layout_json=json.dumps(layout))
        row=store.get_article(aid);persisted=json.loads(row['article_layout_json'])
        assert json.loads(row['media_json'])==['video|'+DIRECT]
        assert len([b for b in persisted['blocks'] if b.get('type')=='media'])==1
        assert len(persisted['video_source_snapshot_2381']['layout']['blocks'])==2
        assert build_publication_media_bundle(ChannelConfig(1,'CTRL',''),row).video_fallback_items==(MediaItem('image',IMAGE),)
        with store.connect() as con:
            con.execute("INSERT INTO publication_delivery_journal(article_id,channel_id,state,updated_at) VALUES(?,1,'UNKNOWN',?)",(aid,stamp))
        before=store.get_article(aid)['article_layout_json']
        assert store._trim_article_to_one_media(aid) is False
        assert store.get_article(aid)['article_layout_json']==before
