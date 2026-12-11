import json
from types import SimpleNamespace as NS
from unittest.mock import patch
from telegram_autopilot.v2 import media_vision_2412 as v
from telegram_autopilot.v2 import openrouter_catalog as c
from telegram_autopilot.v2 import provider_api as api

def row(model="test/vision",quality=1,price=0.0000001):
    return c.OpenRouterModel(model,model,price,price,32000,quality,False,True,0.,0.)

def test_no_text_rank_or_unpriced_route():
    gateway=NS(_model_blocked=lambda p,m:False)
    expensive=row("expensive",price=1)
    unknown=c.OpenRouterModel("unknown","unknown",0,0,32000,4,True)
    assert v._vision_candidates([row(),expensive,unknown],[],gateway,"test",0.006)==[row()]
    assert v._vision_candidates([row()],["different"],gateway,"test",0.006)==[]

def test_vision_catalog_never_loads_legacy_text_cache():
    payload={"data":[{"id":"test/vision","architecture":{"input_modalities":["text","image"],"output_modalities":["text"]},"context_length":32000,"pricing":{"prompt":"0.0000001","completion":"0.0000001","request":"0","image":"0"}}]}
    with patch.object(c,"_VISION_AT",0),patch.object(c,"_VISION_ROWS",()),patch.object(c,"fetch_url",return_value=NS(status=200,json=lambda:payload)) as req,patch.object(c,"_load_cache",side_effect=AssertionError("legacy cache")):
        assert c.vision_catalog()[0].image_input
        assert "input_modalities=" in req.call_args.args[0]
        assert c.vision_catalog()
        assert req.call_count==1

def test_gemini_image_wire_one_request_and_excludes_thought():
    response={"candidates":[{"content":{"parts":[{"thought":True,"text":"thought"},{"text":'{"A01":{"verdict":"PASS","visible":"red drill"}}'}]}}],"usageMetadata":{"promptTokenCount":100,"candidatesTokenCount":20}}
    with patch.object(api,"_request_json",return_value=(200,{},response)) as req:
        result=api.gemini_generate(model="gemini-3.5-flash-lite",api_key="test",prompt="test",max_output_tokens=768,timeout_seconds=25,exact_model=True,json_mode=True,image_jpeg=b"abc")
        assert req.call_count==1 and req.call_args.kwargs["single_request"]
        assert req.call_args.kwargs["payload"]["contents"][0]["parts"][1]["inlineData"]["data"]=="YWJj"
        assert json.loads(result.text)["A01"]["verdict"]=="PASS"


import threading
from contextlib import ExitStack
from unittest.mock import Mock
import pytest

def _reply(model,verdict):
    return api.ProviderReply(text=json.dumps({"A01":{"verdict":verdict,"visible":"red drill"}}),model=model,detail="fixture",input_tokens=10,output_tokens=20,total_tokens=30)

@pytest.mark.parametrize("kind",["no_catalog","transport","bad_contract","paid_denied"])
def test_actual_fallback_contract(kind):
    store=Mock()
    store.openrouter_spend_usd.return_value=0
    cfg=NS(openrouter_models=[],openrouter_api_key="test",gemini_api_key="test",openrouter_daily_budget_usd=3,openrouter_monthly_budget_usd=20)
    gw=NS(_configured=lambda p,c:True,_openrouter_budget_status=lambda c:(True,""),_provider_blocked=lambda p:False,_model_blocked=lambda p,m:False,_provider_call_lock=lambda p:threading.BoundedSemaphore(1))
    with ExitStack() as stack:
        stack.enter_context(patch("telegram_autopilot.secrets_store.load_secrets",return_value=cfg))
        stack.enter_context(patch("telegram_autopilot.v2.ai_gateway.AIGateway",return_value=gw))
        stack.enter_context(patch.object(c,"vision_catalog",return_value=() if kind=="no_catalog" else (row(),)))
        stack.enter_context(patch("telegram_autopilot.v2.ai_cost_2360.reserve_paid_attempt",return_value=kind!="paid_denied"))
        direct=stack.enter_context(patch("telegram_autopilot.v2.support_routes_2364.reserve_support",return_value=True))
        or_call=stack.enter_context(patch.object(api,"openai_compatible_chat",return_value=NS(text="not json",model="test/vision",input_tokens=1,output_tokens=1,total_tokens=2,actual_cost_usd=0)))
        gemini=stack.enter_context(patch.object(api,"gemini_generate",return_value=_reply(v._GEMINI_VISION,"PASS")))
        stack.enter_context(patch.object(v,"_ROUTE_COOLDOWN",{}))
        if kind=="transport":
            or_call.side_effect=api.ProviderAPIError("timeout",kind="timeout")
        assert v._review(store,2,133886,"Ethan Klein","article",b"abc",1)==({"A01":"PASS"},"VISION_REVIEWED")
        assert gemini.call_count==1
        assert direct.call_args.kwargs["image_bytes"]==3
        assert or_call.call_count==(0 if kind in {"no_catalog","paid_denied"} else 1)

