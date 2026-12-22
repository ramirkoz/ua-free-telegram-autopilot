"""Source videos that the public Telegram page shows but does not serve.

For larger files t.me answers "Media is too big" for good, so polling the page
never helps. The exact source message is read through the operator's existing
Telegram Analytics session instead. Read-only: public channels already listed as
sources, one named message, no joins, no read marks, nothing is sent. Channels
that forbid saving their content are respected.
"""
from __future__ import annotations

import asyncio
import importlib.util
import re
import time
from typing import Any, Awaitable, Callable

from .secrets_store import load_secrets
from .telegram_session import SESSION_LOCK

MAX_BYTES = 45_000_000  # Bot upload bound, same as telegram.prepare_telegram_media().
PROBE_TIMEOUT_SECONDS = 25
DOWNLOAD_TIMEOUT_SECONDS = 150
_REQUEST_TIMEOUT_SECONDS = 15
_NETWORK_RETRY_SECONDS = 600.0
_ACCOUNT_RETRY_SECONDS = 1800.0
_SETTLED_RETRY_SECONDS = 6 * 3600.0  # Absent or protected content will not change soon.
_CACHE_LIMIT = 512

_REFERENCE = re.compile(r"https://t\.me/([A-Za-z][A-Za-z0-9_]{3,31})/([1-9]\d*)")
_PEERS: dict[str, Any] = {}
_SIZES: dict[str, int] = {}
_RETRY_AT: dict[str, float] = {}  # Message URL, or "" for the whole account.
_AVAILABLE: tuple[float, bool] = (0.0, False)


class SourceVideoError(RuntimeError):
    """Fixed-vocabulary failure; never carries credentials or API payloads."""


class _AccountUnavailable(SourceVideoError):
    pass


def source_video_url(username: str, post_id: int) -> str:
    return f"https://t.me/{username}/{int(post_id)}"


def parse_source_video(url: str) -> tuple[str, int] | None:
    match = _REFERENCE.fullmatch(str(url or "").strip())
    return (match.group(1), int(match.group(2))) if match else None


def available() -> bool:
    """Session configured and decryption accelerated.

    Without cryptg Telethon decrypts about 0.5 MB/s in pure Python and would
    freeze the whole application for minutes, so the feature stays off.
    """
    global _AVAILABLE
    checked, value = _AVAILABLE
    if checked and time.monotonic() - checked < 60:
        return value
    try:
        secrets = load_secrets()
        value = bool(
            int(getattr(secrets, "telegram_api_id", 0) or 0)
            and str(getattr(secrets, "telegram_api_hash", "") or "").strip()
            and str(getattr(secrets, "telegram_user_session", "") or "").strip()
            and importlib.util.find_spec("cryptg") is not None
        )
    except Exception:
        value = False
    _AVAILABLE = (time.monotonic(), value)
    return value


def _new_client() -> Any:
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    secrets = load_secrets()
    return TelegramClient(
        StringSession(str(secrets.telegram_user_session or "")),
        int(secrets.telegram_api_id or 0), str(secrets.telegram_api_hash or "").strip(),
        connection_retries=0, request_retries=1, retry_delay=0, auto_reconnect=False,
        timeout=_REQUEST_TIMEOUT_SECONDS, receive_updates=False, flood_sleep_threshold=0,
    )


async def _video_message(client: Any, username: str, post_id: int) -> Any:
    key = username.casefold()
    peer = _PEERS.get(key)
    if peer is None:
        entity = await client.get_entity(username)
        # Only a public channel/group with this exact name; never a person.
        names = {str(getattr(entity, "username", "") or "").casefold()} | {
            str(getattr(item, "username", "") or "").casefold()
            for item in (getattr(entity, "usernames", None) or [])
        }
        if key not in names or not hasattr(entity, "megagroup"):
            raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_NOT_A_CHANNEL")
        if getattr(entity, "noforwards", False):
            raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_PROTECTED")
        peer = await client.get_input_entity(entity)
        if len(_PEERS) >= _CACHE_LIMIT:
            _PEERS.clear()
        _PEERS[key] = peer
    message = await client.get_messages(peer, ids=post_id)
    if message is not None and not message.video and message.grouped_id:
        # t.me names an album by its first message; the video may be a later one.
        album = await client.get_messages(peer, ids=list(range(post_id, post_id + 10)))
        message = next((
            item for item in album
            if item is not None and item.grouped_id == message.grouped_id and item.video
        ), None)
    if message is None or not message.video:
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_ABSENT")
    if getattr(message, "noforwards", False):
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_PROTECTED")
    return message


