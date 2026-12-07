from decimal import Decimal

import pytest

from app.integrations.normalization.credit_notes import map_odoo_credit_note, map_zoho_books_vendor_credit
from app.schemas.credit_note import CreditNotePartyType, DocumentStatus, SettlementStatus


def test_zoho_vendor_credit_maps_allocations_without_creating_refunds():
    payload = {
        "vendor_credit_id": "vc-1", "vendor_credit_number": "VC-1", "vendor_id": 7,
        "vendor_name": "Supplier", "date": "2026-01-02", "status": "open",
        "currency_code": "EUR", "sub_total": "100.10", "tax_total": "20.02",
        "total": "120.12", "balance": "20.02",
        "bills_credited": [{"bill_id": "b-1", "bill_number": "B-1", "amount": "40.04"}],
        "line_items": [{"item_id": 3, "rate": "50.05", "total": "100.10"}], "custom": True,
    }
    note = map_zoho_books_vendor_credit(payload)
    assert note.party_type is CreditNotePartyType.VENDOR
    assert note.document_status is DocumentStatus.UNKNOWN
    assert note.total_amount == Decimal("120.12")
    assert note.allocations[0].target_document_type == "bill"
    assert note.allocations[0].amount == Decimal("40.04")
    assert note.refunds == []
    assert note.provider_fields["custom"] is True
    assert note.raw_data == payload


def test_odoo_credit_note_maps_customer_and_false_values():
    payload = {
        "id": 9, "name": "RINV/2026/001", "ref": False, "move_type": "out_refund",
        "partner_id": [4, "Customer"], "currency_id": [2, "USD"], "invoice_date": "2026-03-04",
        "state": "posted", "payment_state": "partial", "amount_untaxed": "80",
        "amount_tax": "16", "amount_total": "96", "amount_residual": "20",
        "invoice_origin": False, "reversed_entry_id": [3, "INV/3"], "custom": "kept",
    }
    note = map_odoo_credit_note(payload, [{"id": 5, "product_id": False, "name": False, "price_subtotal": "80"}])
    assert note.party_type is CreditNotePartyType.CUSTOMER
    assert note.document_status is DocumentStatus.POSTED
    assert note.settlement_status is SettlementStatus.PARTIALLY_SETTLED
    assert note.reference_number is None and note.source_document is None
    assert note.reversed_document_id == "3"
    assert note.linked_documents[0].relationship == "reverses"
    assert note.line_items[0].product_id is None and note.line_items[0].description is None
    assert note.provider_fields["custom"] == "kept"


def test_odoo_vendor_refund_is_credit_note_but_cash_refund_is_not_invented():
    note = map_odoo_credit_note({"id": 10, "move_type": "in_refund", "amount_total": "12.345678901234567890"})
    assert note.party_type is CreditNotePartyType.VENDOR
    assert note.total_amount == Decimal("12.345678901234567890")
    assert note.refunds == []


def test_missing_and_malformed_optional_values_are_safe():
    zoho = map_zoho_books_vendor_credit({"vendor_credit_id": "z", "date": "bad", "total": "bad", "line_items": "bad"})
    odoo = map_odoo_credit_note({"id": 2, "name": False, "partner_id": False, "currency_id": False, "invoice_date": False, "amount_total": "bad"})
    assert zoho.credit_note_date is None and zoho.total_amount is None and zoho.line_items == []
    assert odoo.credit_note_number is None and odoo.party_id is None and odoo.currency_code is None
    assert odoo.credit_note_date is None and odoo.total_amount is None


def test_missing_identifiers_raise_clear_errors():
    with pytest.raises(ValueError):
        map_zoho_books_vendor_credit({})
    with pytest.raises(ValueError):
        map_odoo_credit_note({})
