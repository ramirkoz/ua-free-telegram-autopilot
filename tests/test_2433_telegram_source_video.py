"""2.4.33: videos that t.me withholds ("Media is too big") come from the exact source message."""
import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest

from telegram_autopilot import telegram, telegram_source_video as source_video
from telegram_autopilot.telegram_source_video import MAX_BYTES, SourceVideoError
from telegram_autopilot.telegram_session import SESSION_LOCK
from telegram_autopilot.v2 import feedback, strict_ingest
from telegram_autopilot.v2.domain import BlockedBy, Decision, Stage
from telegram_autopilot.v2.media_pipeline import build_media_bundle, processing_media_gate, source_message_video_gate
from telegram_autopilot.v2.storage import V2Store

URL = "https://t.me/informzp1/93392"
REFERENCE = "video|" + URL
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64
TEXT = "У Запоріжжі планують встановити нову систему оповіщення про повітряну небезпеку, зараз місто користується аналоговою."
# Markup of the live page, 2026-12-22: a poster, a duration and no <video src>.
TOO_BIG = (
    '<div class="tgme_widget_message" data-post="informzp1/93392">'
    '<a class="tgme_widget_message_video_player not_supported js-message_video_player" href="https://t.me/informzp1/93392">'
    '<i class="tgme_widget_message_video_thumb" style="background-image:url(\'https://cdn4.telesco.pe/file/poster.jpg\')"></i>'
    '<div class="message_media_not_supported_wrap"><div class="message_media_not_supported">'
    '<div class="message_media_not_supported_label">Media is too big</div></div></div></a>'
    '<div class="tgme_widget_message_text js-message_text">' + TEXT + '</div>'
    '<time datetime="2026-12-22T08:10:00+00:00"></time></div>'
)


def video(size=len(MP4), group=None, message_id=93392, noforwards=False, mime="video/mp4"):
    return SimpleNamespace(id=message_id, grouped_id=group, noforwards=noforwards,
                           video=SimpleNamespace(size=size, mime_type=mime))


def photo(group, message_id):
    return SimpleNamespace(id=message_id, grouped_id=group, noforwards=False, video=None)


class FakeTelegram:
    def __init__(self, messages, *, payload=MP4, authorized=True, entity=None, error=None):
        self.messages = {m.id: m for m in messages}
        self.payload, self.authorized, self.error = payload, authorized, error
        self.entity = entity or SimpleNamespace(username="informzp1", usernames=None, megagroup=False, noforwards=False)
        self.connects = self.downloads = self.disconnects = 0

    async def connect(self):
        self.connects += 1
        if self.error:
            raise self.error

    async def disconnect(self):
        self.disconnects += 1

    async def is_user_authorized(self):
        return self.authorized

    async def get_entity(self, _name):
        return self.entity

    async def get_input_entity(self, _entity):
        return "peer"

    async def get_messages(self, _peer, ids):
        return [self.messages.get(i) for i in ids] if isinstance(ids, list) else self.messages.get(ids)

    async def download_media(self, _message, file):
        assert file is bytes
        self.downloads += 1
        return self.payload


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for cache in (source_video._PEERS, source_video._SIZES, source_video._RETRY_AT,
                  strict_ingest._EXACT_VIDEO_NEGATIVE_UNTIL):
        cache.clear()
    monkeypatch.setattr(source_video, "available", lambda: True)


def connect(monkeypatch, *messages, **options):
    fake = FakeTelegram(messages, **options)
    monkeypatch.setattr(source_video, "_new_client", lambda: fake)
    return fake


def collect(monkeypatch, html=TOO_BIG, embed=TOO_BIG):
    def fetch(url, **_kwargs):
        body = embed if "embed=1" in url else html
        if isinstance(body, Exception):
            raise body
        return SimpleNamespace(body=body.encode("utf-8"))
    monkeypatch.setattr(strict_ingest.collector, "_source_fetch", fetch)
    items = strict_ingest.collect_telegram_strict(SimpleNamespace(kind="telegram", url="https://t.me/informzp1"))
    assert len(items) == 1
    return items[0], json.loads(items[0].article_layout_json)["telegram"]


# --- collecting -------------------------------------------------------------

def test_too_big_video_gets_a_stable_reference_without_any_api_call(monkeypatch):
    fake = connect(monkeypatch, video())
    first, tg = collect(monkeypatch)
    again, tg_again = collect(monkeypatch)  # served from the negative page cache
    assert list(first.media_urls) == list(again.media_urls) == [REFERENCE]
    assert tg["video_recovery"] == tg_again["video_recovery"] == "telegram_api_video"
    assert fake.connects == 0


