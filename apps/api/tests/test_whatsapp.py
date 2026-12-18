import pytest

from app.core.config import get_settings
from app.core.errors import AppError
from app.domains.whatsapp import evolution
from tests.conftest import mcp_call


@pytest.fixture()
def sent(monkeypatch):
    s = get_settings()
    for k, v in (("evolution_url", "https://evo.test"), ("evolution_api_key", "k"), ("evolution_instance", "i"),
                 ("whatsapp_per_minute", 3)):
        monkeypatch.setattr(s, k, v)
    calls = []

    def fake(method, path, body=None, **kwargs):
        calls.append((path, body))
        if path == "instance/connectionState":
            return {"instance": {"state": "open"}}
        if path == "chat/findChats":
            return [{"remoteJid": "5511999998888@s.whatsapp.net", "pushName": "João"}]
        if path == "chat/findContacts":
            return []
        if path == "chat/findMessages":
            return {"messages": {"records": [{"key": {"fromMe": False}, "pushName": "João",
                                              "message": {"conversation": "oi"}, "messageTimestamp": 1}]}}
        return {"key": {"id": "MSG1"}}

    monkeypatch.setattr(evolution, "call", fake)
    return calls


def test_find_read_and_send(client, sent):
    assert mcp_call(client, "whatsapp_status", expect_ok=True)["data"]["connected"]
    chats = mcp_call(client, "whatsapp_find_chats", {"q": "joão"}, expect_ok=True)["data"]["chats"]
    msgs = mcp_call(client, "whatsapp_read_messages", {"chat": chats[0]["chat"]}, expect_ok=True)["data"]["messages"]
    assert msgs[0]["text"] == "oi"
    mcp_call(client, "whatsapp_send_text", {"to": "+55 11 99999-8888", "message": "atraso 10 min"}, expect_ok=True)
    assert sent[-1] == ("message/sendText", {"number": "5511999998888", "text": "atraso 10 min"})
    batch = mcp_call(client, "get_operation_log", expect_ok=True)["data"]["batches"][0]
    assert batch["actor"] == "claude" and batch["changes"][0]["action"] == "send"


def test_dry_run_limit_and_bad_input(client, sent):
    args = {"to": "5511999998888", "message": "x"}
    mcp_call(client, "whatsapp_send_text", {**args, "dry_run": True}, expect_ok=True)
    assert not sent
    for _ in range(3):
        mcp_call(client, "whatsapp_send_text", args, expect_ok=True)
    env = mcp_call(client, "whatsapp_send_text", args, expect_ok=False)
    assert env["error"]["code"] == "WHATSAPP_RATE_LIMIT" and len(sent) == 3
    mcp_call(client, "whatsapp_send_text", {"to": "João", "message": "x"}, expect_ok=False)
    for url in ("http://site.com/a.mp4", "https://127.0.0.1/a.mp4", "https://localhost/a"):
        mcp_call(client, "whatsapp_send_media", {"to": "5511999998888", "url": url}, expect_ok=False)


def test_qrcode_for_pairing(client, sent, monkeypatch):
    answers = [
        {"base64": "data:image/png;base64,iVBORw0KGgo=", "pairingCode": None, "count": 1},
        {"base64": "iVBORw0KGgo=", "count": 1},                       # bare base64 gets the data-URL prefix
        {"base64": "x\" onerror=\"alert(1)", "count": 1},             # anything that is not base64 is dropped
        {"instance": {"instanceName": "i", "state": "open"}},        # already linked
    ]
    monkeypatch.setattr(evolution, "call", lambda method, path, *a, **k: answers.pop(0))
    first = client.get("/whatsapp/qrcode")
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert first.json()["data"]["qr"] == "data:image/png;base64,iVBORw0KGgo="
    assert client.get("/whatsapp/qrcode").json()["data"]["qr"] == "data:image/png;base64,iVBORw0KGgo="
    assert client.get("/whatsapp/qrcode").json()["data"]["qr"] is None
    assert client.get("/whatsapp/qrcode").json()["data"] == {"connected": True, "qr": None, "pairing_code": None}


