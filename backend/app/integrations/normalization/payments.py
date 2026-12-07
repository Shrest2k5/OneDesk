from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional

from app.schemas.payment import (
    PaymentDirection,
    PaymentDocumentStatus,
    PaymentPartyType,
    PaymentSettlementStatus,
    StandardPayment,
    StandardPaymentAllocation,
)


def _optional(value: Any) -> Any:
    return None if value is False else value


def _decimal(value: Any) -> Optional[Decimal]:
    value = _optional(value)
    if value is None or isinstance(value, bool) or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _date(value: Any) -> Optional[date]:
    value = _optional(value)
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _datetime(value: Any) -> Optional[datetime]:
    value = _optional(value)
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _document_status(value: Any) -> PaymentDocumentStatus:
    value = str(_optional(value) or "").casefold()
    return {
        "draft": PaymentDocumentStatus.DRAFT,
        "posted": PaymentDocumentStatus.POSTED,
        "reconciled": PaymentDocumentStatus.RECONCILED,
        "paid": PaymentDocumentStatus.POSTED,
        "cancel": PaymentDocumentStatus.CANCELLED,
        "cancelled": PaymentDocumentStatus.CANCELLED,
        "void": PaymentDocumentStatus.CANCELLED,
    }.get(value, PaymentDocumentStatus.UNKNOWN)


def _settlement_status(value: Any) -> PaymentSettlementStatus:
    value = str(_optional(value) or "").casefold()
    return {
        "not_paid": PaymentSettlementStatus.UNSETTLED,
        "unpaid": PaymentSettlementStatus.UNSETTLED,
        "sent": PaymentSettlementStatus.UNSETTLED,
        "partial": PaymentSettlementStatus.PARTIALLY_SETTLED,
        "partially_paid": PaymentSettlementStatus.PARTIALLY_SETTLED,
        "in_payment": PaymentSettlementStatus.IN_PAYMENT,
        "paid": PaymentSettlementStatus.SETTLED,
        "reconciled": PaymentSettlementStatus.SETTLED,
    }.get(value, PaymentSettlementStatus.UNKNOWN)


def _allocation_items(items: Any, document_type: Optional[str] = None) -> list[StandardPaymentAllocation]:
    if not isinstance(items, (list, tuple)):
        return []
    result: list[StandardPaymentAllocation] = []
    for item in items:
        if isinstance(item, (str, int)):
            result.append(StandardPaymentAllocation(
                document_type=document_type,
                document_id=str(item),
                provider_fields={"source_value": item},
            ))
            continue
        if not isinstance(item, dict):
            continue
        document_id = item.get("invoice_id") or item.get("bill_id") or item.get("document_id") or item.get("id")
        result.append(StandardPaymentAllocation(
            external_id=str(item["id"]) if item.get("id") is not None and item.get("id") is not False else None,
            document_type=document_type or ("invoice" if item.get("invoice_id") is not None else "bill" if item.get("bill_id") is not None else None),
            document_id=str(document_id) if document_id is not None and document_id is not False else None,
            document_number=_optional(item.get("invoice_number") or item.get("bill_number") or item.get("document_number")),
            allocated_amount=_decimal(item.get("amount", item.get("allocated_amount"))),
            allocation_date=_date(item.get("date", item.get("allocation_date"))),
            provider_fields=dict(item),
        ))
    return result


def map_zoho_books_customer_payment(payload: Dict[str, Any]) -> StandardPayment:
    payment_id = payload.get("payment_id", payload.get("id"))
    if payment_id is None:
        raise ValueError("Zoho Books customer payment is missing payment_id")
    status = _optional(payload.get("status"))
    known = {"id", "payment_id", "payment_number", "reference_number", "customer_id", "customer_name", "date", "transaction_date", "status", "payment_status", "currency_id", "currency_code", "currency_symbol", "amount", "total", "amount_fcy", "amount_bcy", "payment_mode", "payment_method", "invoices", "created_time", "last_modified_time"}
    return StandardPayment(
        payment_id=str(payment_id), external_id=str(payment_id),
        payment_number=_optional(payload.get("payment_number")), reference_number=_optional(payload.get("reference_number")),
        direction=PaymentDirection.INBOUND, party_type=PaymentPartyType.CUSTOMER,
        party_id=str(payload["customer_id"]) if payload.get("customer_id") is not None and payload.get("customer_id") is not False else None,
        party_name=_optional(payload.get("customer_name")), payment_date=_date(payload.get("date", payload.get("transaction_date"))),
        document_status=_document_status(status), provider_status=status,
        settlement_status=_settlement_status(payload.get("payment_status", status)),
        currency_code=_optional(payload.get("currency_code")), currency_symbol=_optional(payload.get("currency_symbol")),
        currency_id=str(payload["currency_id"]) if payload.get("currency_id") is not None and payload.get("currency_id") is not False else None,
        amount=_decimal(payload.get("amount", payload.get("total", payload.get("amount_fcy", payload.get("amount_bcy"))))),
        payment_method=_optional(payload.get("payment_mode", payload.get("payment_method"))),
        allocations=_allocation_items(payload.get("invoices"), "invoice"),
        provider_fields={k: v for k, v in payload.items() if k not in known}, raw_data=payload,
        source_created_at=_datetime(payload.get("created_time")), source_updated_at=_datetime(payload.get("last_modified_time")),
    )


