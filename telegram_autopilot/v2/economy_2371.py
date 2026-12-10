"""Owner cost reset: compact copy prompts, unchanged validation and media policy."""
from .domain import ChannelMode
from .editorial_owner_2368 import role


def applies(channel):
    return role(channel) in ("science", "creative", "regional")


def copy_prompt(channel, *, source_name, title, source, minimum, maximum, hard,
                angle="", draft=None, repair_focus="", evidence=(), policy_context=()):
    from .editorial_core_24 import writer_prompt
    return writer_prompt(channel, role(channel), source_name=source_name, title=title,
                         source=source, hard=hard, angle=angle, draft=draft,
                         repair_focus=repair_focus, evidence=evidence,
                         policy_context=policy_context)


def _field(article, key):
    try: return str(article[key] or "")
    except (KeyError, IndexError, TypeError): return ""


def _source_key(channel, article):
    import hashlib, json
    parts = ["24-stage1", str(channel.id), repr(channel.policy), _field(article, "title"),
             _field(article, "raw_text"), _field(article, "canonical_source_url")]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def selection_marker(channel, article, hook):
    return " | HOOK_2371: " + _source_key(channel, article) + " " + str(hook)[:500]


def selected_hook(channel, article):
    # Only a validated selection for the same source and current policy.
    # Older/manual rows and changed source/policy retain full reader review.
    prefix, sep, tail = _field(article, "status_detail").partition(" | HOOK_2371: ")
    digest, space, hook = tail.partition(" ")
    if sep and space and prefix.startswith("VIRALITY_2369_PASS: ") and digest == _source_key(channel, article):
        return hook[:500].strip()
    return ""