def test_pairing_is_not_an_mcp_tool():
    """Linking a device gives full access to the account, so only the signed-in owner may do it, in the app."""
    import asyncio

    from app.mcp.server import build_mcp

    names = {t.name for t in asyncio.run(build_mcp().list_tools())}
    assert "whatsapp_status" in names
    assert not [n for n in names if "qr" in n or "pair" in n or "connect" in n]


def test_upload_then_send(client, sent):
    r = client.post("/whatsapp/files?name=aula.mp4", content=b"abc", headers={"Content-Type": "video/mp4"})
    file_id = r.json()["data"]["file_id"]
    assert mcp_call(client, "whatsapp_list_files", expect_ok=True)["data"]["files"][0]["name"] == "aula.mp4"
    mcp_call(client, "whatsapp_send_media", {"to": "5511999998888", "file_id": file_id}, expect_ok=True)
    path, body = sent[-1]
    assert path == "message/sendMedia" and body["mediatype"] == "video" and body["media"] == "YWJj"
    assert client.delete(f"/whatsapp/files/{file_id}").status_code == 200


def test_failed_send_is_logged_and_not_counted(client, sent, monkeypatch):
    def refuse(method, path, *a, **k):
        if path == "instance/connectionState":
            return {"instance": {"state": "open"}}
        raise AppError("WHATSAPP_REFUSED", "nope")

    monkeypatch.setattr(evolution, "call", refuse)
    mcp_call(client, "whatsapp_send_text", {"to": "5511999998888", "message": "x"}, expect_ok=False)
    batch = client.get("/operations").json()["data"]["batches"][0]
    assert batch["result"] == "rejected"
    assert client.get("/whatsapp/status").status_code == 200
    from app.domains.whatsapp import service

    assert service._sent_since(1, service.timedelta(days=1)) == 0
    assert client.get("/whatsapp/files").status_code == 200
    client.cookies.clear()
    assert client.get("/whatsapp/status").status_code == 401


def test_phone_without_country_code_is_refused(client, sent):
    env = mcp_call(client, "whatsapp_send_text", {"to": "11999998888", "message": "x"}, expect_ok=False)
    assert env["error"]["code"] == "VALIDATION" and not sent
    mcp_call(client, "whatsapp_send_text", {"to": "+1 415 555 2671", "message": "x"}, expect_ok=True)


def test_group_uses_its_subject_and_search_ignores_accents(client, sent, monkeypatch):
    def fake(method, path, body=None, *, timeout=30, params=None):
        if path == "group/fetchAllGroups":
            return [{"id": "1-2@g.us", "subject": "Família"}]
        if path == "chat/findChats":
            return [{"remoteJid": "1-2@g.us", "pushName": "Maria"}]
        return []

    monkeypatch.setattr(evolution, "call", fake)
    env = mcp_call(client, "whatsapp_find_chats", {"q": "familia"}, expect_ok=True)
    assert env["data"]["chats"] == [{"chat": "1-2@g.us", "name": "Família", "group": True}]


def test_gateway_error_is_reported_as_unknown(sent, monkeypatch):
    import httpx

    monkeypatch.undo()
    s = get_settings()
    for k, v in (("evolution_url", "https://evo.test"), ("evolution_api_key", "k"), ("evolution_instance", "i")):
        monkeypatch.setattr(s, k, v)
    transport = httpx.MockTransport(lambda request: httpx.Response(504))
    monkeypatch.setattr(evolution, "_client", lambda timeout: httpx.Client(base_url="https://evo.test", transport=transport))
    with pytest.raises(AppError) as err:
        evolution.call("POST", "message/sendText", {})
    assert err.value.code == "WHATSAPP_UNKNOWN"
