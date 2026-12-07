from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional

from app.integrations.normalization.bills import _many2one, _odoo_optional
from app.integrations.normalization.invoices import _status
from app.schemas.credit_note import (
    CreditNoteAllocation, CreditNoteLineItem, CreditNotePartyType,
    CreditNoteLink, DocumentStatus, SettlementStatus, StandardCreditNote,
)


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool) or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _date(value: Any) -> Optional[date]:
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
    if not value or value is False:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _line_items(items: Any) -> list[CreditNoteLineItem]:
    if not isinstance(items, (list, tuple)):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        product_id, _ = _many2one(item.get("product_id"))
        external = item.get("id", item.get("line_item_id"))
        known = {"id", "line_item_id", "product_id", "item_id", "name", "description", "product_name", "quantity", "price_unit", "rate", "discount_amount", "discount", "price_subtotal", "sub_total", "subtotal", "tax_amount", "tax_total", "price_total", "total", "account_id", "tax_ids", "tax_details"}
        result.append(CreditNoteLineItem(
            external_id=str(external) if external is not None and external is not False else None,
            product_id=product_id or (str(item["item_id"]) if item.get("item_id") is not None and item.get("item_id") is not False else None),
            description=_odoo_optional(item.get("name")) or _odoo_optional(item.get("description")) or _odoo_optional(item.get("product_name")),
            quantity=_decimal(item.get("quantity")), unit_price=_decimal(item.get("price_unit", item.get("rate"))),
            discount_amount=_decimal(item.get("discount_amount", item.get("discount"))),
            subtotal=_decimal(item.get("price_subtotal", item.get("sub_total", item.get("subtotal")))),
            tax_amount=_decimal(item.get("tax_amount", item.get("tax_total"))),
            total_amount=_decimal(item.get("price_total", item.get("total"))),
            account_id=str(item["account_id"]) if item.get("account_id") is not None and item.get("account_id") is not False else None,
            tax_details=_odoo_optional(item.get("tax_details", item.get("tax_ids"))),
            provider_fields={k: v for k, v in item.items() if k not in known},
        ))
    return result


def _allocation_items(items: Any) -> list[CreditNoteAllocation]:
    if not isinstance(items, (list, tuple)):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        target_id = item.get("bill_id") or item.get("invoice_id") or item.get("document_id") or item.get("id")
        result.append(CreditNoteAllocation(
            external_id=str(item["id"]) if item.get("id") is not None else None,
            target_document_type="bill" if item.get("bill_id") is not None else "invoice" if item.get("invoice_id") is not None else None,
            target_document_id=str(target_id) if target_id is not None else None,
            target_document_number=item.get("bill_number") or item.get("invoice_number"),
            allocation_date=_date(item.get("date")), amount=_decimal(item.get("amount")),
            provider_fields=dict(item),
        ))
    return result


def map_zoho_books_vendor_credit(payload: Dict[str, Any]) -> StandardCreditNote:
    credit_id = payload.get("vendor_credit_id", payload.get("id"))
    if credit_id is None:
        raise ValueError("Zoho Books vendor credit is missing vendor_credit_id")
    known = {"id", "vendor_credit_id", "vendor_credit_number", "number", "reference_number", "vendor_id", "vendor_name", "date", "status", "currency_code", "currency_symbol", "currency_id", "sub_total", "subtotal", "tax_total", "tax", "tax_amount", "total", "total_amount", "balance", "balance_due", "line_items", "bills_credited", "vendor_credit_bills", "payments", "created_time", "last_modified_time"}
    status = payload.get("status")
    allocations = _allocation_items(payload.get("bills_credited", payload.get("vendor_credit_bills")))
    return StandardCreditNote(
        credit_note_id=str(credit_id), external_id=str(credit_id),
        credit_note_number=payload.get("vendor_credit_number", payload.get("number")), reference_number=payload.get("reference_number"),
        party_type=CreditNotePartyType.VENDOR, provider_document_type="vendor_credit",
        party_id=str(payload["vendor_id"]) if payload.get("vendor_id") is not None else None, party_name=payload.get("vendor_name"),
        credit_note_date=_date(payload.get("date")), document_status=_status(status), provider_status=status,
        currency_code=payload.get("currency_code"), currency_symbol=payload.get("currency_symbol"), currency_id=str(payload["currency_id"]) if payload.get("currency_id") is not None else None,
        subtotal=_decimal(payload.get("sub_total", payload.get("subtotal"))), tax_amount=_decimal(payload.get("tax_total", payload.get("tax_amount", payload.get("tax")))),
        total_amount=_decimal(payload.get("total", payload.get("total_amount"))), balance_due=_decimal(payload.get("balance", payload.get("balance_due"))),
        allocations=allocations, line_items=_line_items(payload.get("line_items")),
        provider_fields={k: v for k, v in payload.items() if k not in known}, raw_data=payload,
        source_created_at=_datetime(payload.get("created_time")), source_updated_at=_datetime(payload.get("last_modified_time")),
    )


