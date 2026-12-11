"""Independent DOM parser for isolating article media from recommendation cards.
Beautiful Soup 4 + Soup Sieve, no network or script execution.
Only select one article subtree if its heading agrees with the page title.
"""
from __future__ import annotations
import re
from urllib.parse import urljoin, urlsplit

_NOISE = re.compile(r'(?i)(?:^|[-_\s])(?:related|recommended|recommendation|read-more|more-stories|also-read|popular-posts|trending|sidebar|newsletter|social-share|author-bio|ad-slot|ad-unit|advertisement|outbrain|taboola)(?:$|[-_\s])')

def _tokens(s):
    return set(re.findall(r'[^\W_]{3,}',str(s or '').casefold()))

def _same_heading(a,b):
    x,y=_tokens(a),_tokens(b)
    return bool(x and y and len(x&y)>=min(3,len(x),len(y)) and len(x&y)/min(len(x),len(y))>=.75)

def isolate(html,base_url):
    # Keep old parsing behavior if a unique authoritative article cannot be located.
    # No replacement of text from a different article or generic external search.
    if len(html)>8_000_000: return html, False
    try:
        from bs4 import BeautifulSoup
        s=BeautifulSoup(html,'html.parser')
    except (ImportError,ValueError,RecursionError): return html,False
    meta=s.find('meta',attrs={'property':'og:title'})
    headline=meta.get('content','') if meta else ''
    if not headline and s.title: headline=s.title.get_text(' ',strip=True)
    h1s=[h for h in s.find_all('h1') if _same_heading(h.get_text(' ',strip=True),headline)]
    if len(h1s)!=1:return html,False
    h=h1s[0]; root=h.find_parent('article') or h.find_parent('main')
    if root is None:return html,False
    # Remove secondary article cards, known recommendation rails and navigation.
    # Do not remove campaign content simply because the story is advertising.
    for child in list(s.body.find_all(True) if s.body else root.find_all(True)):
        if child.parent is None or not child.name:continue
        attrs=' '.join([str(child.get('id','')),*[str(c) for c in child.get('class',[])],str(child.get('aria-label',''))])
        if child.name in {'aside','nav','footer'} or (child.name=='article' and child is not root) or _NOISE.search(attrs):
            # Preserve the headline ancestor and actual editorial body.
            if child is root or child is h or h in child.descendants:continue
            child.decompose()
    # Preserve explicit page-level hero/gallery candidates; existing source-identity
    # rules validate these separately. Foreign article cards and rails were removed.
    return str(s),True
