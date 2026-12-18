"""Send one stored PDF through the WhatsApp Cloud API.

The number comes from the customer's WhatsApp route. GST and non-GST stay
on their own document. This module does not add bills together.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from decimal import Decimal

import httpx

from app.config import WhatsAppSettings, whatsapp_settings

_ROUTE_FIELDS = {
    "main": ("phone_number", "Primary phone"),
    "alternate": ("alt_phone_number", "Alternate phone"),
    "separate": ("whatsapp_number", "Separate WhatsApp"),
}
_STATUS_RANK = {"SENDING": 0, "SENT": 1, "DELIVERED": 2, "READ": 3}
_META_STATUS = {
    "sent": "SENT",
    "delivered": "DELIVERED",
    "read": "READ",
    "failed": "FAILED",
}


class WhatsAppConfigError(Exception):
    """Raised when the WhatsApp settings needed for this call are blank."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class WhatsAppNumberError(Exception):
    """Raised when the chosen WhatsApp route cannot be dialed."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class WhatsAppSendError(Exception):
    """Raised when Meta rejects the upload or the template send."""

    def __init__(
        self,
        detail: str,
        *,
        code: str | None = None,
        media_id: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.media_id = media_id


@dataclass(frozen=True)
class WhatsAppDestination:
    phone: str
    route_label: str
    masked_number: str


@dataclass(frozen=True)
class WhatsAppSendResult:
    meta_media_id: str
    meta_wamid: str


def require_send_config(settings: WhatsAppSettings | None = None) -> WhatsAppSettings:
    current = settings or whatsapp_settings
    missing = [
        name
        for name, value in (
            ("META_WHATSAPP_PHONE_NUMBER_ID", current.META_WHATSAPP_PHONE_NUMBER_ID),
            ("META_WHATSAPP_ACCESS_TOKEN", current.META_WHATSAPP_ACCESS_TOKEN),
            ("META_WHATSAPP_TEMPLATE_INVOICE", current.META_WHATSAPP_TEMPLATE_INVOICE),
        )
        if not value
    ]
    if missing:
        raise WhatsAppConfigError(
            "WhatsApp is not configured. Set " + ", ".join(missing) + "."
        )
    if current.WHATSAPP_PROVIDER != "meta_cloud":
        raise WhatsAppConfigError(
            f"WhatsApp provider {current.WHATSAPP_PROVIDER} is not wired yet."
        )
    return current


def require_webhook_config(settings: WhatsAppSettings | None = None) -> WhatsAppSettings:
    current = settings or whatsapp_settings
    if not current.META_APP_SECRET:
        raise WhatsAppConfigError("WhatsApp is not configured. Set META_APP_SECRET.")
    return current


def require_verify_config(settings: WhatsAppSettings | None = None) -> WhatsAppSettings:
    current = settings or whatsapp_settings
    if not current.META_WEBHOOK_VERIFY_TOKEN:
        raise WhatsAppConfigError(
            "WhatsApp is not configured. Set META_WEBHOOK_VERIFY_TOKEN."
        )
    return current


def document_label(*, gst_billing: bool) -> str:
    """Name this one document. A non-GST supply is a bill of supply."""
    return "Tax Invoice" if gst_billing else "Bill of Supply"


def format_rupees(amount: Decimal) -> str:
    quantized = Decimal(amount).quantize(Decimal("0.01"))
    sign = "-" if quantized < 0 else ""
    whole, frac = f"{abs(quantized):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.append(head[-2:])
            head = head[:-2]
        if head:
            groups.append(head)
        whole = ",".join(reversed(groups)) + "," + tail
    return f"₹{sign}{whole}.{frac}"


def normalize_whatsapp_number(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        raise WhatsAppNumberError("WhatsApp number is empty.")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if len(digits) == 11:
        raise WhatsAppNumberError(
            "WhatsApp number has 11 digits. Drop the leading 0 or include the country code."
        )
    if len(digits) < 8 or len(digits) > 15:
        raise WhatsAppNumberError(
            f"WhatsApp number has {len(digits)} digits. Use 10 digits for India or a full international number."
        )
    return digits


def mask_number(phone: str) -> str:
    tail = phone[-4:] if len(phone) >= 4 else phone
    return f"••••{tail}"


def whatsapp_destination(customer) -> WhatsAppDestination:
    mode = (getattr(customer, "whatsapp_mode", None) or "main").strip().lower()
    route = _ROUTE_FIELDS.get(mode)
    if route is None:
        raise WhatsAppNumberError(
            "WhatsApp route must be main, alternate, or separate."
        )
    field, label = route
    raw = getattr(customer, field, None)
    if raw is None or not str(raw).strip():
        raise WhatsAppNumberError(
            f"{label} is empty. Set {field} before sending this invoice."
        )
    phone = normalize_whatsapp_number(str(raw))
    return WhatsAppDestination(phone=phone, route_label=label, masked_number=mask_number(phone))


def pdf_filename(number: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", (number or "invoice").strip()).strip("-")
    return f"{stem or 'invoice'}.pdf"


def next_delivery_status(current: str, incoming: str) -> str | None:
    """Move SENT to DELIVERED to READ. FAILED stays, and a late failure can replace SENT."""
    mapped = _META_STATUS.get(incoming.lower(), incoming.upper())
    if current == "FAILED":
        return None
    if mapped == "FAILED":
        if current in {"DELIVERED", "READ"}:
            return None
        if current == "FAILED":
            return None
        return "FAILED"
    rank = _STATUS_RANK.get(mapped)
    if rank is None:
        return None
    if rank <= _STATUS_RANK.get(current, 0):
        return None
    return mapped


def signature_matches(secret: str, body: bytes, header: str | None) -> bool:
    if not secret or not header or not header.startswith("sha256="):
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    expected = f"sha256={digest}"
    return hmac.compare_digest(expected, header)


def _meta_error(response: httpx.Response) -> tuple[str | None, str]:
    code: str | None = None
    detail = f"WhatsApp returned HTTP {response.status_code}."
    try:
        payload = response.json()
    except ValueError:
        return code, detail
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return code, detail
    raw_code = error.get("code")
    if raw_code is not None:
        code = str(raw_code)
    message = str(error.get("message") or "").strip()
    if message:
        detail = message[:500]
    return code, detail


async def send_document_template(
    to_phone: str,
    pdf_bytes: bytes,
    filename: str,
    template_name: str,
    body_params: list[str],
    *,
    content_type: str = "application/pdf",
    settings: WhatsAppSettings | None = None,
    client: httpx.AsyncClient | None = None,
) -> WhatsAppSendResult:
    if content_type != "application/pdf":
        raise WhatsAppSendError("The stored invoice file is not a PDF.")
    if not pdf_bytes:
        raise WhatsAppSendError("This invoice PDF is empty.")
    if not pdf_bytes.startswith(b"%PDF"):
        raise WhatsAppSendError("The stored invoice file is not a PDF.")
    if len(body_params) != 4:
        raise WhatsAppSendError("The invoice template needs four values.")
    current = require_send_config(settings)
    timeout = httpx.Timeout(15.0)
    own_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    version = current.META_GRAPH_API_VERSION or "v23.0"
    phone_id = current.META_WHATSAPP_PHONE_NUMBER_ID
    headers = {"Authorization": f"Bearer {current.META_WHATSAPP_ACCESS_TOKEN}"}
    media_id: str | None = None
    try:
        upload = await http.post(
            f"https://graph.facebook.com/{version}/{phone_id}/media",
            headers=headers,
            data={"messaging_product": "whatsapp", "type": "application/pdf"},
            files={"file": (filename, pdf_bytes, "application/pdf")},
            timeout=timeout,
        )
        if upload.status_code >= 400:
            code, detail = _meta_error(upload)
            raise WhatsAppSendError(detail, code=code)
        media_id = str(upload.json().get("id") or "")
        if not media_id:
            raise WhatsAppSendError("WhatsApp did not return a media id.")
        message = {
            "messaging_product": "whatsapp",
            "to": to_phone,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": current.META_WHATSAPP_TEMPLATE_LANG or "en_US"},
                "components": [
                    {
                        "type": "header",
                        "parameters": [
                            {
                                "type": "document",
                                "document": {"id": media_id, "filename": filename},
                            }
                        ],
                    },
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": str(value)[:1024]} for value in body_params
                        ],
                    },
                ],
            },
        }
        sent = await http.post(
            f"https://graph.facebook.com/{version}/{phone_id}/messages",
            headers={**headers, "Content-Type": "application/json"},
            json=message,
            timeout=timeout,
        )
        if sent.status_code >= 400:
            code, detail = _meta_error(sent)
            raise WhatsAppSendError(detail, code=code, media_id=media_id)
        messages = sent.json().get("messages") if isinstance(sent.json(), dict) else None
        wamid = ""
        if isinstance(messages, list) and messages:
            wamid = str(messages[0].get("id") or "")
        if not wamid:
            raise WhatsAppSendError(
                "WhatsApp did not return a message id.",
                media_id=media_id,
            )
        return WhatsAppSendResult(meta_media_id=media_id, meta_wamid=wamid)
    except httpx.HTTPError as exc:
        raise WhatsAppSendError("WhatsApp could not be reached.", media_id=media_id) from exc
    finally:
        if own_client:
            await http.aclose()