def _check_cooldown(url: str) -> None:
    if max(_RETRY_AT.get("", 0.0), _RETRY_AT.get(url, 0.0)) > time.monotonic():
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_COOLDOWN")


def _run(url: str, operation: Callable[[Any, Any], Awaitable[Any]], timeout: float) -> Any:
    if parse_source_video(url) is None:
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_INVALID_REFERENCE")
    if not available():
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_NOT_CONFIGURED")
    _check_cooldown(url)
    if not SESSION_LOCK.acquire(timeout=timeout):
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_BUSY")
    try:
        _check_cooldown(url)  # The request this one waited for may have set a pause.
        return _connected(url, operation, timeout)
    finally:
        SESSION_LOCK.release()


def _connected(url: str, operation: Callable[[Any, Any], Awaitable[Any]], timeout: float) -> Any:
    username, post_id = parse_source_video(url)

    async def session() -> Any:
        client = _new_client()
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise _AccountUnavailable("TELEGRAM_SOURCE_VIDEO_SESSION_REVOKED")
            return await operation(client, await _video_message(client, username, post_id))
        finally:
            await client.disconnect()

    try:
        return asyncio.run(asyncio.wait_for(session(), timeout))
    except Exception as exc:
        flood = int(getattr(exc, "seconds", 0) or 0)
        if len(_RETRY_AT) >= _CACHE_LIMIT:
            account = _RETRY_AT.get("", 0.0)
            _RETRY_AT.clear()
            _RETRY_AT[""] = account
        if flood or isinstance(exc, _AccountUnavailable):
            _RETRY_AT[""] = time.monotonic() + (flood or _ACCOUNT_RETRY_SECONDS)
        else:
            _RETRY_AT[url] = time.monotonic() + (
                _SETTLED_RETRY_SECONDS if isinstance(exc, SourceVideoError) else _NETWORK_RETRY_SECONDS)
        if isinstance(exc, SourceVideoError):
            raise
        _PEERS.pop(username.casefold(), None)
        raise SourceVideoError(f"TELEGRAM_SOURCE_VIDEO_UNAVAILABLE: {type(exc).__name__}") from None


def source_video_size(url: str) -> int:
    """Size in bytes from message metadata; nothing is downloaded."""
    if url in _SIZES:
        return _SIZES[url]

    async def size(_client: Any, message: Any) -> int:
        return int(message.video.size or 0)

    value = _run(url, size, PROBE_TIMEOUT_SECONDS)
    if len(_SIZES) >= _CACHE_LIMIT:
        _SIZES.clear()
    _SIZES[url] = value
    return value


def download_source_video(url: str) -> tuple[bytes, str]:
    """Return the original file of the exact source message."""
    async def download(client: Any, message: Any) -> tuple[bytes, str]:
        if int(message.video.size or 0) > MAX_BYTES:
            raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_TOO_LARGE")
        data = await client.download_media(message, file=bytes)
        if not data or len(data) != int(message.video.size or 0):
            raise ConnectionError("incomplete source video")
        return bytes(data), str(message.video.mime_type or "video/mp4").casefold()

    from .video_recovery_2381 import valid_video_container
    data, mime = _run(url, download, DOWNLOAD_TIMEOUT_SECONDS)
    if not valid_video_container(data, mime):
        raise SourceVideoError("TELEGRAM_SOURCE_VIDEO_CONTAINER_UNVERIFIED")
    return data, mime
