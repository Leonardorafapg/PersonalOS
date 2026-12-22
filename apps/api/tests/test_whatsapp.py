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


def _ticket_path(client, filename="relatorio.pdf"):
    d = mcp_call(client, "whatsapp_prepare_upload", {"filename": filename}, expect_ok=True)["data"]
    assert d["method"] == "POST" and d["expires_in_seconds"] == 600 and d["max_mb"] == 100
    assert d["upload_url"] in d["curl"]
    return "/whatsapp/upload?" + d["upload_url"].split("?", 1)[1]


def test_upload_link_then_send_file_from_the_computer(client, sent):
    path = _ticket_path(client)
    client.cookies.clear()  # the link itself is the credential: no session needed
    r = client.post(path, content=b"%PDF-1.4 teste", headers={"Content-Type": "application/pdf"})
    assert r.status_code == 200, r.text
    file_id = r.json()["data"]["file_id"]
    files = mcp_call(client, "whatsapp_list_files", expect_ok=True)["data"]["files"]
    assert files[0]["file_id"] == file_id and files[0]["name"] == "relatorio.pdf"
    mcp_call(client, "whatsapp_send_media", {"to": "5511999998888", "file_id": file_id, "caption": "segue"},
             expect_ok=True)
    p, body = sent[-1]
    assert p == "message/sendMedia" and body["mediatype"] == "document" and body["mimetype"] == "application/pdf"
    assert body["fileName"] == "relatorio.pdf" and body["caption"] == "segue"


def test_upload_link_refuses_bad_expired_and_foreign_tokens(client, sent, monkeypatch):
    from app.core.security import create_short_token

    good = _ticket_path(client)
    client.cookies.clear()
    bad = good[:-3] + ("aaa" if not good.endswith("aaa") else "bbb")
    assert client.post(bad, content=b"x").status_code == 401
    assert client.post("/whatsapp/upload?t=lixo", content=b"x").status_code == 401
    expired = create_short_token("wa_upload", -5, sub="1", name="a.pdf")
    assert client.post(f"/whatsapp/upload?t={expired}", content=b"x").status_code == 401
    other = create_short_token("oauth_code", 600, sub="1", name="a.pdf")  # another kind of signed blob
    assert client.post(f"/whatsapp/upload?t={other}", content=b"x").status_code == 401
    assert client.get("/whatsapp/files").status_code == 401  # and it opens nothing else


def test_upload_link_enforces_size_and_checks_token_first(client, sent, monkeypatch):
    from app.domains.whatsapp import service

    path = _ticket_path(client, "video.mp4")
    client.cookies.clear()
    monkeypatch.setattr(service, "max_file_bytes", lambda: 4)
    assert client.post(path, content=b"12345", headers={"Content-Type": "video/mp4"}).status_code == 413
    assert client.post("/whatsapp/upload?t=lixo", content=b"12345").status_code == 401  # never read the body
    assert client.post(path, content=b"1234", headers={"Content-Type": "video/mp4"}).status_code == 200


def test_upload_limit_is_configurable_and_capped(monkeypatch):
    from app.domains.whatsapp import service

    s = get_settings()
    assert service.max_file_bytes() == 100 * 1024 * 1024  # default, up from the old 32 MB
    monkeypatch.setattr(s, "whatsapp_max_file_mb", 500)
    assert service.max_file_bytes() == 500 * 1024 * 1024
    monkeypatch.setattr(s, "whatsapp_max_file_mb", 999999)
    assert service.max_file_bytes() == 2048 * 1024 * 1024  # never past WhatsApp's own document limit
    monkeypatch.setattr(s, "whatsapp_max_file_mb", 0)
    assert service.max_file_bytes() == 1024 * 1024


def test_stored_files_share_a_total_cap(client, monkeypatch):
    from app.domains.whatsapp import service

    monkeypatch.setattr(service, "MAX_STORED_BYTES", 10)
    r = client.post("/whatsapp/files?name=a.pdf", content=b"123456", headers={"Content-Type": "application/pdf"})
    assert r.status_code == 200, r.text
    r = client.post("/whatsapp/files?name=b.pdf", content=b"123456", headers={"Content-Type": "application/pdf"})
    assert r.status_code == 422 and "in total" in r.text
    assert client.get("/whatsapp/status").json()["data"]["max_file_mb"] == 100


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


