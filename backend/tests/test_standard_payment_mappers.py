from datetime import date
from decimal import Decimal

import pytest

from app.integrations.normalization.payments import (
    map_odoo_payment,
    map_zoho_books_customer_payment,
    map_zoho_books_vendor_payment,
)
from app.schemas.payment import PaymentDirection, PaymentPartyType, PaymentSettlementStatus


def test_zoho_customer_receipt_maps_direction_party_amount_currency_and_invoice_allocation():
    payload = {"payment_id": "cp-1", "payment_number": "CP-1", "customer_id": 7, "customer_name": "Customer", "date": "2026-01-02", "status": "paid", "currency_code": "USD", "amount": "100.000000000000000001", "payment_mode": "bank_transfer", "invoices": [{"invoice_id": "inv-1", "invoice_number": "INV-1", "amount": "40.00"}], "custom": True}
    payment = map_zoho_books_customer_payment(payload)
    assert payment.direction is PaymentDirection.INBOUND and payment.party_type is PaymentPartyType.CUSTOMER
    assert payment.amount == Decimal("100.000000000000000001") and payment.currency_code == "USD"
    assert payment.payment_date == date(2026, 1, 2) and payment.payment_method == "bank_transfer"
    assert payment.allocations[0].document_id == "inv-1" and payment.allocations[0].allocated_amount == Decimal("40.00")
    assert payment.refunds == [] and payment.provider_fields["custom"] is True and payment.raw_data == payload


def test_zoho_vendor_payment_maps_bill_relationships_without_unallocated_inference():
    payment = map_zoho_books_vendor_payment({"payment_id": "vp-1", "vendor_id": "v-1", "vendor_name": "Vendor", "date": "2026-02-01", "status": "sent", "amount": "20.25", "bills": [{"bill_id": "bill-1"}]})
    assert payment.direction is PaymentDirection.OUTBOUND and payment.party_type is PaymentPartyType.VENDOR
    assert payment.allocations[0].document_type == "bill" and payment.allocations[0].document_id == "bill-1"
    assert payment.amount_allocated is None and payment.amount_unallocated is None


def test_odoo_inbound_payment_maps_reconciled_invoice_ids_without_currency_fallback():
    payload = {"id": 42, "name": "PAY/42", "payment_type": "inbound", "partner_type": "customer", "partner_id": [9, "Customer"], "amount": "75.50", "currency_id": False, "date": "2026-03-01", "state": "reconciled", "payment_reference": False, "is_reconciled": True, "reconciled_invoice_ids": [101], "reconciled_bill_ids": [], "custom": "kept"}
    payment = map_odoo_payment(payload)
    assert payment.direction is PaymentDirection.INBOUND and payment.party_type is PaymentPartyType.CUSTOMER
    assert payment.currency_code is None and payment.currency_id is None and payment.reference_number is None
    assert payment.settlement_status is PaymentSettlementStatus.SETTLED
    assert payment.allocations[0].document_id == "101" and payment.provider_fields["custom"] == "kept"


def test_odoo_outbound_payment_maps_supplier_and_bill_ids():
    payment = map_odoo_payment({"id": 43, "payment_type": "outbound", "partner_type": "supplier", "partner_id": [10, "Supplier"], "amount": "12.34", "currency_id": [2, "EUR"], "date": "2026-04-01", "state": "posted", "reconciled_bill_ids": [202]})
    assert payment.direction is PaymentDirection.OUTBOUND and payment.party_type is PaymentPartyType.VENDOR
    assert payment.currency_code == "EUR" and payment.allocations[0].document_id == "202"


def test_missing_and_malformed_values_are_safe():
    zoho = map_zoho_books_customer_payment({"payment_id": "z", "date": "bad", "amount": "bad", "currency_code": False, "invoices": "bad"})
    odoo = map_odoo_payment({"id": 1, "payment_type": "inbound", "partner_id": False, "currency_id": False, "amount": "bad", "date": False})
    assert zoho.payment_date is None and zoho.amount is None and zoho.currency_code is None and zoho.allocations == []
    assert odoo.party_id is None and odoo.payment_date is None and odoo.amount is None and odoo.currency_code is None


def test_invalid_identifiers_and_direction_raise():
    with pytest.raises(ValueError):
        map_zoho_books_customer_payment({})
    with pytest.raises(ValueError):
        map_odoo_payment({"id": 1, "payment_type": "unknown"})
