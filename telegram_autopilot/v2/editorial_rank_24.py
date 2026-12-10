"""Bounded, zero-AI work-order ranking. No candidate is rejected or expired here.
The input is the already eligible queue window ordered by the existing TTL and
source-priority policy. Prefer concrete source information, not a genre veto.
"""
from __future__ import annotations
import re
from .editorial_core_24 import clean_source, field
BATCH_SIZE=20

def rank_batch(rows):
    rows=list(rows)[:BATCH_SIZE]
    def score(pair):
        index,row=pair
        title=str(field(row,'rank_title',field(row,'title')))
        body=clean_source(str(field(row,'rank_body',field(row,'raw_text'))),title)[:1200]
        lead=' '.join(body.split())[:300]
        words=re.findall(r'[^\W\d_]+',lead.casefold())
        richness=min(18,len(set(words)))
        evidence=min(6,len(re.findall(r'\b\d+(?:[.,]\d+)?\b',title+' '+lead)))
        # Penalize boilerplate/teasers only as ordering, never as a decision.
        thin=12 if len(words)<10 else 0
        return (richness+evidence-thin-index*0.8,-index)
    return [row for _,row in sorted(enumerate(rows),key=score,reverse=True)]