def map_zoho_books_vendor_payment(payload: Dict[str, Any]) -> StandardPayment:
    payment_id = payload.get("payment_id", payload.get("id"))
    if payment_id is None:
        raise ValueError("Zoho Books vendor payment is missing payment_id")
    status = _optional(payload.get("status"))
    known = {"id", "payment_id", "payment_number", "reference_number", "vendor_id", "vendor_name", "date", "transaction_date", "status", "payment_status", "currency_id", "currency_code", "currency_symbol", "amount", "total", "amount_fcy", "amount_bcy", "payment_mode", "payment_method", "bills", "created_time", "last_modified_time"}
    return StandardPayment(
        payment_id=str(payment_id), external_id=str(payment_id),
        payment_number=_optional(payload.get("payment_number")), reference_number=_optional(payload.get("reference_number")),
        direction=PaymentDirection.OUTBOUND, party_type=PaymentPartyType.VENDOR,
        party_id=str(payload["vendor_id"]) if payload.get("vendor_id") is not None and payload.get("vendor_id") is not False else None,
        party_name=_optional(payload.get("vendor_name")), payment_date=_date(payload.get("date", payload.get("transaction_date"))),
        document_status=_document_status(status), provider_status=status,
        settlement_status=_settlement_status(payload.get("payment_status", status)),
        currency_code=_optional(payload.get("currency_code")), currency_symbol=_optional(payload.get("currency_symbol")),
        currency_id=str(payload["currency_id"]) if payload.get("currency_id") is not None and payload.get("currency_id") is not False else None,
        amount=_decimal(payload.get("amount", payload.get("total", payload.get("amount_fcy", payload.get("amount_bcy"))))),
        payment_method=_optional(payload.get("payment_mode", payload.get("payment_method"))),
        allocations=_allocation_items(payload.get("bills"), "bill"),
        provider_fields={k: v for k, v in payload.items() if k not in known}, raw_data=payload,
        source_created_at=_datetime(payload.get("created_time")), source_updated_at=_datetime(payload.get("last_modified_time")),
    )


def _odoo_many2one(value: Any) -> tuple[Optional[str], Optional[str]]:
    value = _optional(value)
    if isinstance(value, dict):
        return (str(value["id"]) if value.get("id") is not None and value.get("id") is not False else None, _optional(value.get("name")))
    if isinstance(value, (list, tuple)):
        return (str(value[0]) if value and value[0] is not None and value[0] is not False else None, _optional(value[1]) if len(value) > 1 else None)
    return (str(value) if value is not None else None, None)


def map_odoo_payment(payload: Dict[str, Any]) -> StandardPayment:
    payment_id = payload.get("id")
    if payment_id is None:
        raise ValueError("Odoo payment is missing id")
    raw_direction = _optional(payload.get("payment_type"))
    direction = PaymentDirection.INBOUND if raw_direction == "inbound" else PaymentDirection.OUTBOUND if raw_direction == "outbound" else None
    if direction is None:
        raise ValueError("Odoo payment has an unsupported payment_type")
    raw_party_type = _optional(payload.get("partner_type"))
    party_type = PaymentPartyType.CUSTOMER if raw_party_type == "customer" else PaymentPartyType.VENDOR if raw_party_type in {"supplier", "vendor"} else None
    party_id, party_name = _odoo_many2one(payload.get("partner_id"))
    currency_id, currency_code = _odoo_many2one(payload.get("currency_id"))
    status = _optional(payload.get("state"))
    reconciled = bool(payload.get("is_reconciled") or payload.get("is_matched"))
    known = {"id", "name", "payment_type", "partner_type", "partner_id", "amount", "currency_id", "currency_code", "date", "state", "payment_reference", "ref", "journal_id", "is_reconciled", "is_matched", "move_id", "reconciled_invoice_ids", "reconciled_bill_ids", "create_date", "write_date"}
    allocations = _allocation_items(payload.get("reconciled_invoice_ids"), "invoice")
    allocations.extend(_allocation_items(payload.get("reconciled_bill_ids"), "bill"))
    return StandardPayment(
        payment_id=str(payment_id), external_id=str(payment_id), payment_number=_optional(payload.get("name")),
        reference_number=_optional(payload.get("payment_reference", payload.get("ref"))), direction=direction,
        party_type=party_type, party_id=party_id, party_name=party_name, payment_date=_date(payload.get("date")),
        document_status=PaymentDocumentStatus.RECONCILED if reconciled else _document_status(status), provider_status=status,
        settlement_status=PaymentSettlementStatus.SETTLED if reconciled else _settlement_status(status),
        currency_code=currency_code or _optional(payload.get("currency_code")), currency_id=currency_id,
        amount=_decimal(payload.get("amount")), journal_id=_odoo_many2one(payload.get("journal_id"))[0],
        allocations=allocations, provider_fields={k: v for k, v in payload.items() if k not in known}, raw_data=payload,
        source_created_at=_datetime(payload.get("create_date")), source_updated_at=_datetime(payload.get("write_date")),
    )
