import asyncio
import hashlib
import hmac
import json
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from app.api.routes.invoice.whatsapp_send import WhatsAppInvoiceSend, WhatsAppSendBody
from app.config import WhatsAppSettings
from app.utility import whatsapp


def test_indian_numbers() -> None:
    assert whatsapp.normalize_whatsapp_number("9876543210") == "919876543210"
    assert whatsapp.normalize_whatsapp_number("09876543210") == "919876543210"
    assert whatsapp.normalize_whatsapp_number("+91 98765-43210") == "919876543210"
    assert whatsapp.normalize_whatsapp_number("919876543210") == "919876543210"


def test_foreign_number_keeps_its_country_code() -> None:
    assert whatsapp.normalize_whatsapp_number("+44 7911 123456") == "447911123456"


def test_invalid_length_is_named() -> None:
    with pytest.raises(whatsapp.WhatsAppNumberError, match="11 digits"):
        whatsapp.normalize_whatsapp_number("12345678901")


def test_empty_separate_route_does_not_fall_back() -> None:
    customer = type(
        "Customer",
        (),
        {
            "whatsapp_mode": "separate",
            "whatsapp_number": "  ",
            "alt_phone_number": "9876543210",
            "phone_number": "9123456789",
        },
    )()
    with pytest.raises(whatsapp.WhatsAppNumberError, match="whatsapp_number"):
        whatsapp.whatsapp_destination(customer)


def test_document_labels_stay_apart() -> None:
    assert whatsapp.document_label(gst_billing=True) == "Tax Invoice"
    assert whatsapp.document_label(gst_billing=False) == "Bill of Supply"


def test_delivery_status_only_moves_forward() -> None:
    assert whatsapp.next_delivery_status("SENT", "delivered") == "DELIVERED"
    assert whatsapp.next_delivery_status("DELIVERED", "sent") is None
    assert whatsapp.next_delivery_status("READ", "delivered") is None
    assert whatsapp.next_delivery_status("FAILED", "read") is None
    assert whatsapp.next_delivery_status("SENT", "failed") == "FAILED"
    assert whatsapp.next_delivery_status("SENT", "sent") is None


def test_webhook_signature() -> None:
    body = b'{"entry":[]}'
    secret = "app-secret"
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert whatsapp.signature_matches(secret, body, f"sha256={digest}")
    assert not whatsapp.signature_matches(secret, body, "sha256=deadbeef")
    assert not whatsapp.signature_matches(secret, body, None)
    assert not whatsapp.signature_matches("", body, f"sha256={digest}")


def test_missing_settings_name_the_keys() -> None:
    settings = WhatsAppSettings(
        _env_file=None,
        WHATSAPP_PROVIDER="meta_cloud",
        META_WHATSAPP_PHONE_NUMBER_ID="",
        META_WHATSAPP_ACCESS_TOKEN="",
        META_WHATSAPP_TEMPLATE_INVOICE="",
    )
    with pytest.raises(whatsapp.WhatsAppConfigError, match="META_WHATSAPP_PHONE_NUMBER_ID") as caught:
        whatsapp.require_send_config(settings)
    assert "META_WHATSAPP_ACCESS_TOKEN" in caught.value.detail
    assert "META_WHATSAPP_TEMPLATE_INVOICE" in caught.value.detail


def test_send_without_config_is_not_a_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        whatsapp,
        "whatsapp_settings",
        WhatsAppSettings(
            _env_file=None,
            WHATSAPP_PROVIDER="meta_cloud",
            META_WHATSAPP_PHONE_NUMBER_ID="",
            META_WHATSAPP_ACCESS_TOKEN="",
            META_WHATSAPP_TEMPLATE_INVOICE="",
        ),
    )

    async def run() -> None:
        service = WhatsAppInvoiceSend(object())  # type: ignore[arg-type]
        with pytest.raises(HTTPException) as caught:
            await service.send(
                uuid4(),
                WhatsAppSendBody(confirm=True),
                object(),  # type: ignore[arg-type]
                object(),  # type: ignore[arg-type]
            )
        assert caught.value.status_code == 503
        assert "META_WHATSAPP_PHONE_NUMBER_ID" in str(caught.value.detail)

    asyncio.run(run())


def test_template_send_uses_one_document(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = WhatsAppSettings(
        _env_file=None,
        WHATSAPP_PROVIDER="meta_cloud",
        META_WHATSAPP_PHONE_NUMBER_ID="123",
        META_WHATSAPP_ACCESS_TOKEN="token",
        META_WHATSAPP_TEMPLATE_INVOICE="invoice_pdf",
        META_WHATSAPP_TEMPLATE_LANG="en_US",
        META_GRAPH_API_VERSION="v23.0",
    )
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-1"})
        seen["body"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    async def run() -> None:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            result = await whatsapp.send_document_template(
                "919876543210",
                b"%PDF-1.4",
                "SDS-1.pdf",
                "invoice_pdf",
                ["Apex Steel", "Tax Invoice", "SDS-1", "₹1,250.00"],
                settings=settings,
                client=client,
            )
        assert result.meta_media_id == "media-1"
        assert result.meta_wamid == "wamid.1"

    asyncio.run(run())
    body = seen["body"]
    assert isinstance(body, dict)
    document = body["template"]["components"][0]["parameters"][0]["document"]
    assert document == {"id": "media-1", "filename": "SDS-1.pdf"}
    texts = [item["text"] for item in body["template"]["components"][1]["parameters"]]
    assert texts == ["Apex Steel", "Tax Invoice", "SDS-1", "₹1,250.00"]
    assert "http" not in " ".join(texts)


def test_empty_pdf_is_rejected_before_meta() -> None:
    async def run() -> None:
        with pytest.raises(whatsapp.WhatsAppSendError, match="empty"):
            await whatsapp.send_document_template(
                "919876543210",
                b"",
                "SDS-1.pdf",
                "invoice_pdf",
                ["A", "Tax Invoice", "SDS-1", "₹1.00"],
            )

    asyncio.run(run())
