"""Source-grounded visual story intent. Never grants asset provenance."""
import re

_PHOTO = re.compile(r"(?iu)\b(?:photograph(?:er|y|s|ic)?|photo(?:s|graphy)?|images|artworks|портфоліо|фотограф\w*|фотоконкурс\w*|фотографі\w*)\b")
_COLLECTION = re.compile(r"(?iu)\b(?:contest|competition|awards?|of the year|winners?|portfolio|exhibition|gallery|collection of (?:photos|images|artworks)|сері\w*|конкурс\w*|виставк\w*|галере\w*)\b")
_VISUAL = re.compile(r"(?iu)\b(?:architecture|architectural|design|installation|exhibition|illustration|portfolio|дизайн\w*|архітектур\w*|виставк\w*)\b")
_EXPLICIT = re.compile(r"(?iu)\b(?:series of (?:photographs|photos|images|artworks)|photo gallery|winning (?:photographs|images|photos)|photographic portfolio|сері\w* (?:фотографі\w*|знімк\w*|робіт)|добірк\w* (?:фотографі\w*|знімк\w*|робіт))\b")

def field(article,key):
    try: return str(article[key] or '')
    except (KeyError,IndexError,TypeError): return str(getattr(article,key,'') or '')

def essential_gallery(article):
    """Explicit visual collection as the story; incidental photo captions aren't enough."""
    title=field(article,'title'); raw=field(article,'raw_text')[:6000]
    from .video_recovery_2381 import central_video_signal
    if central_video_signal(title,''): return False
    return bool((_PHOTO.search(title) and _COLLECTION.search(title)) or (_EXPLICIT.search(title)) or (_VISUAL.search(title) and _EXPLICIT.search(raw)))

def gallery_selection(article,raw):
    # Source layout, not topic, admits a gallery. Each asset still needs exact
    # page ownership and the existing independent relevance/recurrence filters.
    return essential_gallery(article) or bool(raw.gallery_detected and raw.gallery_items_found>=2)

def legacy_gallery_selection(article,raw):
    return essential_gallery(article) or bool(raw.gallery_detected and raw.gallery_items_found>=2 and _VISUAL.search(field(article,'title')))

def selected_gallery(candidates, proof_keys, *, essential=False, limit=10):
    from .media_provenance_2414 import asset_key
    from .media import media_identity
    selected=[]; seen=set()
    for item in candidates:
        if item.kind!='image' or asset_key('image',item.url) not in proof_keys: continue
        if not essential and not (getattr(item,'gallery',False) or getattr(item,'featured',False)): continue
        key=media_identity('image',item.url)
        if key in seen: continue
        seen.add(key); selected.append(item)
        if len(selected)>=limit: break
    return selected

def gallery_incomplete(bundle,items=None):
    if not getattr(bundle,'gallery_required_2422',False): return False
    assets=bundle.items if items is None else items
    # All selected distinct images must reach upload. No silent partial gallery.
    return sum(x.kind=='image' for x in assets)<max(2,getattr(bundle,'gallery_items_kept',0))
