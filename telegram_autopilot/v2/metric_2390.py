"""Exact-source, local metric normalization. No global numeric whitelist.
Only explicit numeric/unit pairs in the main source support a conversion.
Rounded half up to the stated precision, not a new performance benchmark.
"""
import re
from decimal import Decimal, ROUND_HALF_UP
from .editorial_policy_2390 import main_body

# Match longest unit first. No generic pounds sterling, inch screens or
# nautical miles. Feet are metres; square feet are square metres.
_GROUPS = (
    (r'mph|miles? per hour', r'мил(?:я|і|ь)\s*/\s*год|мил(?:я|і|ь)\s+за\s+годину', 'км/год', '1.609344', '1'),
    (r'lb[ -]ft|pound[ -]feet|pound[ -]foot', r'фунт(?:ів)?[ -]фут(?:ів|и)?', 'Н·м', '1.3558179483314', '1'),
    (r'square (?:feet|foot)|sq\.?\s*ft', r'квадратн\w*\s+фут(?:ів|и)?', 'м²', '0.09290304', '1'),
    (r'miles?', r'мил(?:я|і|ь)(?!\s*/\s*год|\s+за\s+годину)', 'км', '1.609344', '1'),
    (r'feet|foot', r'фут(?:ів|и)?', 'м', '0.3048', '0.01'),
    (r'pounds?|lbs?', r'фунт(?:ів|и)?(?![ -]фут|\s+стерлінг)', 'кг', '0.45359237', '0.1'),
    (r'°\s*F|degrees Fahrenheit', r'°\s*F|градус\w*\s+за\s+Фаренгейт\w*', '°C', None, '0.1'),
)
_NUM = r'(?<![\w.,+\-])(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:[.,]\d+)?)(?![\d.,])'
_UKNUM = r'(?<![\w.,+\-])(-?\d{1,3}(?:[ \u00a0]\d{3})+|-?\d+(?:[.,]\d+)?)(?![\d.,])'
def _decimal(s,english=False):
    s=s.replace(' ','').replace('\u00a0','')
    if english and re.fullmatch(r'-?\d{1,3}(?:,\d{3})+(?:\.\d+)?',s):s=s.replace(',','')
    return Decimal(s.replace(',','.'))
def _format(n):
    s=format(n,'f');return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.',',')
def _pairs(source):
    source=re.sub(r'https?://\S+',' ',source)
    # Do not interpret nautical miles as statute miles or pound sterling as mass.
    for en,uk,metric,factor,precision in _GROUPS:
        p=re.compile(_NUM+r'\s*(?:'+en+r')(?![\w/-])',re.I)
        for m in p.finditer(source):
            if en==r'miles?' and re.match(r'\s+per hour',source[m.end():],re.I):continue
            if en==r'pounds?|lbs?' and re.match(r'\s+(?:sterling|of torque)|[ -](?:feet|foot|ft)',source[m.end():],re.I):continue
            if en==r'feet|foot' and re.match(r'\s+square',source[m.end():],re.I):continue
            n=_decimal(m[1],True)
            v=(n*Decimal(factor) if factor else (n-32)*Decimal(5)/Decimal(9)).quantize(Decimal(precision),rounding=ROUND_HALF_UP)
            yield uk,metric,n,v,m[1]
def normalize(article,text):
    # Quotes and URLs are left intact rather than rewriting literal evidence.
    if any(c in text for c in ('«','»','“','”','"')):return text
    source=main_body(article)
    for uk,metric,n,v,_ in _pairs(source):
        p=re.compile(_UKNUM+r'\s*(?:'+uk+r')(?![\w/])',re.I)
        text=p.sub(lambda m: _format(v)+' '+metric if _decimal(m[1])==n else m[0],text)
    return text

def numeric_evidence(source,text):
    """Substitute only the numeric span of a correct metric pair for QA.
    Same amount elsewhere or wrong dimension cannot authorize a new number.
    """
    source=re.split(r'(?i)Read Full Article|What to Read Next|Related (?:Posts|Stories|Articles)',source,maxsplit=1)[0]
    for _,metric,n,v,original in _pairs(source):
        p=re.compile(_UKNUM+r'\s*'+re.escape(metric)+r'(?![\w/])',re.I)
        text=p.sub(lambda m: original+' '+metric if _decimal(m[1])==v else m[0],text)
    return text

# Explicit equivalent metric pairs are accepted too. Prevent a number from
# elsewhere in SOURCE authorizing a false conversion merely by numeric overlap.
_METRIC_EN = {'км/год':r'km/h|kph|km per hour|kilomet(?:er|re)s? per hour', 'км':r'km|kilomet(?:er|re)s?', 'Н·м':r'Nm|N[ ·.-]m|newton[ -]met(?:er|re)s?', 'м²':r'm²|m2|square met(?:er|re)s?', 'м':r'm|met(?:er|re)s?', 'кг':r'kg|kilograms?', '°C':r'°\s*C|degrees Celsius'}
def conversion_issues(article,text):
    source=main_body(article); known={}
    for _,unit,_,v,_ in _pairs(source): known.setdefault(unit,set()).add(v)
    for unit,values in known.items():
        explicit=re.compile(_NUM+r'\s*(?:'+_METRIC_EN[unit]+'|'+re.escape(unit)+r')(?![\w/])',re.I)
        values.update(_decimal(m[1],True) for m in explicit.finditer(source))
        output=re.compile(_UKNUM+r'\s*'+re.escape(unit)+r'(?![\w/])',re.I)
        for m in output.finditer(text):
            if _decimal(m[1]) not in values:
                return ('METRIC_CONVERSION_2390: перевір точне значення й одиницю за SOURCE; не замінюй 60 mph на 100 км/год',)
    return ()
