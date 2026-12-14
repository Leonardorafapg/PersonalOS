"""Minimal Evolution API v2 client. The API key never leaves the backend and nothing here is logged."""

from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import AppError


def configured() -> bool:
    s = get_settings()
    return bool(s.evolution_url and s.evolution_api_key and s.evolution_instance)


def _client(timeout: float) -> httpx.Client:
    s = get_settings()
    if not configured():
        raise AppError("WHATSAPP_NOT_CONFIGURED", "Set EVOLUTION_URL, EVOLUTION_API_KEY and EVOLUTION_INSTANCE.")
    if s.is_production and (s.has_weak_secret or not s.evolution_url.lower().startswith("https://")):
        raise AppError(
            "WHATSAPP_NOT_CONFIGURED",
            "In production WhatsApp requires a strong JWT_SECRET and an https EVOLUTION_URL.",
        )
    return httpx.Client(
        base_url=s.evolution_url.rstrip("/"), headers={"apikey": s.evolution_api_key}, timeout=timeout
    )


def call(
    method: str, path: str, body: dict | None = None, *, timeout: float = 30, params: dict | None = None
) -> Any:
    """`path` gets the instance name appended, as every endpoint used here expects."""
    with _client(timeout) as http:
        url = f"/{path}/{get_settings().evolution_instance}"
        try:
            res = http.request(method, url, json=body, params=params)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise AppError("WHATSAPP_UNAVAILABLE", "Could not reach the Evolution API.") from exc
        except httpx.HTTPError as exc:
            # The request may have reached the server: the caller must not blindly retry a send.
            raise AppError(
                "WHATSAPP_UNKNOWN", "The Evolution API did not answer in time; the message may or may not be sent."
            ) from exc
    if res.status_code in (502, 504):  # a proxy gave up; Evolution may still have processed it
        raise AppError(
            "WHATSAPP_UNKNOWN", "Gateway error from the Evolution server; the message may or may not be sent."
        )
    if res.status_code >= 400:
        raise AppError(
            "WHATSAPP_REFUSED", f"Evolution API answered {res.status_code}.", details={"response": res.text[:400]}
        )
    try:
        return res.json()
    except ValueError as exc:
        raise AppError("WHATSAPP_UNKNOWN", "Unexpected answer from the Evolution API.") from exc
