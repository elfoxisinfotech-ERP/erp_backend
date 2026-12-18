import hmac
import json

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response

from app.api.db_dependency import PGSessionDep
from app.api.routes.invoice.whatsapp_send import apply_status_payload
from app.utility.whatsapp import (
    WhatsAppConfigError,
    require_verify_config,
    require_webhook_config,
    signature_matches,
)

router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])


def _token_matches(given: str, expected: str) -> bool:
    if not given or not expected or len(given) != len(expected):
        return False
    return hmac.compare_digest(given, expected)


@router.get("")
async def verify_whatsapp_webhook(
    hub_mode: str = Query("", alias="hub.mode"),
    hub_verify_token: str = Query("", alias="hub.verify_token"),
    hub_challenge: str = Query("", alias="hub.challenge"),
) -> PlainTextResponse:
    try:
        settings = require_verify_config()
    except WhatsAppConfigError as exc:
        raise HTTPException(status_code=503, detail=exc.detail) from exc
    if hub_mode != "subscribe" or not _token_matches(
        hub_verify_token, settings.META_WEBHOOK_VERIFY_TOKEN
    ):
        raise HTTPException(status_code=403, detail="WhatsApp webhook verification failed.")
    return PlainTextResponse(hub_challenge)


@router.post("")
async def receive_whatsapp_webhook(request: Request, session: PGSessionDep) -> Response:
    body = await request.body()
    try:
        settings = require_webhook_config()
    except WhatsAppConfigError as exc:
        raise HTTPException(status_code=503, detail=exc.detail) from exc
    if not signature_matches(
        settings.META_APP_SECRET,
        body,
        request.headers.get("X-Hub-Signature-256"),
    ):
        raise HTTPException(status_code=403, detail="WhatsApp webhook signature is invalid.")
    try:
        payload = json.loads(body.decode() or "{}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="WhatsApp webhook body is not JSON.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="WhatsApp webhook body is not JSON.")
    await apply_status_payload(session, payload)
    return Response(status_code=200)
