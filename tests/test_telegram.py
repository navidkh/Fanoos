import json

import httpx
from test_api import client_for  # noqa: F401  (fixture)

from fanoos.config import Settings
from fanoos.report import telegram_bot


def make(tmp_path, chat_id=""):
    return Settings(_env_file=None, telegram_bot_token="T", telegram_chat_id=chat_id,
                    database_url=f"sqlite:///{tmp_path}/fanoos.db")


def tg_transport(sent: list, updates: list):
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content or b"{}")
        if req.url.path.endswith("/getUpdates"):
            fresh = [u for u in updates if u["update_id"] >= body.get("offset", 0)]
            return httpx.Response(200, json={"ok": True, "result": fresh})
        if req.url.path.endswith("/sendMessage"):
            if str(body["chat_id"]) == "19625839":
                return httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"})
            sent.append(body)
            return httpx.Response(200, json={"ok": True, "result": {}})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_start_replies_with_chat_id_once(tmp_path, monkeypatch):
    monkeypatch.setattr(telegram_bot, "_offset", None)
    sent: list = []
    updates = [{"update_id": 10, "message": {"chat": {"id": 555}, "text": "/start"}}]
    settings = make(tmp_path)
    with httpx.Client(transport=tg_transport(sent, updates)) as c:
        assert telegram_bot.poll_once(settings, c) == 1
        assert telegram_bot.poll_once(settings, c) == 0  # same update is not answered twice
    assert sent[0]["chat_id"] == 555 and "555" in sent[0]["text"] and "TELEGRAM_CHAT_ID" in sent[0]["text"]
    assert (tmp_path / "telegram_offset").read_text() == "11"  # survives a restart

    monkeypatch.setattr(telegram_bot, "_offset", None)
    sent.clear()
    updates.append({"update_id": 11, "message": {"chat": {"id": 555}, "text": "/start"}})
    with httpx.Client(transport=tg_transport(sent, updates)) as c:
        assert telegram_bot.poll_once(make(tmp_path, "555"), c) == 1
    assert "is connected" in sent[0]["text"]


def test_test_message_explains_wrong_chat_id(client_for, settings, monkeypatch):  # noqa: F811
    settings.telegram_bot_token, settings.telegram_chat_id = "T", "19625839"
    from fanoos.report import notify

    real = notify.telegram_call
    monkeypatch.setattr("fanoos.report.notify.telegram_call", lambda token, method, payload, client=None: real(
        token, method, payload, httpx.Client(transport=tg_transport([], []))))
    r = client_for(False).post("/api/telegram/test")
    assert r.status_code == 400 and "chat not found" in r.json()["detail"] and "/start" in r.json()["detail"]