def test_without_a_session_the_old_wait_is_unchanged(monkeypatch):
    monkeypatch.setattr(source_video, "available", lambda: False)
    item, tg = collect(monkeypatch)
    assert (list(item.media_urls), tg["video_recovery"]) == ([], "poster_fallback")


def test_unconfirmed_page_never_creates_a_reference(monkeypatch):
    item, tg = collect(monkeypatch, embed=TimeoutError("page unavailable"))
    assert (list(item.media_urls), tg["video_recovery"]) == ([], "poster_fallback")


def test_public_mp4_still_wins(monkeypatch):
    direct = TOO_BIG.replace('<div class="message_media_not_supported_wrap">',
                             '<video src="https://cdn4.telesco.pe/file/clip.mp4"></video><div>')
    item, tg = collect(monkeypatch, html=direct)
    assert list(item.media_urls) == ["video|https://cdn4.telesco.pe/file/clip.mp4"]
    assert tg["video_recovery"] == "direct_video"


# --- size check before AI ---------------------------------------------------

def article(media=REFERENCE):
    layout = {"source_kind": "telegram", "telegram": {
        "media_filter_version": 7, "video_recovery": "telegram_api_video", "video_attachment_seen": True}}
    return {"media_json": json.dumps([media]), "article_layout_json": json.dumps(layout)}


def test_size_is_asked_once_and_nothing_is_downloaded(monkeypatch):
    fake = connect(monkeypatch, video(size=MAX_BYTES))
    assert source_message_video_gate(article()) == source_message_video_gate(article()) == (True, "OK")
    assert (fake.connects, fake.disconnects, fake.downloads) == (1, 1, 0)


def test_oversized_video_is_a_final_answer(monkeypatch):
    connect(monkeypatch, video(size=MAX_BYTES + 1))
    assert source_message_video_gate(article()) == (False, "TELEGRAM_SOURCE_VIDEO_TOO_LARGE")


def test_ordinary_media_never_touches_the_api(monkeypatch):
    fake = connect(monkeypatch)
    assert source_message_video_gate(article("video|https://cdn4.telesco.pe/file/clip.mp4")) == (True, "OK")
    assert fake.connects == 0


class FloodWaitError(Exception):
    seconds = 300


@pytest.mark.parametrize("options", [{"error": FloodWaitError()}, {"authorized": False}])
def test_account_limits_pause_every_request(monkeypatch, options):
    fake = connect(monkeypatch, video(), **options)
    assert source_message_video_gate(article()) == (False, "TELEGRAM_VIDEO_PENDING")
    assert source_message_video_gate(article("video|https://t.me/info_zp/180043"))[1] == "TELEGRAM_VIDEO_PENDING"
    assert (fake.connects, fake.disconnects) == (1, 1)


# --- one connection per session ---------------------------------------------
# Telegram cancels a session used over two parallel connections (AUTH_KEY_DUPLICATED).