def map_zoho_books_customer_credit_note(payload: Dict[str, Any]) -> StandardCreditNote:
    credit_id = payload.get("creditnote_id", payload.get("credit_note_id", payload.get("id")))
    if credit_id is None:
        raise ValueError("Zoho Books customer credit note is missing creditnote_id")
    known = {"id", "creditnote_id", "credit_note_id", "creditnote_number", "credit_note_number", "number", "reference_number", "customer_id", "customer_name", "date", "status", "currency_code", "currency_symbol", "currency_id", "sub_total", "subtotal", "tax_total", "tax", "tax_amount", "total", "total_amount", "balance", "balance_due", "line_items", "invoices", "created_time", "last_modified_time"}
    status = payload.get("status")
    return StandardCreditNote(
        credit_note_id=str(credit_id), external_id=str(credit_id),
        credit_note_number=payload.get("creditnote_number", payload.get("credit_note_number", payload.get("number"))), reference_number=payload.get("reference_number"),
        party_type=CreditNotePartyType.CUSTOMER, provider_document_type="credit_note",
        party_id=str(payload["customer_id"]) if payload.get("customer_id") is not None else None, party_name=payload.get("customer_name"),
        credit_note_date=_date(payload.get("date")), document_status=_status(status), provider_status=status,
        currency_code=payload.get("currency_code"), currency_symbol=payload.get("currency_symbol"), currency_id=str(payload["currency_id"]) if payload.get("currency_id") is not None else None,
        subtotal=_decimal(payload.get("sub_total", payload.get("subtotal"))), tax_amount=_decimal(payload.get("tax_total", payload.get("tax_amount", payload.get("tax")))),
        total_amount=_decimal(payload.get("total", payload.get("total_amount"))), balance_due=_decimal(payload.get("balance", payload.get("balance_due"))),
        linked_documents=[CreditNoteLink(external_id=str(item.get("invoice_id")), document_type="invoice", document_number=item.get("invoice_number"), relationship="applied_to", provider_fields=dict(item)) for item in (payload.get("invoices") or []) if isinstance(item, dict) and item.get("invoice_id") is not None],
        line_items=_line_items(payload.get("line_items")), provider_fields={k: v for k, v in payload.items() if k not in known}, raw_data=payload,
        source_created_at=_datetime(payload.get("created_time")), source_updated_at=_datetime(payload.get("last_modified_time")),
    )


def map_odoo_credit_note(payload: Dict[str, Any], lines: Optional[Iterable[Dict[str, Any]]] = None) -> StandardCreditNote:
    credit_id = payload.get("id")
    if credit_id is None:
        raise ValueError("Odoo credit note is missing id")
    partner_id, partner_name = _many2one(payload.get("partner_id"))
    currency_id, currency_code = _many2one(payload.get("currency_id"))
    move_type = _odoo_optional(payload.get("move_type"))
    party_type = CreditNotePartyType.CUSTOMER if move_type == "out_refund" else CreditNotePartyType.VENDOR if move_type == "in_refund" else None
    reversed_id, reversed_name = _many2one(payload.get("reversed_entry_id"))
    known = {"id", "name", "ref", "move_type", "partner_id", "currency_id", "invoice_date", "date", "state", "payment_state", "amount_untaxed", "amount_tax", "amount_total", "amount_residual", "invoice_origin", "reversed_entry_id", "line_items", "create_date", "write_date"}
    payment_state = _odoo_optional(payload.get("payment_state"))
    settlement = {"paid": SettlementStatus.SETTLED, "partial": SettlementStatus.PARTIALLY_SETTLED, "in_payment": SettlementStatus.IN_PAYMENT, "not_paid": SettlementStatus.UNSETTLED}.get(payment_state, SettlementStatus.UNKNOWN)
    return StandardCreditNote(
        credit_note_id=str(credit_id), external_id=str(credit_id), credit_note_number=_odoo_optional(payload.get("name")), reference_number=_odoo_optional(payload.get("ref")),
        party_type=party_type, provider_document_type=move_type, party_id=partner_id, party_name=partner_name, party=_odoo_optional(payload.get("partner_id")),
        credit_note_date=_date(payload.get("invoice_date", payload.get("date"))), document_status=_status(payload.get("state")), provider_status=_odoo_optional(payload.get("state")),
        settlement_status=settlement, provider_payment_state=payment_state, currency_id=currency_id, currency_code=currency_code or _odoo_optional(payload.get("currency_code")),
        subtotal=_decimal(payload.get("amount_untaxed", payload.get("subtotal"))), tax_amount=_decimal(payload.get("amount_tax", payload.get("tax_amount"))), total_amount=_decimal(payload.get("amount_total", payload.get("total"))), balance_due=_decimal(payload.get("amount_residual", payload.get("balance_due"))),
        source_document=_odoo_optional(payload.get("invoice_origin")), reversed_document_id=reversed_id,
        linked_documents=[CreditNoteLink(external_id=reversed_id, document_type="invoice_or_bill", document_number=reversed_name, relationship="reverses")] if reversed_id else [],
        line_items=_line_items(lines if lines is not None else payload.get("line_items")),
        provider_fields={k: v for k, v in payload.items() if k not in known}, raw_data=payload,
        source_created_at=_datetime(payload.get("create_date")), source_updated_at=_datetime(payload.get("write_date")),
    )
