import json
import hashlib
from types import SimpleNamespace as NS
from unittest.mock import patch
import pytest
from telegram_autopilot import collector
from telegram_autopilot.article_extractor import extract_article_content
from telegram_autopilot.media_provenance_2414 import KEY,page_receipt,receipt,evidence_for,filter_bundle,verify_prepared
from telegram_autopilot.media_pipeline import PreparedMedia,PreparedArticleMedia
from telegram_autopilot.v2.media_pipeline import build_publication_media_bundle,MediaItem,MediaBundle
from telegram_autopilot.v2.domain import ChannelConfig
from telegram_autopilot.v2.publisher import Publisher
from telegram_autopilot.v2.editorial_media_preflight_237 import ensure_media_for_editorial_writer,MediaPreflightPending
from telegram_autopilot.v2.editorial_pipeline_24 import parse_brief,select_prompt
PAGE='https://example.org/test-article'
TITLE='Novel fabric paintings distort visual perception'
PHOTO='https://cdn.example.org/paintings.jpg'
FOREIGN='https://cdn.example.org/foreign.jpg'
PLAYER='https://www.youtube.com/watch?v=abcdefghijk'
RAW='Artists experiment with novel fabric paintings and visual perception. The installation changes how viewers interpret painted fabric.'
CHANNEL=ChannelConfig(2,'test','test')
CHANNEL.policy.media_policy='required'
def html(body,head=''):
    return f'<html><head><title>{TITLE} - Creative Design Magazine Website</title><link rel="canonical" href="{PAGE}">{head}</head><body><article><h1>{TITLE}</h1><p>{RAW}</p>{body}</article></body></html>'
def row(records=(),media=(PHOTO,FOREIGN)):
    return dict(id=1,title=TITLE,raw_text=RAW,source_url=PAGE,canonical_source_url=PAGE,article_layout_json=json.dumps({KEY:list(records)}),media_json=json.dumps(list(media)))
def photo(url,score=55):return PreparedMedia(1,'image',url,alt=TITLE,relevance_score=score,width=800,height=600)

@pytest.mark.parametrize('attr',["data-original-src","data-image-src","data-image","data-lazy-srcset"])
def test_hydrate_exact_headline_and_lazy_attribute(attr):
    val=PHOTO+' 800w' if attr.endswith('srcset') else PHOTO
    h=html(f'<img {attr}="{val}"><aside><img {attr}="{FOREIGN}"></aside><a href="/foreign"><img {attr}="{FOREIGN}"></a>')
    with patch.object(collector,'_source_fetch',return_value=NS(body=h.encode(),final_url=PAGE)):
        a=collector.hydrate_article_page(PAGE,title=TITLE)
    r=row();r['article_layout_json']=a.article_layout_json
    assert ('image',PHOTO,'ARTICLE_DOM') in evidence_for(r)
    assert not any(u==FOREIGN for k,u,p in evidence_for(r))
    with patch.object(collector,'_source_fetch',return_value=NS(body=h.encode(),final_url=PAGE+'-other')):
        a=collector.hydrate_article_page(PAGE,title=TITLE)
    r['article_layout_json']=a.article_layout_json
    assert not evidence_for(r)

def test_duplicate_schema_identical_not_conflicting():
    n={'@type':'NewsArticle','url':PAGE,'headline':TITLE,'image':PHOTO}
    tag=lambda node:f'<script type="application/ld+json">{json.dumps(node)}</script>'
    assert ['image',PHOTO,'ARTICLE_SCHEMA_IMAGE'] in page_receipt(html('',tag(n)+tag(n)),PAGE,TITLE)['assets']
    assert not page_receipt(html('',tag(n)+tag(dict(n,image=FOREIGN))),PAGE,TITLE)['assets']

def test_proven_lead_selected_before_high_score_unproven():
    r=row([receipt(PAGE,TITLE,[('image',PHOTO,'ARTICLE_DOM')])])
    p=PreparedArticleMedia(None,[photo(FOREIGN,100),photo(PHOTO,55)])
    with patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=p):
        b=build_publication_media_bundle(CHANNEL,r)
        assert b.items==(MediaItem('image',PHOTO),)
        assert dict(b.drop_reasons)['unproven_before_lead_2418']==1
        assert filter_bundle(b).items==b.items
        legacy=build_publication_media_bundle(CHANNEL,r,prefer_provenance=False)
        assert legacy.items==(MediaItem('image',FOREIGN),)
        assert not filter_bundle(legacy).count
        assert not filter_bundle(build_publication_media_bundle(CHANNEL,row())).count