def in_parallel(*calls):
    threads = [threading.Thread(target=call) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert not any(thread.is_alive() for thread in threads)


def test_videos_and_analytics_never_connect_in_parallel(monkeypatch):
    is_open, peaks = [], []

    async def enter():
        is_open.append(1)
        peaks.append(len(is_open))
        await asyncio.sleep(0.05)

    async def leave():
        is_open.pop()

    fake = connect(monkeypatch, video(), video(message_id=93393))
    fake.connect, fake.disconnect = enter, leave

    async def analytics(**_kwargs):
        await enter()
        await leave()
        return [], {}

    monkeypatch.setattr(feedback, "_fetch_snapshots_async", analytics)
    in_parallel(
        lambda: source_video.source_video_size(URL),
        lambda: source_video.source_video_size("https://t.me/informzp1/93393"),
        lambda: source_video.download_source_video(URL),
        feedback._run_fetch, feedback._run_fetch,
    )
    assert peaks == [1] * 5 and not is_open and not SESSION_LOCK.locked()


def test_analytics_login_holds_the_session_until_it_disconnects(monkeypatch):
    seen = []

    class Client:
        session = SimpleNamespace(save=lambda: "SESSION")

        def __init__(self, *_args, **_kwargs):
            pass

        def __getattr__(self, name):
            return lambda *_a, **_k: seen.append((name, SESSION_LOCK.locked())) or True

    monkeypatch.setattr("telethon.sync.TelegramClient", Client)
    monkeypatch.setattr(feedback, "display_user", lambda _me: "operator")
    assert feedback.authorize_telegram_analytics(
        api_id=1, api_hash="h", phone="+1", code_callback=str, password_callback=str) == ("SESSION", "operator")
    assert {"connect", "disconnect"} <= {name for name, _ in seen} and all(held for _, held in seen)
    assert not SESSION_LOCK.locked()


def test_a_waiting_request_obeys_a_pause_set_meanwhile(monkeypatch):
    fake = connect(monkeypatch, video(), error=FloodWaitError())
    codes = []

    def ask(url):
        with pytest.raises(SourceVideoError) as failure:
            source_video.source_video_size(url)
        codes.append(str(failure.value))

    SESSION_LOCK.acquire()
    try:
        threads = [threading.Thread(target=ask, args=(f"https://t.me/informzp1/{n}",)) for n in (1, 2)]
        for thread in threads:
            thread.start()
        time.sleep(0.1)  # both passed the first check and wait for the connection
    finally:
        SESSION_LOCK.release()
    for thread in threads:
        thread.join(10)
    assert fake.connects == 1
    assert sorted(codes) == ["TELEGRAM_SOURCE_VIDEO_COOLDOWN", "TELEGRAM_SOURCE_VIDEO_UNAVAILABLE: FloodWaitError"]


def test_a_busy_session_only_postpones_the_post(monkeypatch):
    fake = connect(monkeypatch, video())
    monkeypatch.setattr(source_video, "PROBE_TIMEOUT_SECONDS", 0.05)
    with SESSION_LOCK:
        assert source_message_video_gate(article()) == (False, "TELEGRAM_VIDEO_PENDING")
    assert (fake.connects, source_video._RETRY_AT) == (0, {})
    monkeypatch.setattr(source_video, "PROBE_TIMEOUT_SECONDS", 5)
    assert source_message_video_gate(article()) == (True, "OK")


# --- ownership and permissions ----------------------------------------------

def test_album_uses_only_its_own_video(monkeypatch):
    connect(monkeypatch, photo("a", 93392), video(size=1, group="b", message_id=93393),
            video(size=7, group="a", message_id=93394))
    assert source_video.source_video_size(URL) == 7


@pytest.mark.parametrize("messages,entity", [
    ([photo(None, 93392), video(message_id=93393)], None),                       # neighbour post
    ([], None),                                                                  # deleted post
    ([video(noforwards=True)], None),                                            # protected message
    ([video()], SimpleNamespace(username="informzp1", usernames=None, megagroup=False, noforwards=True)),
    ([video()], SimpleNamespace(username="someone_else", usernames=None, megagroup=False, noforwards=False)),
    ([video()], SimpleNamespace(username="informzp1", usernames=None, noforwards=False)),  # a person
])
def test_foreign_protected_or_missing_video_is_refused(monkeypatch, messages, entity):
    fake = connect(monkeypatch, *messages, entity=entity)
    for _ in range(2):
        with pytest.raises(SourceVideoError):
            source_video.download_source_video(URL)
    assert (fake.downloads, fake.connects) == (0, 1)  # settled: not asked again


@pytest.mark.parametrize("url", ["https://t.me/s/informzp1/1", URL + "?single", "http://t.me/informzp1/1",
                                 "https://t.me.evil.test/informzp1/1", "https://t.me/c/123/4", "https://t.me/informzp1/0"])
def test_only_exact_public_posts_are_references(url):
    assert source_video.parse_source_video(url) is None


# --- delivery ---------------------------------------------------------------

def test_delivery_uses_the_original_file(monkeypatch):
    fake = connect(monkeypatch, video())
    monkeypatch.setattr(telegram, "fetch_url", lambda *a, **k: pytest.fail("HTTP must not be used"))
    prepared, failures = telegram.prepare_telegram_media_list([REFERENCE])
    assert not failures and prepared[0].data == MP4
    assert (prepared[0].kind, prepared[0].mime_type, fake.downloads) == ("video", "video/mp4", 1)
    assert prepared[0].filename.endswith(".mp4")


@pytest.mark.parametrize("options,message", [
    ({"payload": MP4[:-5]}, video()),                                   # cut transfer
    ({"payload": b"<html>" + b"x" * 90}, video(size=96)),               # not a video file
    ({}, video(size=MAX_BYTES + 1)),
])
def test_bad_file_blocks_delivery_and_is_not_hammered(monkeypatch, options, message):
    fake = connect(monkeypatch, message, **options)
    for _ in range(2):  # the publisher retries failed source media at once
        prepared, failures = telegram.prepare_telegram_media_list([REFERENCE])
        assert not prepared and len(failures) == 1
    assert fake.connects == (2 if options.get("payload", b"").startswith(b"<html>") else 1)


def test_publish_guard_accepts_the_reference_for_a_withheld_video(monkeypatch):
    from telegram_autopilot.v2 import telegram_media_publish_guard as guard, telegram_post_preflight as preflight
    monkeypatch.setattr(preflight.collector, "_source_fetch", lambda *a, **k: SimpleNamespace(body=TOO_BIG.encode()))
    row, bundle = article(), build_media_bundle(article())
    publisher = SimpleNamespace(store=SimpleNamespace(
        publication_backoff=lambda *a, **k: pytest.fail("must not be withheld")))
    assert guard.enforce_source_media_parity(publisher, SimpleNamespace(id=3), 1, row, bundle, URL) == (row, bundle)


# --- queue ------------------------------------------------------------------

def store_with_channel(tmp_path):
    store = V2Store(tmp_path / "v2.sqlite3")
    with store.connect() as con:
        con.execute("INSERT INTO channels(id,name,telegram_chat_id,channel_mode,created_at,updated_at) VALUES(3,'Г','@g','monitoring','now','now')")
        con.execute("INSERT INTO sources(id,channel_id,kind,name,url) VALUES(1,3,'telegram','INFORM','https://t.me/informzp1')")
        con.execute("INSERT INTO channel_policies(channel_id,media_policy,updated_at) VALUES(3,'preferred','now')")
    return store


def insert(store, item):
    return store.insert_collected(channel_id=3, source_id=1, external_id=item.external_id, title=item.title,
                                  source_url=item.url, raw_text=item.raw_text, source_published_at=item.published_at,
                                  media_json=json.dumps(list(item.media_urls)), article_layout_json=item.article_layout_json)


def test_a_waiting_post_is_released_by_the_next_poll(tmp_path, monkeypatch):
    store = store_with_channel(tmp_path)
    monkeypatch.setattr(source_video, "available", lambda: False)
    aid = insert(store, collect(monkeypatch)[0])
    channel = store.get_channel(3)
    assert processing_media_gate(channel, store.get_article(aid)) == (False, "TELEGRAM_VIDEO_PENDING")
    job = store.claim_job(channel_id=3)
    store.defer_job(int(job["id"]), blocked_by=BlockedBy.MEDIA, error_code="TELEGRAM_VIDEO_PENDING", detail="wait", retry_seconds=3600)

    monkeypatch.setattr(source_video, "available", lambda: True)
    assert insert(store, collect(monkeypatch)[0]) == aid
    row = store.get_article(aid)
    assert (row["blocked_by"], row["last_error_code"]) == ("NONE", "")
    assert processing_media_gate(channel, row) == (True, "OK")
    assert store.claim_job(channel_id=3) is not None


@pytest.mark.parametrize("size,stage,seen_by_ai", [(MAX_BYTES, None, 1), (MAX_BYTES + 1, "ARCHIVED", 0)])
def test_worker_spends_no_ai_on_an_undeliverable_video(tmp_path, monkeypatch, size, stage, seen_by_ai):
    from telegram_autopilot.v2 import editorial_owner_2368
    from telegram_autopilot.v2.runtime import ChannelRuntimeState, RuntimeEngine
    connect(monkeypatch, video(size=size))
    store = store_with_channel(tmp_path)
    aid = insert(store, collect(monkeypatch)[0])
    store.update_article(aid, stage=str(Stage.DEDUPED))
    engine = RuntimeEngine(store)
    processed = []
    engine.editorial = SimpleNamespace(process_article=lambda article_id, heartbeat: (
        processed.append(article_id), SimpleNamespace(decision=Decision.PUBLISH))[1])
    monkeypatch.setattr(editorial_owner_2368, "source_reason", lambda *a: "")
    state = ChannelRuntimeState(channel_id=3)
    assert engine._process_one(3, "worker", state) is True
    row = store.get_article(aid)
    assert len(processed) == seen_by_ai
    if stage:
        assert (row["stage"], row["decision"]) == (stage, "REJECT")
        assert "TELEGRAM_SOURCE_VIDEO_TOO_LARGE" in row["reject_reason"]
        assert store.claim_job(channel_id=3) is None


def test_feature_needs_a_session_and_fast_decryption(monkeypatch):
    monkeypatch.undo()
    secrets = SimpleNamespace(telegram_api_id=1, telegram_api_hash="h", telegram_user_session="s")
    monkeypatch.setattr(source_video, "load_secrets", lambda: secrets)
    for spec, session, expected in ((object(), "s", True), (None, "s", False), (object(), "", False)):
        secrets.telegram_user_session = session
        monkeypatch.setattr(source_video, "_AVAILABLE", (0.0, False))
        monkeypatch.setattr(source_video.importlib.util, "find_spec", lambda name, spec=spec: spec)
        assert source_video.available() is expected
