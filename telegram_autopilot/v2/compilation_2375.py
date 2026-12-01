"""Owner hard veto: source-owned roundup format, not factual enumerations."""
import re

REASON = "EDITORIAL_NO_COMPILATIONS_2375"

def field(row, key):
    try: return str(row[key] or "")
    except (KeyError, IndexError, TypeError): return str(getattr(row,key,"") or "")

# Headline-level genre markers; don't classify incidental page recommendation cards.
_EXPLICIT = re.compile(r"(?iu)\b(?:gift\s+guides?|buying\s+guides?|(?:news|photo|gift|deal|product|gadget|meme)\s+roundups?|roundup\s+of|round-up\s+of|listicles?|(?:daily|weekly|monthly)\s+(?:news\s+)?(?:digest|roundup)|(?:news|photo)\s+digest|(?:добірк\w*|підбірк\w*|фотодобірк\w*|дайджест\w*)|(?:рейтинг\w*|топ[-– ]?\d+)\s+(?:найкращ\w*|товар\w*|гаджет\w*|фільм\w*|книг\w*|фото\w*|подарунк\w*))\b")
_RANKED = re.compile(r"(?iu)^\s*[^\w]*?(?:(?:the|our|these|top)\s+)?\d{1,3}\s+(?:of\s+the\s+)?(?:best|worst|top|must-have|must-see|favorite|favourite|greatest|coolest|funniest|weirdest|funny|hilarious|amazing|incredible|beautiful|unusual|дивн\w*|смішн\w*|найкращ\w*|найгірш\w*|найцікав\w*|найсмішн\w*|найдивн\w*)\b")
_LIST = re.compile(r"(?iu)^\s*[^\w]*?(?:(?:the|our|these|top)\s+)?\d{1,3}\s+(?:gifts?|stocking\s+stuffers?|gadgets?|products?|deals?|memes?|photos?|pictures?|things|ways|tips|ideas|movies|books|games|подарунк\w*|гаджет\w*|товар\w*|фото\w*|мем\w*|порад\w*|способ\w*|ідей|фільм\w*|книг\w*)\b")
_LIST_INTRO = re.compile(r"(?iu)\b(?:we(?:'ve|’ve| have)\s+(?:rounded\s+up|compiled|picked|selected)|(?:our|these)\s+(?:\w+\s+)?(?:picks|favorites|favourites)|here\s+are\s+(?:the\s+)?\d+\s+(?:best|top|ways|things|ideas)|(?:зібрали|відібрали|підготували)\s+(?:для\s+вас\s+)?(?:добірк\w*|підбірк\w*|топ|\d+\s+(?:найкращ\w*|товар\w*|порад\w*)))\b")
_HEADING = re.compile(r"(?m)^\s*(\d{1,2})[.)]\s+[^\n]{3,120}$")

# A source describing a ranking *result* or a single scientific finding with
# numbered outcomes isn't itself a ranked roundup. No blanket 'list' keyword.
def compilation_reason(row):
    title=field(row,"title").strip()[:1000]
    raw=field(row,"raw_text")
    if _EXPLICIT.search(title) or _RANKED.search(title):
        return REASON
    if _LIST.search(title) and not re.search(r"(?iu)\b(?:photos? (?:show|reveal|capture)|фото\s+(?:показують|зафіксували)|(?:games?|products?|gadgets?|товар\w*|ігор)\s+(?:were|are|have been|won|recalled|banned|відкликали|заборонили))\b", title):
        return REASON
    lead=raw[:1800]
    nums={int(m.group(1)) for m in _HEADING.finditer(raw[:16000])}
    if (_LIST_INTRO.search(lead) or re.search(r"(?iu)\b(?:the best|our favorite|our favourite|найкращ\w*|найцікав\w*)\b", title)) and {1,2,3}.issubset(nums):
        return REASON
    return ""

GUIDANCE = ("ЗАБОРОНА ДОБІРОК: не публікуй списки незалежних товарів, історій, рекомендацій, "
            "рейтингів, фото чи мемів; не перетворюй пункт добірки на новину. "
            "Одна самостійна подія; перелік умов, доказів чи фактів однієї події допустимий.")
