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
