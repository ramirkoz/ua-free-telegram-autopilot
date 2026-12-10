from dataclasses import replace
from telegram_autopilot.v2 import editorial_pipeline_24 as p
from test_pipeline_24_stage2 import case,brief
import json

def test_activation_keeps_existing_ready_and_does_not_grant_acceptance(tmp_path):
    store,ch,a,text=case(tmp_path)
    with store.connect() as con: con.execute('DELETE FROM editorial_pipeline_24')
    store.update_article(a['id'],final_text=text);store.mark_ready(a['id'])
    assert p.activate_configured_channels(store)==1
    ch=store.get_channel(2); a=store.get_article(a['id'])
    assert p.enabled(ch) and p.carryover(store,ch,a,text)
    assert not p.acceptance(store,ch,a,text)
    assert not p.carryover(store,ch,a,text+'!')
    assert p.activate_configured_channels(store)==0
    with store.connect() as con:con.execute("UPDATE editorial_pipeline_24 SET mode='off'")
    assert p.activate_configured_channels(store)==0
    assert not p.enabled(store.get_channel(2))

def test_signature_preserves_updates_and_missing_dates(tmp_path):
    _,ch,a,_=case(tmp_path);source=p._source(a);b=brief(source)
    first=p.parse_brief(json.dumps(b),source)
    assert p._same_brief_event(first,first)
    changed=replace(first,supporting_facts=({'fact_uk':'Новий факт','evidence':first.lead_evidence},))
    assert not p._same_brief_event(changed,first)
    assert not p._same_brief_event(replace(first,event_signature={**first.event_signature,'date':''}),first)
    assert not p._same_brief_event(replace(first,event_signature={**first.event_signature,'place':'Київ'}),first)
