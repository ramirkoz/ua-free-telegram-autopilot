from types import SimpleNamespace as NS
import pytest
from telegram_autopilot.v2.writing_quality_2416 import copy_issues, paid_copy_slot, diagnostics
from telegram_autopilot.v2.openrouter_catalog import OpenRouterModel
from telegram_autopilot.v2 import ai_gateway as ag
from telegram_autopilot.v2.ai_gateway import GatewayExhausted
from telegram_autopilot.ai_router import Slot
from test_2319_operator_editorial_router import _gateway

@pytest.mark.parametrize('text,code',[
    ('Автівки пошкоджено вдруге. സംഭവം','COPY2416_FOREIGN_SCRIPT'),
    ('Введіть її номер на та візьміть чек у продавця.','COPY2416_MISSING_LINK_OR_OBJECT'),
    ('Чоловік у 60-х звернувся до ChatGPT.','COPY2416_AGE_CALQUE'),
    ('Цеглинний V6 з’єднаний із диференціалом.','COPY2416_LITERAL_CALQUE'),
    ('Тривала висока вологість імітація поту впливали на матеріал.','COPY2416_LITERAL_CALQUE'),
    ('Утворили хвилевідну кавіті.','COPY2416_LITERAL_CALQUE'),
])
def test_live_defects(text,code):
    assert code in copy_issues(text)

@pytest.mark.parametrize('text,source',[
    ('LEGO Technic відтворює двигун V6.',''),
    ('Чоловік віком понад 60 років звернувся до ChatGPT.',''),
    ('Команда виміряла 214 мкс і 65°C.',''),
    ('Японська назва 東京.','東京'),
    ('У дослідженні не доведено причинного зв’язку.',''),
    ('Перейдіть на сайт example.com та візьміть чек.',''),
])
def test_valid_copy(text,source): assert not copy_issues(text,source)

def test_diagnostics_no_replacement():
    d=diagnostics({'reason_uk':'bad','checks':{},'issues':[{'type':'calque','quote':'old','replacement':'not writer','evidence':'source'}]})
    assert d['issues']==[{'type':'calque','quote':'old','evidence':'source'}]

@pytest.mark.parametrize('purpose',['writer','final_editor','rewrite','complex_rewrite'])
@pytest.mark.parametrize('model,provider,price,free', [('openai/gpt-6-luna:free','openrouter',.000001,False),('openai/gpt-6-luna','openrouter',0,True),('openai/gpt-6-luna','groq',.000001,False),('mistralai/mistral-nemo','openrouter',.000001,False)])
def test_manual_unapproved_never_sent(monkeypatch,purpose,model,provider,price,free):
    g,_=_gateway(monkeypatch)
    cfg=NS(ai_mode='openrouter',openrouter_models=[model])
    monkeypatch.setattr(ag,'load_secrets',lambda:cfg)
    monkeypatch.setattr(g,'_openrouter_task_slots',lambda *a,**kw:[Slot(1,provider,model,'fixture')])
    monkeypatch.setattr(ag,'model_catalog',lambda:[OpenRouterModel(model,model,price,price,128000,4,free)])
    calls=[];monkeypatch.setattr(g,'_call_slot',lambda *a,**kw:calls.append(1))
    with pytest.raises(GatewayExhausted):g.run('source',purpose=purpose)
    assert not calls


def test_old_ready_reader_copy_held_without_paid_review(monkeypatch):
    from telegram_autopilot.v2 import editorial_pipeline_24 as p
    from unittest.mock import Mock
    a={'id':1,'title':'A story','raw_text':'Original source','draft_text':'Стара чернетка.','ai_provider':'openrouter','ai_model':'openai/gpt-6-luna'}
    monkeypatch.setattr(p,'get_receipt',lambda *a:{'policy_244':True})
    monkeypatch.setattr(p,'lane',lambda ch:'creative')
    monkeypatch.setattr(p,'copy_issue',lambda *a:'')
    g=Mock()
    assert p.revalidate_ready_244(None,g,NS(id=2,policy='policy'),a,'Текст контролера.')=='COPY2416_READY_AUTHOR_UNVERIFIED'
    g.run.assert_not_called()
