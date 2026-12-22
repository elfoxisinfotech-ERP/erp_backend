from decimal import Decimal
from uuid import uuid4

from app.api.routes.raw_material.raw_material_services import _entry_label, _ledger_entry


def test_bought_parts_default_to_part() -> None:
    from app.api.routes.raw_material.raw_material_services import RawMaterialService

    service = RawMaterialService.__new__(RawMaterialService)
    assert service._resolved_class(None, "bought parts") == "PART"
    assert service._resolved_class(None, "pharma") == "RAW_MATERIAL"
    assert service._resolved_class("OTHER", "circle") == "SCRAP"
    assert service._resolved_class("SCRAP", "circle") == "SCRAP"


def test_ledger_entry_splits_in_and_out() -> None:
    incoming = _ledger_entry(
        {
            "created_at": "2026-12-01T10:00:00+05:30",
            "quantity": Decimal("12.5"),
            "reason": "purchase_receive",
            "source_type": "purchase_order",
            "source_id": uuid4(),
            "note": "Received",
        }
    )
    outgoing = _ledger_entry(
        {
            "created_at": "2026-12-02T10:00:00+05:30",
            "quantity": Decimal("-3"),
            "reason": "consume",
            "source_type": "production_job_input",
            "source_id": uuid4(),
            "note": None,
        }
    )
    assert incoming.source_type == "Purchase"
    assert incoming.qty_in == Decimal("12.5")
    assert incoming.qty_out == Decimal("0")
    assert outgoing.source_type == "Production"
    assert outgoing.qty_in == Decimal("0")
    assert outgoing.qty_out == Decimal("3")
    assert _entry_label("adjustment", "adjustment") == "Adjustment"
