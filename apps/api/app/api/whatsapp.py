"""REST for the WhatsApp screen: connection status and temporary file uploads."""

from typing import Any, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app.api.deps import current_user, respond
from app.core.errors import AppError, validation
from app.domains.identity.models import User
from app.domains.whatsapp import service as wa

router = APIRouter(prefix="/whatsapp")


def _wrap(fn: Callable[[], Any]):
    try:
        return respond((200, {"ok": True, "data": fn()}))
    except AppError as e:
        return respond((e.http_status, {"ok": False, "error": e.to_dict()}))


@router.get("/status")
def status(user: User = Depends(current_user)):
    return _wrap(lambda: wa.status(user.id))


@router.get("/qrcode")
def qrcode(user: User = Depends(current_user)):
    """QR code to link the phone. Short-lived: the screen asks again every few seconds."""
    res = _wrap(wa.connect_qr)
    res.headers["Cache-Control"] = "no-store"
    return res


@router.get("/files")
def files(user: User = Depends(current_user)):
    return _wrap(lambda: wa.list_files(user.id))


async def _body(request: Request) -> tuple[bytes | None, Any]:
    """The raw request body is the file. Returns (data, None) or (None, error response) when it is too large."""
    limit = wa.max_file_bytes()
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            err = validation(f"File larger than {limit // 1024 // 1024} MB.", "file")
            return None, respond((413, {"ok": False, "error": err.to_dict()}))
    return bytes(data), None


@router.post("/files")
async def upload(name: str, request: Request, user: User = Depends(current_user)):
    data, too_big = await _body(request)
    if too_big:
        return too_big
    mime = request.headers.get("content-type", "").split(";")[0]
    return await run_in_threadpool(_wrap, lambda: wa.save_file(user.id, name, mime, data))


@router.post("/upload")
async def upload_with_ticket(t: str, request: Request):
    """Upload through the short-lived link that the MCP tool whatsapp_prepare_upload hands out (no login: the
    signed link is the credential, valid for a few minutes and for one file name)."""
    try:
        claims = wa.ticket_claims(t)
    except AppError as e:
        return respond((e.http_status, {"ok": False, "error": e.to_dict()}))
    data, too_big = await _body(request)
    if too_big:
        return too_big
    mime = request.headers.get("content-type", "").split(";")[0]
    return await run_in_threadpool(_wrap, lambda: wa.save_file(int(claims["sub"]), claims["name"], mime, data))


@router.get("/download")
async def download_with_ticket(t: str):
    """Download a received attachment through the short-lived link that the MCP tool whatsapp_download_media
    hands out (no login: the signed link is the credential, valid for a few minutes and for one stored file)."""
    try:
        claims = wa.download_claims(t)
        name, mime, data = await run_in_threadpool(wa.file_content, int(claims["sub"]), claims["fid"])
    except AppError as e:
        return respond((e.http_status, {"ok": False, "error": e.to_dict()}))
    safe = "".join(c if c.isalnum() or c in "._- " else "_" for c in name) or "arquivo"
    return Response(content=data, media_type=mime or "application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{safe}"', "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff"})


@router.delete("/files/{file_id}")
def remove(file_id: int, user: User = Depends(current_user)):
    return _wrap(lambda: wa.delete_file(user.id, file_id))
