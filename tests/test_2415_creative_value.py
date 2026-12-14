"""Owner-rejected post #1778; synthetic paraphrases and exact public identity."""
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import pytest
from telegram_autopilot.v2 import editorial_policy_2415 as policy
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from telegram_autopilot.v2 import editorial_owner_2368 as owner
from telegram_autopilot.v2 import ai_cost_2360 as cost

C=NS(id=2,mode='editorial',pipeline_v3='on',editorial_runtime_profile='commercial_editorial',policy=NS(rejection_rules='',selection_rules='',selector_extra_prompt=''))

def article(title,raw='',url='https://example.com/story'):
    return dict(id=133886,source_id=230,title=title,raw_text=raw or title,source_url=url,canonical_source_url=url,source_published_at='2026-12-11')

BAD=article('Ethan Klein returns to H3 Podcast channel with plans to run the show himself','The host returned after his affair and divorce. He used ChatGPT to stream.', 'https://www.dexerto.com/youtube/'+policy.EXACT_SLUG+'/')
@pytest.mark.parametrize('a',[BAD,article('Streamer files for divorce from spouse'),article('YouTuber returns to channel','The YouTuber went live for the first time since his affair. His wife filed for divorce.'),article('Блогер розповів про розлучення')])
def test_reject_gossip_before_ai(a):
    assert policy.source_reason('creative',a)
    assert not policy.source_reason('science',a)
    assert not policy.source_reason('regional',a)
    g=Mock(); eng=NS(gateway=g)
    with patch.object(p,'lane',return_value='creative'):
        assert str(p.choose(eng,C,a).decision)=='REJECT'
    g.run.assert_not_called()

@pytest.mark.parametrize('title',['Lady Gaga appears in The Witcher IV trailer','A streamer creates an interactive game','Celebrity launches design campaign inspired by divorce','Study examines divorce and social media','New documentary about celebrity relationship drama','YouTuber tests a prototype robotic camera','Nike and LEGO unveil a collaboration','Ethan Klein unveils an original short film'])
def test_no_name_or_topic_blacklist(title):
    assert policy.source_reason('creative',article(title))==''

def test_exact_bad_ready_overrides_cached_approval():
    g=Mock()
    with patch.object(p,'lane',return_value='creative'),patch.object(p,'get_receipt',return_value={'policy_244':True,'creative_revision':policy.REVISION}):
        assert p.revalidate_ready_244(None,g,C,BAD,'Text.')=='CREATIVE_OWNER_REJECTED_H3_GOSSIP_2415'
    g.run.assert_not_called()

def test_old_accepted_rechecked_once_and_new_receipt_reused():
    a=article('New origami lamp','A designer built a lamp using folded paper.'); text='Лампу зробили зі складеного паперу.'; a.update(draft_text=text,ai_provider='openrouter',ai_model='openai/gpt-6-luna')
    g=Mock(); g.run.return_value=NS(text=json.dumps(dict(verdict='publish',checks={k:True for k in p.CHECKS},reason_uk='Незвичайний дизайн.',issues=[])))
    cache={}
    with patch.object(p,'lane',return_value='creative'),patch.object(p,'get_receipt',side_effect=lambda _,aid,stage,token:cache.get((stage,token))),patch.object(p,'put_receipt',side_effect=lambda _,aid,stage,token,payload:cache.__setitem__((stage,token),payload)):
        token=p.key(C,a,'accepted',text)
        cache['accepted',token]={'policy_244':True,'reason':'Old accepted'}
        assert not p.revalidate_ready_244(None,g,C,a,text)
        assert not p.revalidate_ready_244(None,g,C,a,text)
        assert cache['accepted',token]['creative_revision']==policy.REVISION
        assert g.run.call_count==1
        assert policy.REVIEW_RULE in g.run.call_args.args[0]

def test_old_reader_digest_only_creative_changes(monkeypatch):
    a=article('Original lamp'); t='Text.'
    with patch.object(owner,'role',return_value='creative'):
        new=cost.review_key(C,a,t)
    with patch.object(owner,'role',return_value='science'):
        old=cost.review_key(C,a,t)
    assert new!=old
    assert cost.review_key(C,a,t)==new

def test_no_story_terminal_for_ready():
    a=article('A celebrity returns to the show','An ambiguous story that needs a review.'); text='Текст.'; a.update(draft_text=text,ai_provider='openrouter',ai_model='openai/gpt-6-luna')
    g=Mock(); g.run.return_value=NS(text=json.dumps(dict(verdict='reject',checks={k:k!='lead' for k in p.CHECKS},reason_uk='NO_STORY: особистий конфлікт',issues=[dict(type='other',quote=text,replacement='')])))
    with patch.object(p,'lane',return_value='creative'),patch.object(p,'get_receipt',return_value=None),patch.object(p,'put_receipt'):
        assert p.revalidate_ready_244(None,g,C,a,text).startswith('CREATIVE_NO_STORY_2415:')
