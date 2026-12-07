from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.payment import (
    PaymentDirection,
    PaymentDocumentStatus,
    PaymentPartyType,
    PaymentSettlementStatus,
    StandardPayment,
    StandardPaymentAllocation,
    StandardPaymentRefund,
)


def zoho_customer_payment_fixture() -> dict:
    return {
        "payment_id": "zoho-cp-1",
        "payment_number": "CP-1001",
        "customer_id": "customer-7",
        "customer_name": "Acme Customer",
        "date": "2026-11-01",
        "status": "sent",
        "currency_code": "USD",
        "amount": "100.000000000000000001",
        "invoices": [{"invoice_id": "inv-1", "amount": "40.00"}],
        "payment_mode": "bank_transfer",
    }


def odoo_vendor_payment_fixture() -> dict:
    return {
        "id": 42,
        "name": "PAY/2026/0042",
        "payment_type": "outbound",
        "partner_type": "supplier",
        "partner_id": [9, "Odoo Vendor"],
        "amount": "250.25",
        "currency_id": [2, "EUR"],
        "date": "2026-12-02",
        "state": "reconciled",
        "payment_reference": False,
        "reconciled_bill_ids": [101],
    }


def test_zoho_fixture_maps_to_payment_contract_without_inventing_allocation_totals():
    raw = zoho_customer_payment_fixture()
    payment = StandardPayment(
        payment_id=raw["payment_id"],
        external_id=raw["payment_id"],
        payment_number=raw["payment_number"],
        direction=PaymentDirection.INBOUND,
        party_type=PaymentPartyType.CUSTOMER,
        party_id=raw["customer_id"],
        party_name=raw["customer_name"],
        payment_date=date.fromisoformat(raw["date"]),
        document_status=PaymentDocumentStatus.POSTED,
        settlement_status=PaymentSettlementStatus.UNKNOWN,
        currency_code=raw["currency_code"],
        amount=Decimal(raw["amount"]),
        payment_method=raw["payment_mode"],
        provider_fields={"invoices": raw["invoices"]},
        raw_data=raw,
    )
    assert payment.amount == Decimal("100.000000000000000001")
    assert payment.amount_allocated is None
    assert payment.amount_unallocated is None
    assert payment.refunds == []
    assert payment.raw_data == raw
    assert payment.provider_fields["invoices"] == raw["invoices"]


def test_odoo_fixture_handles_false_and_reconciliation_separately():
    raw = odoo_vendor_payment_fixture()
    payment = StandardPayment(
        payment_id=str(raw["id"]),
        external_id=str(raw["id"]),
        payment_number=raw["name"],
        direction=PaymentDirection.OUTBOUND,
        party_type=PaymentPartyType.VENDOR,
        party_id=str(raw["partner_id"][0]),
        party_name=raw["partner_id"][1],
        payment_date=date.fromisoformat(raw["date"]),
        document_status=PaymentDocumentStatus.RECONCILED,
        provider_status=raw["state"],
        settlement_status=PaymentSettlementStatus.SETTLED,
        currency_code=raw["currency_id"][1],
        currency_id=str(raw["currency_id"][0]),
        amount=Decimal(raw["amount"]),
        reference_number=raw["payment_reference"],
        provider_fields={"reconciled_bill_ids": raw["reconciled_bill_ids"]},
        raw_data=raw,
    )
    assert payment.reference_number is None
    assert payment.party_type is PaymentPartyType.VENDOR
    assert payment.direction is PaymentDirection.OUTBOUND
    assert payment.document_status is PaymentDocumentStatus.RECONCILED
    assert payment.settlement_status is PaymentSettlementStatus.SETTLED


def test_allocations_and_refunds_are_separate_child_objects():
    allocation = StandardPaymentAllocation(
        external_id="alloc-1",
        document_type="invoice",
        document_id="inv-1",
        allocated_amount=Decimal("12.345678901234567890"),
    )
    refund = StandardPaymentRefund(
        external_id="refund-1",
        amount=Decimal("2.50"),
        currency_code="USD",
        status="completed",
    )
    payment = StandardPayment(
        payment_id="p-1",
        external_id="p-1",
        direction=PaymentDirection.INBOUND,
        allocations=[allocation],
        refunds=[refund],
    )
    assert payment.allocations[0].allocated_amount == Decimal("12.345678901234567890")
    assert payment.refunds[0].amount == Decimal("2.50")
    assert payment.amount_allocated is None
    assert payment.amount_unallocated is None


def test_nullable_source_timestamps_and_provider_fields_are_supported():
    payment = StandardPayment(
        payment_id="p-2",
        external_id="p-2",
        direction="inbound",
        source_created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        source_updated_at=None,
        provider_fields={"custom_field": "preserved"},
    )
    assert payment.source_created_at is not None
    assert payment.source_updated_at is None
    assert payment.provider_fields["custom_field"] == "preserved"


def test_missing_payment_identifier_is_rejected():
    with pytest.raises(ValidationError):
        StandardPayment(direction=PaymentDirection.INBOUND)