def test_no_fuzzy_url_or_wrong_player():
    b=MediaBundle((MediaItem('image',PHOTO+'?foreign=1'),),provenance=(('image',PHOTO,'ARTICLE_DOM'),))
    assert not filter_bundle(b).count
    b=MediaBundle((MediaItem('video',PLAYER),),provenance=(('image',PHOTO,'ARTICLE_DOM'),),central_source_video=True)
    assert not filter_bundle(b).count
    from telegram_autopilot.player_integrity_2412 import metadata_verdict
    assert metadata_verdict('Sandvik underground drill has a robot captain','Lucid EV podcast')!='PASS'
    b=MediaBundle((MediaItem('image',PHOTO),),provenance=(('image',PHOTO,'ARTICLE_DOM'),))
    data=b'fixture';m=NS(kind='image',source_url=PHOTO,data=data,digest=hashlib.sha256(data).hexdigest())
    assert verify_prepared(b,[m])=='PASS'
    m.data=b'changed';assert verify_prepared(b,[m])!='PASS'

class Store:
    def __init__(self,r): self.r=dict(r);self.writes=0
    def update_article(self,aid,**kwargs):self.r.update(kwargs);self.writes+=1
    def get_article(self,aid):return self.r
    def recurrent_web_media_urls(self,aid):return set()

def test_recovery_only_reports_proven_asset_and_preserves_rss():
    r=row([receipt(PAGE,TITLE,[('image',PHOTO,'RSS_ITEM_IMAGE')])]);store=Store(r)
    ref=NS(title=TITLE,media_urls=[PHOTO,FOREIGN],article_layout_json=json.dumps({KEY:[receipt(PAGE,TITLE,[])]}))
    with patch.object(collector,'hydrate_article_page',return_value=ref),patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=PreparedArticleMedia(None,[photo(FOREIGN,100),photo(PHOTO)])):
        updated,b,outcome=Publisher(store)._recover_missing_source_media(CHANNEL,r,PAGE,set(),force_provenance=True)
    assert outcome=='recovered' and b.items==(MediaItem('image',PHOTO),) and store.writes==1
    assert ('image',PHOTO,'RSS_ITEM_IMAGE') in evidence_for(updated)
    assert updated['raw_text']==r['raw_text']
    r=row();store=Store(r)
    with patch.object(collector,'hydrate_article_page',return_value=ref),patch('telegram_autopilot.media_pipeline.prepare_article_media',return_value=PreparedArticleMedia(None,[photo(FOREIGN,100),photo(PHOTO)])):
        updated,b,outcome=Publisher(store)._recover_missing_source_media(CHANNEL,r,PAGE,set(),force_provenance=True)
    assert outcome=='provenance_unverified' and not b.count and store.writes==0

def test_prewriter_no_unproven_media():
    r=row();store=Store(r)
    b=MediaBundle((MediaItem('image',PHOTO),))
    with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=b),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=False),patch.object(Publisher,'_recover_missing_source_media',return_value=(r,b,'provenance_unverified')) as recovery:
        with pytest.raises(MediaPreflightPending):ensure_media_for_editorial_writer(store,CHANNEL,r)
        assert recovery.call_args.kwargs['force_provenance'] is True
    proved=MediaBundle((MediaItem('image',PHOTO),),provenance=(('image',PHOTO,'ARTICLE_DOM'),))
    with patch('telegram_autopilot.v2.media_pipeline.build_publication_media_bundle',return_value=proved),patch('telegram_autopilot.v2.editorial_pipeline_24.central_video_intent',return_value=False),patch.object(Publisher,'_recover_missing_source_media') as recovery:
        assert ensure_media_for_editorial_writer(store,CHANNEL,r)==r
        recovery.assert_not_called()

def test_regional_contract_does_not_admit_invalid_publish():
    from telegram_autopilot.v2.domain import ChannelMode
    c=ChannelConfig(3,'regional','test',mode=ChannelMode.MONITORING,pipeline_v3='on')
    p=select_prompt(c,row(),RAW)
    assert 'Для publish обов’язкові event_type' in p
    with pytest.raises(ValueError):parse_brief(json.dumps({'decision':'reject','reason_uk':'поза областю','reject_code':'bogus'}),RAW,regional=True)
    with pytest.raises(ValueError):parse_brief(json.dumps({'decision':'publish','reason_uk':'подія'}),RAW,regional=True)
    assert parse_brief(json.dumps({'decision':'reject','reason_uk':'поза областю','reject_code':'off_topic'}),RAW,regional=True).decision=='reject'