@pytest.mark.parametrize("verdict",["FAIL","UNKNOWN"])
def test_no_model_shopping_after_valid_negative(verdict):
    store=Mock()
    store.openrouter_spend_usd.return_value=0
    cfg=NS(openrouter_models=[],openrouter_api_key="test",gemini_api_key="test",openrouter_daily_budget_usd=3,openrouter_monthly_budget_usd=20)
    gw=NS(_configured=lambda p,c:True,_openrouter_budget_status=lambda c:(True,""),_provider_blocked=lambda p:False,_model_blocked=lambda p,m:False,_provider_call_lock=lambda p:threading.BoundedSemaphore(1))
    with patch("telegram_autopilot.secrets_store.load_secrets",return_value=cfg),patch("telegram_autopilot.v2.ai_gateway.AIGateway",return_value=gw),patch.object(c,"vision_catalog",return_value=(row(),)),patch("telegram_autopilot.v2.ai_cost_2360.reserve_paid_attempt",return_value=True),patch.object(api,"openai_compatible_chat",return_value=_reply("test/vision",verdict)),patch.object(api,"gemini_generate") as gemini,patch.object(v,"_ROUTE_COOLDOWN",{}):
        assert v._review(store,2,133886,"Ethan Klein","article",b"abc",1)==({"A01":verdict},"VISION_REVIEWED")
        gemini.assert_not_called()

def test_no_route_and_no_direct_admission_remains_blocked():
    store=Mock()
    cfg=NS(openrouter_models=[],openrouter_api_key="test",gemini_api_key="test")
    gw=NS(_configured=lambda p,c:True,_openrouter_budget_status=lambda c:(True,""),_provider_blocked=lambda p:False,_model_blocked=lambda p,m:False,_provider_call_lock=lambda p:threading.BoundedSemaphore(1))
    with patch("telegram_autopilot.secrets_store.load_secrets",return_value=cfg),patch("telegram_autopilot.v2.ai_gateway.AIGateway",return_value=gw),patch.object(c,"vision_catalog",return_value=()),patch("telegram_autopilot.v2.support_routes_2364.reserve_support",return_value=False),patch.object(api,"gemini_generate") as gemini,patch.object(v,"_ROUTE_COOLDOWN",{}):
        assert v._review(store,2,133886,"Ethan Klein","article",b"abc",1)==(None,"VISION_DIRECT_ADMISSION_LIMIT")
        gemini.assert_not_called()

def test_one_time_legacy_retry_does_not_change_other_state():
    import sqlite3
    from contextlib import contextmanager
    con=sqlite3.connect(":memory:")
    con.executescript("""CREATE TABLE articles(id INTEGER,channel_id INTEGER,source_id INTEGER,stage TEXT,decision TEXT,blocked_by TEXT,last_error_code TEXT,next_retry_at TEXT,published_at TEXT,telegram_message_id TEXT,article_layout_json TEXT);
      CREATE TABLE channels(id INTEGER, enabled INTEGER);
      CREATE TABLE sources(id INTEGER, enabled INTEGER);
      CREATE TABLE publication_delivery_journal(article_id INTEGER);
      CREATE TABLE delivery_receipt_archive(article_id INTEGER);
      CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
      INSERT INTO channels VALUES(2,1); INSERT INTO sources VALUES(1,1);
      INSERT INTO articles VALUES(1,2,1,'READY','PUBLISH','MEDIA','VISION_NO_CAPABLE_MODEL','2026-12-11T16:00:00+02:00','','','{}');
      INSERT INTO articles SELECT 2,channel_id,source_id,stage,decision,blocked_by,'VISION_UNRELATED',next_retry_at,published_at,telegram_message_id,article_layout_json FROM articles WHERE id=1;
      INSERT INTO articles SELECT 3,channel_id,source_id,stage,decision,blocked_by,last_error_code,next_retry_at,published_at,telegram_message_id,article_layout_json FROM articles WHERE id=1;
      INSERT INTO publication_delivery_journal VALUES(3);""")
    @contextmanager
    def transaction():
        with con:
            yield con
    store=NS(transaction=transaction)
    stamp="2026-12-11T15:45:00+02:00"
    assert v.retry_legacy_no_model_once(store,stamp)==1
    assert con.execute("SELECT stage,decision,blocked_by,last_error_code,next_retry_at FROM articles WHERE id=1").fetchone()==("READY","PUBLISH","MEDIA","VISION_NO_CAPABLE_MODEL",stamp)
    assert con.execute("SELECT next_retry_at FROM articles WHERE id=2 OR id=3").fetchall()==[("2026-12-11T16:00:00+02:00",)]*2
    assert v.retry_legacy_no_model_once(store,stamp)==0
    con.close()
