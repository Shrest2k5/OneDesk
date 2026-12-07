from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.integrations.normalization.bills import (
    map_odoo_bill_to_standard_bill,
    map_zoho_books_bill_to_standard_bill,
)
from app.schemas.bill import StandardBill
from app.schemas.invoice import DocumentStatus, PaymentStatus


def test_bill_schema_contains_nullable_optional_fields():
    bill = StandardBill(external_id="x", bill_id="x")
    assert bill.bill_date is None
    assert bill.exchange_rate is None
    assert bill.amount_paid is None
    assert bill.line_items == []


def test_zoho_bill_maps_fields_without_inventing_amounts():
    payload = {
        "bill_id": "zb-1", "bill_number": "B-1", "reference_number": "REF",
        "vendor_id": 7, "vendor_name": "Supplier", "date": "2026-01-02",
        "due_date": "2026-02-02", "status": "partially_paid", "currency_code": "EUR",
        "currency_symbol": "€", "sub_total": "100.10", "tax_total": "20.02",
        "total": "120.12", "balance": "20.02",
        "line_items": [{"item_id": 9, "name": "Item", "quantity": "2", "rate": "50.05", "total": "100.10", "tax_total": "20.02"}],
        "custom": "preserved", "created_time": "2026-01-02T10:00:00Z",
    }
    bill = map_zoho_books_bill_to_standard_bill(payload)
    assert bill.vendor_id == "7" and bill.vendor_name == "Supplier"
    assert bill.bill_date == date(2026, 1, 2) and bill.due_date == date(2026, 2, 2)
    assert bill.document_status is DocumentStatus.ISSUED
    assert bill.payment_status is PaymentStatus.PARTIALLY_PAID
    assert bill.total_amount == Decimal("120.12")
    assert bill.amount_paid is None
    assert bill.line_items[0].unit_price == Decimal("50.05")
    assert bill.line_items[0].tax_amount == Decimal("20.02")
    assert bill.provider_fields["custom"] == "preserved"
    assert bill.provider_fields["source_document_status"] == "partially_paid"
    assert bill.raw_payload == payload
    assert bill.source_created_at == datetime(2026, 1, 2, 10, tzinfo=timezone.utc)


def test_odoo_source_payload_maps_partner_currency_and_lines():
    payload = {
        "id": 12, "name": "BILL/2026/001", "ref": "PO-9", "partner_id": [4, "Vendor"],
        "currency_id": [2, "USD"], "invoice_date": "2026-03-04", "invoice_date_due": "2026-04-04",
        "state": "posted", "payment_state": "paid", "amount_untaxed": "80",
        "amount_tax": "16", "amount_total": "96", "amount_residual": "0",
        "create_date": "2026-03-04 10:00:00", "write_date": "2026-03-05 10:00:00",
        "extra": True,
    }
    bill = map_odoo_bill_to_standard_bill(payload, [{"id": 8, "product_id": [3, "Product"], "name": "Line", "quantity": "2", "price_unit": "40", "price_subtotal": "80", "price_total": "96", "account_id": 55, "tax_ids": [[1, "VAT"]]}])
    assert bill.bill_number == "BILL/2026/001" and bill.vendor_id == "4"
    assert bill.currency_code == "USD" and bill.payment_status is PaymentStatus.PAID
    assert bill.amount_paid == Decimal("96") and bill.balance_due == Decimal("0")
    assert bill.line_items[0].product_id == "3" and bill.line_items[0].account_id == "55"
    assert bill.line_items[0].tax_details == [[1, "VAT"]]
    assert bill.provider_fields["extra"] is True
    assert bill.provider_fields["source_document_status"] == "posted"
    assert bill.provider_fields["source_payment_status"] == "paid"
    assert bill.raw_payload == payload


