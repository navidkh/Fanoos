"""Render the latest cards into a short report and send it to Telegram and/or email."""

from __future__ import annotations

import html
import logging
import smtplib
from email.message import EmailMessage
from urllib.parse import unquote, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from fanoos.config import Settings
from fanoos.db.models import Asset, Card

log = logging.getLogger(__name__)
LEAN_MARK = {"positive": "▲", "neutral": "■", "negative": "▼"}
ACTION_WORD = {
    "consider_buying": "Consider buying",
    "wait": "Wait",
    "hold": "Hold",
    "consider_adding": "Consider adding",
    "consider_selling": "Consider selling",
}


def latest_cards(session: Session, horizon: str, since_id: int = 0) -> list[tuple[Asset, Card]]:
    rows = session.execute(
        select(Asset, Card).join(Card, Card.asset_id == Asset.id)
        .where(Card.horizon == horizon, Card.id > since_id).order_by(Card.id.desc())
    ).all()
    seen, out = set(), []
    for asset, card in rows:
        if asset.id not in seen:
            seen.add(asset.id)
            out.append((asset, card))
    return sorted(out, key=lambda r: r[0].symbol)


def render_telegram(horizon: str, rows: list[tuple[Asset, Card]], public_url: str = "") -> str:
    title = "1-week" if horizon == "week" else "1-month"
    lines = [f"<b>Fanoos · {title} views</b>"]
    def order(row):
        a = (row[1].body or {}).get("action", "")
        return (["consider_selling", "consider_adding", "consider_buying", "hold", "wait"].index(a)
                if a in ACTION_WORD else 9, row[0].symbol)

    for asset, card in sorted(rows, key=order):
        b = card.body or {}
        mark = LEAN_MARK.get(card.lean, "")
        action = ACTION_WORD.get(b.get("action", ""), card.lean)
        held = " (you own it)" if b.get("held") else ""
        lines.append(f"\n{mark} <b>{html.escape(asset.symbol)}</b>{held}: {action}, {card.confidence} confidence")
        lines.append(html.escape(b.get("action_reason") or b.get("thesis", "")))
    if public_url:
        lines.append(f'\n<a href="{html.escape(public_url)}">Open Fanoos</a>')
    lines.append("\n<i>Decision support only, not financial advice.</i>")
    return "\n".join(lines)


class TelegramError(RuntimeError):
    """Telegram refused the message; the text is Telegram's own explanation."""


def telegram_call(token: str, method: str, payload: dict, client: httpx.Client | None = None) -> dict:
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        resp = client.post(f"https://api.telegram.org/bot{token}/{method}", json=payload)
    finally:
        if own:
            client.close()
    try:
        data = resp.json()
    except ValueError:
        resp.raise_for_status()
        raise
    if not data.get("ok"):
        raise TelegramError(data.get("description") or f"HTTP {resp.status_code}")
    return data


def send_telegram(settings: Settings, text: str, client: httpx.Client | None = None,
                  chat_id: str | int | None = None) -> bool:
    chat = chat_id or settings.telegram_chat_id
    if not (settings.telegram_bot_token and chat):
        return False
    telegram_call(settings.telegram_bot_token, "sendMessage",
                  {"chat_id": chat, "text": text[:4000], "parse_mode": "HTML", "disable_web_page_preview": True},
                  client)
    return True


def send_email(settings: Settings, subject: str, text: str) -> bool:
    if not (settings.smtp_url and settings.report_email_to):
        return False
    u = urlsplit(settings.smtp_url)
    msg = EmailMessage()
    msg["Subject"], msg["To"] = subject, settings.report_email_to
    msg["From"] = unquote(u.username or "fanoos")
    msg.set_content(text)
    port = u.port or (465 if u.scheme == "smtps" else 587)
    smtp_cls = smtplib.SMTP_SSL if u.scheme == "smtps" else smtplib.SMTP
    with smtp_cls(u.hostname, port, timeout=30) as s:
        if u.scheme == "smtp+starttls":
            s.starttls()
        if u.username:
            s.login(unquote(u.username), unquote(u.password or ""))
        s.send_message(msg)
    return True


def notify(session: Session, settings: Settings, horizon: str, since_id: int = 0) -> dict:
    rows = latest_cards(session, horizon, since_id)
    if not rows:
        return {"sent": False, "reason": "no cards"}
    text = render_telegram(horizon, rows, settings.public_url)
    sent = {}
    for name, fn in (("telegram", lambda: send_telegram(settings, text)),
                     ("email", lambda: send_email(settings, f"Fanoos {horizon} views",
                                                  html.unescape(text.replace("<b>", "").replace("</b>", "")
                                                                .replace("<i>", "").replace("</i>", ""))))):
        try:
            sent[name] = fn()
        except Exception as exc:
            log.warning("notify %s failed: %s", name, exc)
            sent[name] = False
    return sent