def _fake_attachments(monkeypatch, content=b"%PDF-1.4 cronograma"):
    import base64

    s = get_settings()
    for k, v in (("evolution_url", "https://evo.test"), ("evolution_api_key", "k"), ("evolution_instance", "i")):
        monkeypatch.setattr(s, k, v)
    doc = {"key": {"id": "DOC1", "fromMe": False, "remoteJid": "5598984442227@s.whatsapp.net"},
           "pushName": "Mariana", "messageTimestamp": 2,
           "message": {"documentMessage": {"fileName": "cronograma.pdf", "mimetype": "application/pdf",
                                           "fileLength": str(len(content))}}}
    txt = {"key": {"id": "TXT1", "fromMe": True}, "messageTimestamp": 1, "message": {"conversation": "oi"}}
    calls = []

    def fake(method, path, body=None, **kwargs):
        calls.append((path, body))
        if path == "chat/findMessages":
            wanted = ((body or {}).get("where") or {}).get("key", {}).get("id")
            rows = [m for m in (doc, txt) if not wanted or m["key"]["id"] == wanted]
            return {"messages": {"records": rows}}
        if path == "chat/getBase64FromMediaMessage":
            return {"base64": base64.b64encode(content).decode(), "mimetype": "application/pdf",
                    "fileName": "cronograma.pdf"}
        return {}

    monkeypatch.setattr(evolution, "call", fake)
    return calls


def test_read_shows_attachments_and_media_only_filter(client, monkeypatch):
    _fake_attachments(monkeypatch)
    chat = "5598984442227@s.whatsapp.net"
    msgs = mcp_call(client, "whatsapp_read_messages", {"chat": chat}, expect_ok=True)["data"]["messages"]
    by_id = {m["message_id"]: m for m in msgs}
    assert by_id["TXT1"]["type"] == "text" and "file_name" not in by_id["TXT1"]
    assert by_id["DOC1"]["file_name"] == "cronograma.pdf" and by_id["DOC1"]["size"] == 19
    only = mcp_call(client, "whatsapp_read_messages", {"chat": chat, "media_only": True}, expect_ok=True)
    assert [m["message_id"] for m in only["data"]["messages"]] == ["DOC1"]


def test_download_attachment_through_a_short_lived_link(client, monkeypatch):
    content = b"%PDF-1.4 cronograma"
    calls = _fake_attachments(monkeypatch, content)
    chat = "5598984442227@s.whatsapp.net"
    d = mcp_call(client, "whatsapp_download_media", {"chat": chat, "message_id": "DOC1"}, expect_ok=True)["data"]
    assert d["name"] == "cronograma.pdf" and d["size"] == len(content) and d["download_url"] in d["curl"]
    assert ("chat/getBase64FromMediaMessage",
            {"message": {"key": {"id": "DOC1", "fromMe": False, "remoteJid": chat}}, "convertToMp4": False}) in calls
    assert not [c for c in calls if c[0].startswith("message/send")]  # nothing is sent to anyone
    client.cookies.clear()  # the signed link is the credential, no login needed
    r = client.get("/whatsapp/download?" + d["download_url"].split("?", 1)[1])
    assert r.status_code == 200 and r.content == content
    assert r.headers["content-type"] == "application/pdf" and "cronograma.pdf" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"


def test_download_refuses_text_messages_unknown_ids_bad_links_and_big_files(client, monkeypatch):
    _fake_attachments(monkeypatch)
    chat = "5598984442227@s.whatsapp.net"
    env = mcp_call(client, "whatsapp_download_media", {"chat": chat, "message_id": "TXT1"}, expect_ok=False)
    assert env["error"]["code"] == "VALIDATION"
    mcp_call(client, "whatsapp_download_media", {"chat": chat, "message_id": "NOPE"}, expect_ok=False)
    assert client.get("/whatsapp/download?t=garbage").status_code == 401
    # an upload link is not a download link
    up = mcp_call(client, "whatsapp_prepare_upload", {"filename": "a.pdf"}, expect_ok=True)["data"]["upload_url"]
    assert client.get("/whatsapp/download?" + up.split("?", 1)[1]).status_code == 401
    monkeypatch.setattr(get_settings(), "whatsapp_max_file_mb", 1)
    _fake_attachments(monkeypatch, b"x" * (1024 * 1024 + 1))
    big = mcp_call(client, "whatsapp_download_media", {"chat": chat, "message_id": "DOC1"}, expect_ok=False)
    assert big["error"]["code"] == "VALIDATION"