def test_normalized_odoo_bill_payload_is_supported():
    bill = map_odoo_bill_to_standard_bill({
        "id": "9", "bill_id": "9", "bill_number": "B-9", "vendor_id": "5",
        "vendor_name": "Vendor", "currency_code": "GBP", "bill_date": "2026-05-01",
        "status": "cancel", "payment_state": "not_paid", "subtotal": "1.20",
        "tax_amount": "0.24", "total": "1.44", "balance_due": "1.44",
        "amount_paid": "0", "line_items": [],
    })
    assert bill.document_status is DocumentStatus.CANCELLED
    assert bill.currency_code == "GBP" and bill.total_amount == Decimal("1.44")


def test_odoo_false_nullable_bill_values_become_none():
    bill = map_odoo_bill_to_standard_bill({
        "id": 9, "name": "BILL/9", "ref": False, "partner_id": [15, "Vendor"],
        "invoice_date": "2026-12-02", "invoice_date_due": False,
        "state": "posted", "payment_state": "not_paid", "currency_id": [20, "INR"],
        "amount_untaxed": 10, "amount_tax": 0, "amount_total": 10,
        "amount_residual": 10, "invoice_origin": False, "invoice_user_id": False,
        "line_items": [{"id": 1, "product_id": False, "name": False, "account_id": False, "tax_ids": False}],
        "create_date": False, "write_date": False,
    })
    assert bill.reference_number is None
    assert bill.due_date is None and bill.notes is None
    assert bill.vendor_id == "15" and bill.currency_code == "INR"
    assert bill.line_items[0].product_id is None
    assert bill.line_items[0].description is None
    assert bill.line_items[0].account_id is None and bill.line_items[0].tax_details is None
    assert bill.created_at is None and bill.updated_at is None


def test_odoo_paid_amount_is_derived_only_from_valid_total_and_residual():
    assert map_odoo_bill_to_standard_bill({"id": 1, "amount_total": "10", "amount_residual": "3"}).amount_paid == Decimal("7")
    assert map_odoo_bill_to_standard_bill({"id": 2, "amount_total": "bad", "amount_residual": "3"}).amount_paid is None
    assert map_odoo_bill_to_standard_bill({"id": 3, "amount_total": "10"}).amount_paid is None
    assert map_odoo_bill_to_standard_bill({"id": 4, "amount_total": "10", "amount_residual": "3", "amount_paid": "6"}).amount_paid == Decimal("6")


@pytest.mark.parametrize("state, expected", [
    ("draft", DocumentStatus.DRAFT), ("posted", DocumentStatus.POSTED),
    ("cancelled", DocumentStatus.CANCELLED), ("mystery", DocumentStatus.UNKNOWN),
])
def test_document_statuses_are_normalized_separately(state, expected):
    bill = map_zoho_books_bill_to_standard_bill({"bill_id": "x", "status": state})
    assert bill.document_status is expected


@pytest.mark.parametrize("state, expected", [
    ("paid", PaymentStatus.PAID), ("partially_paid", PaymentStatus.PARTIALLY_PAID),
    ("not_paid", PaymentStatus.UNPAID), ("unknown", PaymentStatus.UNKNOWN),
])
def test_payment_statuses_are_normalized_separately(state, expected):
    bill = map_zoho_books_bill_to_standard_bill({"bill_id": "x", "payment_status": state})
    assert bill.payment_status is expected


def test_malformed_optional_values_are_safe_and_unavailable_values_stay_unset():
    bill = map_zoho_books_bill_to_standard_bill({
        "bill_id": "x", "date": "not-a-date", "due_date": None,
        "total": "not-a-number", "exchange_rate": "bad", "line_items": "bad",
        "attachments": "bad", "created_time": "bad",
    })
    assert bill.bill_date is None and bill.due_date is None
    assert bill.total_amount is None and bill.exchange_rate is None
    assert bill.line_items == [] and bill.attachments == []
    assert bill.created_at is None and bill.source_created_at is None


def test_missing_identifiers_raise_clear_errors():
    with pytest.raises(ValueError):
        map_zoho_books_bill_to_standard_bill({})
    with pytest.raises(ValueError):
        map_odoo_bill_to_standard_bill({})
