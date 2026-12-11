"""Owner-feedback incident and no-regression replay, no live calls."""
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from telegram_autopilot.v2 import editorial_policy_247 as p
from telegram_autopilot.v2 import editorial_policy_244 as shared
from telegram_autopilot.v2 import editorial_pipeline_24 as pipeline
from telegram_autopilot.v2 import editorial_owner_2368 as owner
from telegram_autopilot.v2.editorial_policy_245 import copy_issue
from telegram_autopilot.v2.editorial_core_24 import attempt_shape
from telegram_autopilot.v2.domain import ChannelConfig,ChannelPolicy,EditorialRuntimeProfile
BAD={'id':133100,'title':'Man lost in mountains for three days drinks his own sweat to survive after being attacked by bees','canonical_source_url':'https://www.dexerto.com/entertainment/man-lost-in-mountains-for-three-days-drinks-his-own-sweat-to-survive-after-being-attacked-by-bees-3435746/','raw_text':'A man was found alive after three days.'}
BAD_COPY='Карлос сказав Cadena 3, що рівень річки піднявся на 15 метрів; це його твердження, не незалежне вимірювання.'
C=ChannelConfig(2,'ПРОДАНО!','@fixture',editorial_runtime_profile=EditorialRuntimeProfile.COMMERCIAL_EDITORIAL,policy=ChannelPolicy(),pipeline_v3='on')

def test_actual_bad_source_before_paid_selector():
    assert shared.source_reason('creative',BAD)=='CREATIVE_OWNER_REJECTED_SURVIVAL_CURIOSITY_247'
    assert owner.source_reason(C,BAD)==shared.source_reason('creative',BAD)
    engine=SimpleNamespace(gateway=Mock())
    assert str(pipeline.choose(engine,C,BAD).decision)=='REJECT'
    engine.gateway.run.assert_not_called()

def test_source_url_retains_decision_on_edited_title():
    assert p.source_reason('creative',dict(BAD,title='Рибалку знайшли живим'))
    assert not p.source_reason('regional',BAD)

@pytest.mark.parametrize('title',['Fortnite players already unlocked Thor’s hammer for everyone by winning 22 straight games','Vought Rising official trailer released','A possible remake of The Simpsons: Hit & Run','Researchers examine mind blanking','New study explores cannabis and stress','A rescue worker saved six people in the mountains','A fisherman designs an innovative device to collect sweat','Apple accessibility film about parents with disabilities','Huawei WiFi 7 router with magnetic cover'])
def test_do_not_blacklist_genres(title):
    assert not shared.source_reason('creative',{'title':title})

def test_copy_internal_caveat_at_all_gates():
    assert p.copy_issue(BAD_COPY)=='EDITORIAL_INTERNAL_CAVEAT_247'
    assert copy_issue(BAD,BAD_COPY)=='EDITORIAL_INTERNAL_CAVEAT_247'
    assert 'EDITORIAL_INTERNAL_CAVEAT_247' in owner.copy_issues(C,BAD,BAD_COPY)
    g=Mock()
    with patch.object(pipeline,'get_receipt',return_value={'policy_244':True}):
        assert pipeline.revalidate_ready_244(None,g,C,BAD,BAD_COPY)=='EDITORIAL_INTERNAL_CAVEAT_247'
    g.run.assert_not_called()

def test_old_ready_topic_cannot_reuse_approval():
    g=Mock()
    with patch.object(pipeline,'get_receipt',return_value={'policy_244':True}):
        assert pipeline.revalidate_ready_244(None,g,C,BAD,'Рибалку врятовано.')=='CREATIVE_OWNER_REJECTED_SURVIVAL_CURIOSITY_247'
    g.run.assert_not_called()

def test_awkward_age():
    assert p.copy_issue('Карлос і Емануель Пачеко, 31 рік, відокремилися від решти.')=='EDITORIAL_AGE_APPOSITION_247'

@pytest.mark.parametrize('text',['За словами Карлоса, рівень річки піднявся на 15 метрів.','Дослідники наголошують, що результати потребують незалежного підтвердження.','Компанія стверджує, що пристрій працює 15 годин. Незалежних тестів поки немає.','У дослідженні немає контрольної групи.','Він сказав: «Це його твердження, не незалежне вимірювання».','31-річний Емануель Пачеко звернувся по допомогу.'])
def test_meaningful_attribution_and_qualifiers_preserved(text):assert not p.copy_issue(text)

def test_prompt_feedback_and_json_trace():
    s=pipeline.select_prompt(C,BAD,BAD['raw_text'])
    assert 'рибалка пив піт' in s and 'молота Тора' in s and 'психологію' in s
    b=pipeline.StoryBrief('publish','why','','',(),(),{},'','none')
    w=pipeline.writer_prompt(C,BAD,'SOURCE EXACT',b,900)
    r=pipeline.review_prompt(BAD,'SOURCE EXACT',b,'ПОСТ.',C)
    assert 'не незалежне вимірювання' in w and 'службових фактчек-застережень' in r
    shape=attempt_shape(r)
    assert shape['source_section_chars']==len('SOURCE EXACT') and shape['draft_section_chars']==len('ПОСТ.')
    assert attempt_shape(w)['draft_section_chars']==0
    assert 'SOURCE EXACT' not in repr(shape) and 'ПОСТ.' not in repr(shape)
