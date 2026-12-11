"""Offline visual gate contracts. No paid network, actual generated pixels."""
import hashlib
import io
import json
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image
import pytest
from telegram_autopilot.v2 import media_vision_2412 as v

def photo(color):
    b=io.BytesIO()
    Image.new("RGB",(300,200),color).save(b,"PNG")
    data=b.getvalue()
    return NS(kind="image",source_url="https://example.org/"+color+".png",data=data,digest=hashlib.sha256(data).hexdigest())

def test_contact_sheet_and_digest():
    a,b=photo("red"),photo("blue")
    im=Image.open(io.BytesIO(v.contact_sheet([a,b])))
    assert im.format=="JPEG" and im.width<=1280 and im.height<=1280
    a.digest="wrong"
    with pytest.raises(ValueError):v.contact_sheet([a,b])

def test_exact_response():
    result={"A01":{"verdict":"PASS","visible":"red drill"},"A02":{"verdict":"FAIL","visible":"football scarf"}}
    assert v._parse(json.dumps(result),2)=={"A01":"PASS","A02":"FAIL"}
    with pytest.raises(ValueError):v._parse(json.dumps(result),1)
    with pytest.raises(ValueError):v._parse('{"A01":{"verdict":"PASS","visible":"drill","verdict":"FAIL"}}',1)

def test_cache_is_article_and_actual_bytes_bound():
    a=photo("red"); article={"id":1,"title":"Sandvik drill","raw_text":"actual drill"}; ch=NS(id=1)
    with patch.object(v,"_review",return_value=({"A01":"PASS"},"VISION_REVIEWED")) as r:
        assert v.review_prepared(None,ch,article,[a])=="PASS"
        assert v.review_prepared(None,ch,article,[a])=="PASS"
        assert r.call_count==1
        assert v.review_prepared(None,ch,dict(article,id=2),[a])=="PASS"
        assert r.call_count==2
        assert v.review_prepared(None,ch,article,[photo("blue")])=="PASS"
        assert r.call_count==3
    with patch.object(v,"_review",return_value=({"A01":"FAIL"},"VISION_REVIEWED")):
        assert v.review_prepared(None,ch,dict(article,id=3),[a])=="VISION_UNRELATED"
    with patch.object(v,"_review",return_value=({"A01":"UNKNOWN"},"VISION_REVIEWED")):
        assert v.review_prepared(None,ch,dict(article,id=4),[a])=="VISION_UNVERIFIED"
    a.data=b"changed"
    assert v.review_prepared(None,ch,article,[a])=="VISION_DIGEST_MISMATCH"

def test_no_vision_route_is_not_approval():
    with patch.object(v,"_review",return_value=(None,"VISION_NO_CAPABLE_MODEL")):
        assert v.review_prepared(None,NS(id=2),{"id":5,"title":"Story"},[photo("green")])=="VISION_NO_CAPABLE_MODEL"

def test_projected_price_includes_image_and_request():
    row=NS(prompt_price=0.0000001,completion_price=0.0000002,image_price=0.0003,request_price=0.0001)
    assert v._project(row,"x"*1000)>0.001
    row.image_price=float("inf")
    assert v._project(row,"x")==float("inf")
