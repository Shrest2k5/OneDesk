from decimal import Decimal

import pytest

from app.integrations.normalization.invoices import map_odoo_invoice, map_zoho_books_invoice
from app.schemas.invoice import DocumentStatus, PaymentStatus


def test_zoho_books_invoice_maps_to_common_contract():
    payload = {
        "invoice_id": "zb-42", "invoice_number": "INV-42", "customer_id": 7,
        "customer_name": "Acme", "date": "2026-01-02", "due_date": "2026-02-01",
        "status": "partially_paid", "currency_code": "USD", "sub_total": "100.00",
        "tax_total": "18.00", "total": "118.00", "balance": "18.00",
        "line_items": [{"item_id": "item-1", "name": "Service", "quantity": 2, "rate": "50.00", "total": "100.00"}],
        "custom_field": "kept",
    }
    invoice = map_zoho_books_invoice(payload)
    assert invoice.invoice_id == invoice.external_id == "zb-42"
    assert invoice.invoice_date.isoformat() == "2026-01-02"
    assert invoice.document_status is DocumentStatus.ISSUED
    assert invoice.payment_status is PaymentStatus.PARTIALLY_PAID
    assert invoice.total_amount == Decimal("118.00")
    assert invoice.amount_paid == Decimal("100.00")
    assert invoice.line_items[0].product_id == "item-1"
    assert invoice.line_items[0].unit_price == Decimal("50.00")
    assert invoice.raw_payload == payload
    assert invoice.provider_fields["custom_field"] == "kept"


def test_odoo_invoice_maps_status_amounts_dates_and_lines():
    payload = {
        "id": 99, "name": "INV/2026/0001", "partner_id": [12, "Odoo Customer"],
        "currency_id": [1, "EUR"], "invoice_date": "2026-03-04", "invoice_date_due": "2026-04-03",
        "state": "posted", "payment_state": "partial", "amount_untaxed": "200",
        "amount_tax": "40", "amount_total": "240", "amount_residual": "60",
        "create_date": "2026-03-04 10:00:00", "write_date": "2026-03-05 10:00:00",
        "move_type": "out_invoice", "custom_note": "kept",
    }
    invoice = map_odoo_invoice(payload, [{"id": 5, "name": "Item", "quantity": 2, "price_unit": "100", "price_subtotal": "200", "price_total": "240"}])
    assert invoice.external_id == "99"
    assert invoice.customer_id == "12"
    assert invoice.document_status is DocumentStatus.POSTED
    assert invoice.payment_status is PaymentStatus.PARTIALLY_PAID
    assert invoice.amount_paid == Decimal("180")
    assert invoice.balance_due == Decimal("60")
    assert invoice.currency_code == "EUR"
    assert invoice.line_items[0].external_id == "5"
    assert invoice.raw_payload == payload
    assert invoice.provider_fields["custom_note"] == "kept"


@pytest.mark.parametrize(
    ("raw_status", "document_status", "payment_status"),
    [
        ("draft", DocumentStatus.DRAFT, PaymentStatus.UNKNOWN),
        ("sent", DocumentStatus.ISSUED, PaymentStatus.UNPAID),
        ("overdue", DocumentStatus.ISSUED, PaymentStatus.UNPAID),
        ("paid", DocumentStatus.ISSUED, PaymentStatus.PAID),
        ("partially_paid", DocumentStatus.ISSUED, PaymentStatus.PARTIALLY_PAID),
    ],
)
def test_all_supported_zoho_statuses_are_split_between_document_and_payment(raw_status, document_status, payment_status):
    invoice = map_zoho_books_invoice({"invoice_id": "1", "status": raw_status, "total": "10", "balance": "0"})
    assert invoice.document_status is document_status
    assert invoice.payment_status is payment_status


@pytest.mark.parametrize(
    ("state", "payment_state", "document_status", "payment_status"),
    [
        ("draft", "not_paid", DocumentStatus.DRAFT, PaymentStatus.UNPAID),
        ("posted", "not_paid", DocumentStatus.POSTED, PaymentStatus.UNPAID),
        ("posted", "partial", DocumentStatus.POSTED, PaymentStatus.PARTIALLY_PAID),
        ("posted", "paid", DocumentStatus.POSTED, PaymentStatus.PAID),
        ("posted", "in_payment", DocumentStatus.POSTED, PaymentStatus.IN_PAYMENT),
        ("cancel", "not_paid", DocumentStatus.CANCELLED, PaymentStatus.UNPAID),
    ],
)
def test_odoo_document_and_payment_status_combinations(state, payment_state, document_status, payment_status):
    invoice = map_odoo_invoice({"id": 1, "state": state, "payment_state": payment_state, "amount_total": "10", "amount_residual": "10"})
    assert invoice.document_status is document_status
    assert invoice.payment_status is payment_status


def test_missing_optional_fields_are_null_or_empty_without_fabrication():
    zoho = map_zoho_books_invoice({"invoice_id": "missing-fields"})
    odoo = map_odoo_invoice({"id": 2})
    for invoice in (zoho, odoo):
        assert invoice.currency_code is None
        assert invoice.invoice_date is None
        assert invoice.due_date is None
        assert invoice.source_created_at is None
        assert invoice.source_updated_at is None
        assert invoice.customer_id is None
        assert invoice.line_items == []
        assert invoice.payment_status is PaymentStatus.UNKNOWN


def test_empty_and_explicitly_missing_line_items_are_supported():
    assert map_zoho_books_invoice({"invoice_id": "z", "line_items": []}).line_items == []
    assert map_zoho_books_invoice({"invoice_id": "z"}).line_items == []
    assert map_odoo_invoice({"id": 3}, lines=[]).line_items == []
    assert map_odoo_invoice({"id": 3}).line_items == []


def test_decimal_precision_and_monetary_edge_cases_are_not_float_rounded():
    invoice = map_zoho_books_invoice({
        "invoice_id": "precision", "sub_total": "0.10000000000000000001",
        "tax_total": "-0.005", "total": "0.09500000000000000001", "balance": "0.00000000000000000001",
    })
    assert invoice.subtotal == Decimal("0.10000000000000000001")
    assert invoice.tax_amount == Decimal("-0.005")
    assert invoice.total_amount == Decimal("0.09500000000000000001")
    assert invoice.amount_paid == Decimal("0.095")
    assert invoice.balance_due == Decimal("0.00000000000000000001")


@pytest.mark.parametrize("unknown", ["mystery", "archived", "PAIDISH"])
def test_unknown_provider_statuses_remain_unknown(unknown):
    zoho = map_zoho_books_invoice({"invoice_id": "z", "status": unknown, "total": "0", "balance": "0"})
    odoo = map_odoo_invoice({"id": 4, "state": unknown, "payment_state": unknown, "amount_total": "0", "amount_residual": "0"})
    assert zoho.document_status is DocumentStatus.UNKNOWN
    assert zoho.payment_status is PaymentStatus.UNKNOWN
    assert odoo.document_status is DocumentStatus.UNKNOWN
    assert odoo.payment_status is PaymentStatus.UNKNOWN
