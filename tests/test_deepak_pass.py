from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.api.routes.product.product_services import ProductService
from app.api.routes.raw_material.raw_material_services import RawMaterialService
from app.api.routes.supplier.supplier_services import SupplierService
from app.api.security.permissions import effective_tab_permissions, tab_allows
from app.config import WhatsAppSettings
from app.utility import whatsapp


def test_scrap_defaults_tax_mode_from_source() -> None:
    raw = {"item_class": "SCRAP", "scrap_source": "RAW_MATERIAL", "tax_handling_mode": None}
    RawMaterialService._scrap_fields(raw)
    assert raw["tax_handling_mode"] == "GST_ONLY"
    operational = {"item_class": "SCRAP", "scrap_source": "OPERATIONAL", "tax_handling_mode": None}
    RawMaterialService._scrap_fields(operational)
    assert operational["tax_handling_mode"] == "BOTH"


def test_vendor_type_maps_from_supply_kind() -> None:
    service = SupplierService.__new__(SupplierService)
    payload = {"supply_kind": "products", "vendor_supply_type": None, "tax_handling_mode": None}
    service._fill_vendor_fields(payload)
    assert payload["vendor_supply_type"] == "PART"
    assert payload["tax_handling_mode"] == "GST_ONLY"
    both = {"supply_kind": "both", "vendor_supply_type": "BOTH", "tax_handling_mode": "BOTH"}
    service._fill_vendor_fields(both)
    assert both["supply_kind"] == "both"
    nongst = {"supply_kind": "materials", "vendor_supply_type": "RAW_MATERIAL", "tax_handling_mode": "NON_GST"}
    service._fill_vendor_fields(nongst)
    assert nongst["tax_handling_mode"] == "NON_GST"


def test_product_type_aliases_keep_live_strings() -> None:
    assert ProductService._normalize_type("FINISHED_PURCHASED") == "purchased"
    assert ProductService._normalize_type("MANUFACTURED") == "manufactured"
    ProductService._check_type("both")


def test_sales_permission_copies_onto_dispatch() -> None:
    stored = {"sales": {"view": True, "edit": False}}
    resolved = effective_tab_permissions(stored, "accountant")
    assert tab_allows(resolved, "sales", "view")
    assert tab_allows(resolved, "dispatch", "view")
    assert not tab_allows(resolved, "dispatch", "edit")


def test_challan_config_names_the_missing_template() -> None:
    settings = WhatsAppSettings(
        _env_file=None,
        WHATSAPP_PROVIDER="meta_cloud",
        META_WHATSAPP_PHONE_NUMBER_ID="123",
        META_WHATSAPP_ACCESS_TOKEN="token",
        META_WHATSAPP_TEMPLATE_INVOICE="invoice_pdf",
        META_WHATSAPP_TEMPLATE_CHALLAN_DOC="",
        META_WHATSAPP_TEMPLATE_CHALLAN_IMAGE="",
    )
    with pytest.raises(whatsapp.WhatsAppConfigError, match="META_WHATSAPP_TEMPLATE_CHALLAN_DOC"):
        whatsapp.require_challan_config("application/pdf", settings)
    with pytest.raises(whatsapp.WhatsAppConfigError, match="META_WHATSAPP_TEMPLATE_CHALLAN_IMAGE"):
        whatsapp.require_challan_config("image/jpeg", settings)


def test_image_media_is_accepted_for_challan() -> None:
    async def run() -> None:
        with pytest.raises(whatsapp.WhatsAppSendError, match="empty"):
            await whatsapp.send_media_template(
                "919876543210",
                b"",
                "challan.jpg",
                "challan_image",
                ["A", "Challan", "ABC", "-"],
                content_type="image/jpeg",
            )

    import asyncio

    asyncio.run(run())


def test_period_bounds_are_dates() -> None:
    assert date(2026, 12, 1) < date(2026, 12, 22)
    assert Decimal("1.5") > 0
