"""Answer messages sent to the Fanoos bot, so setup is easy: /start replies with your chat ID."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

from fanoos.config import Settings
from fanoos.report.notify import TelegramError, send_telegram, telegram_call

log = logging.getLogger(__name__)


def _offset_file(settings: Settings) -> Path | None:
    url = settings.database_url
    if url.startswith("sqlite:///") and not url.endswith(":memory:"):
        return Path(url.split("sqlite:///", 1)[1]).parent / "telegram_offset"
    return None


def _read_offset(settings: Settings) -> int:
    f = _offset_file(settings)
    try:
        return int(f.read_text().strip()) if f and f.exists() else 0
    except (OSError, ValueError):
        return 0


def _write_offset(settings: Settings, offset: int) -> None:
    f = _offset_file(settings)
    if f is None:
        return
    try:
        f.write_text(str(offset))
    except OSError as exc:
        log.warning("could not save Telegram offset: %s", exc)


def reply_text(chat_id: int, settings: Settings) -> str:
    if str(chat_id) == str(settings.telegram_chat_id).strip():
        return ("<b>Fanoos is connected.</b>\nAlerts and the weekly and monthly views come to this chat.\n"
                "<i>Decision support only, not financial advice.</i>")
    return (f"<b>Fanoos is almost connected.</b>\nYour chat ID is <code>{chat_id}</code>.\n\n"
            "In CasaOS, open the Fanoos settings, put this number in <b>TELEGRAM_CHAT_ID</b> and save. "
            "Then send /start again to check.")


_offset: int | None = None


def poll_once(settings: Settings, client: httpx.Client | None = None) -> int:
    """Read new messages and answer each chat once per run. Returns how many replies were sent."""
    global _offset
    if not settings.telegram_bot_token:
        return 0
    if _offset is None:
        _offset = _read_offset(settings)
    try:
        data = telegram_call(settings.telegram_bot_token, "getUpdates",
                             {"offset": _offset, "timeout": 0, "allowed_updates": ["message"]}, client)
    except (TelegramError, httpx.HTTPError) as exc:
        log.warning("Telegram getUpdates failed: %s", exc)
        return 0
    chats: set[int] = set()
    for upd in data.get("result", []):
        _offset = max(_offset, int(upd["update_id"]) + 1)
        chat = ((upd.get("message") or {}).get("chat") or {}).get("id")
        if chat is not None:
            chats.add(int(chat))
    sent = 0
    for chat in chats:
        try:
            send_telegram(settings, reply_text(chat, settings), client, chat_id=chat)
            sent += 1
        except (TelegramError, httpx.HTTPError) as exc:
            log.warning("Telegram reply to %s failed: %s", chat, exc)
    if data.get("result"):
        _write_offset(settings, _offset)
    return sent
