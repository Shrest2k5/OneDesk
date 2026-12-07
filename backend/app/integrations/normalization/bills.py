from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional

from app.schemas.bill import BillLineItem, StandardBill
from app.schemas.invoice import DocumentStatus, PaymentStatus


def _odoo_optional(value: Any) -> Any:
    """Odoo uses JSON false for empty nullable fields; retain real booleans."""
    return None if value is False else value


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
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _many2one(value: Any) -> tuple[Optional[str], Optional[str]]:
    value = _odoo_optional(value)
    if isinstance(value, dict):
        return (str(value["id"]) if value.get("id") is not None else None, _odoo_optional(value.get("name")))
    if isinstance(value, (list, tuple)):
        return (str(value[0]) if value and value[0] is not None and value[0] is not False else None, _odoo_optional(value[1]) if len(value) > 1 else None)
    return (str(value) if value is not None else None, None)


def _document_status(value: Any) -> DocumentStatus:
    return {"draft": DocumentStatus.DRAFT, "posted": DocumentStatus.POSTED,
            "cancel": DocumentStatus.CANCELLED, "cancelled": DocumentStatus.CANCELLED,
            "void": DocumentStatus.CANCELLED, "sent": DocumentStatus.ISSUED,
            "overdue": DocumentStatus.ISSUED, "paid": DocumentStatus.ISSUED,
            "partially_paid": DocumentStatus.ISSUED}.get(str(value or "").casefold(), DocumentStatus.UNKNOWN)


def _payment_status(value: Any) -> PaymentStatus:
    return {"paid": PaymentStatus.PAID, "partially_paid": PaymentStatus.PARTIALLY_PAID,
            "partial": PaymentStatus.PARTIALLY_PAID, "not_paid": PaymentStatus.UNPAID,
            "unpaid": PaymentStatus.UNPAID, "in_payment": PaymentStatus.IN_PAYMENT,
            "sent": PaymentStatus.UNPAID, "overdue": PaymentStatus.UNPAID}.get(
                str(value or "").casefold(), PaymentStatus.UNKNOWN)


def _line_items(items: Any) -> list[BillLineItem]:
    if not isinstance(items, (list, tuple)):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        product_id, _ = _many2one(item.get("product_id"))
        external = item.get("id", item.get("line_item_id"))
        known = {"id", "line_item_id", "product_id", "item_id", "name", "description", "product_name",
                 "quantity", "price_unit", "rate", "discount_amount", "discount", "price_subtotal",
                 "sub_total", "subtotal", "tax_amount", "tax_total", "price_total", "total", "account_id", "tax_ids", "tax_details"}
        result.append(BillLineItem(
            external_id=str(external) if external is not None else None,
            product_id=product_id or (str(item["item_id"]) if item.get("item_id") is not None else None),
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


def map_zoho_books_bill_to_standard_bill(payload: Dict[str, Any]) -> StandardBill:
    bill_id = payload.get("bill_id", payload.get("id"))
    if bill_id is None:
        raise ValueError("Zoho Books bill is missing bill_id")
    status = payload.get("status")
    known = {"id", "bill_id", "bill_number", "number", "reference_number", "vendor_id", "vendor_name", "date", "bill_date", "due_date", "status", "payment_status", "currency_code", "currency_symbol", "exchange_rate", "sub_total", "subtotal", "tax_total", "tax", "tax_amount", "discount", "discount_amount", "total", "total_amount", "amount_paid", "balance", "balance_due", "line_items", "attachments", "notes", "created_time", "last_modified_time"}
    return StandardBill(
        external_id=str(bill_id), bill_id=str(bill_id), bill_number=payload.get("bill_number", payload.get("number")),
        reference_number=payload.get("reference_number"), vendor_id=str(payload["vendor_id"]) if payload.get("vendor_id") is not None else None,
        vendor_name=payload.get("vendor_name"), bill_date=_date(payload.get("date", payload.get("bill_date"))), due_date=_date(payload.get("due_date")),
        document_status=_document_status(status), payment_status=_payment_status(payload.get("payment_status", status)),
        currency_code=payload.get("currency_code"), currency_symbol=payload.get("currency_symbol"), exchange_rate=_decimal(payload.get("exchange_rate")),
        subtotal=_decimal(payload.get("sub_total", payload.get("subtotal"))), tax_amount=_decimal(payload.get("tax_total", payload.get("tax_amount", payload.get("tax")))),
        discount_amount=_decimal(payload.get("discount_amount", payload.get("discount"))), total_amount=_decimal(payload.get("total", payload.get("total_amount"))),
        amount_paid=_decimal(payload.get("amount_paid")), balance_due=_decimal(payload.get("balance", payload.get("balance_due"))),
        line_items=_line_items(payload.get("line_items")), attachments=payload.get("attachments") if isinstance(payload.get("attachments"), list) else [], notes=payload.get("notes"),
        created_at=_datetime(payload.get("created_at", payload.get("created_time"))), updated_at=_datetime(payload.get("updated_at", payload.get("last_modified_time"))),
        provider_fields={"source_document_status": status, "source_payment_status": payload.get("payment_status", status), **{k: v for k, v in payload.items() if k not in known}}, raw_payload=payload,
        source_created_at=_datetime(payload.get("created_time")), source_updated_at=_datetime(payload.get("last_modified_time")),
    )


def map_odoo_bill_to_standard_bill(payload: Dict[str, Any], lines: Optional[Iterable[Dict[str, Any]]] = None) -> StandardBill:
    bill_id = payload.get("id", payload.get("bill_id"))
    if bill_id is None:
        raise ValueError("Odoo bill is missing id")
    partner = _odoo_optional(payload.get("partner_id", payload.get("vendor")))
    vendor_id, vendor_name = _many2one(partner)
    if not vendor_id and payload.get("vendor_id") is not None:
        vendor_id = str(payload["vendor_id"])
    vendor_name = vendor_name or _odoo_optional(payload.get("vendor_name"))
    currency_id, currency_name = _many2one(payload.get("currency_id"))
    total = _decimal(payload.get("amount_total", payload.get("total")))
    residual = _decimal(payload.get("amount_residual", payload.get("balance_due")))
    amount_paid = _decimal(payload.get("amount_paid"))
    if amount_paid is None and total is not None and residual is not None:
        amount_paid = total - residual
    raw_lines = lines if lines is not None else payload.get("line_items", [])
    known = {"id", "bill_id", "name", "bill_number", "ref", "reference_number", "partner_id", "vendor_id", "vendor_name", "vendor", "invoice_date", "bill_date", "date", "invoice_date_due", "due_date", "state", "status", "payment_state", "currency_id", "currency_code", "amount_untaxed", "subtotal", "amount_tax", "tax_amount", "amount_total", "total", "amount_residual", "balance_due", "amount_paid", "line_items", "create_date", "created_at", "write_date", "updated_at", "move_type"}
    return StandardBill(
        external_id=str(bill_id), bill_id=str(bill_id), bill_number=_odoo_optional(payload.get("name", payload.get("bill_number"))), reference_number=_odoo_optional(payload.get("ref", payload.get("reference_number"))),
        vendor_id=vendor_id, vendor_name=vendor_name, vendor=partner, bill_date=_date(payload.get("invoice_date", payload.get("bill_date", payload.get("date")))), due_date=_date(payload.get("invoice_date_due", payload.get("due_date"))),
        document_status=_document_status(payload.get("state", payload.get("status"))), payment_status=_payment_status(payload.get("payment_state")), currency_code=currency_name or payload.get("currency_code"), currency_symbol=None, exchange_rate=_decimal(payload.get("exchange_rate")),
        subtotal=_decimal(payload.get("amount_untaxed", payload.get("subtotal"))), tax_amount=_decimal(payload.get("amount_tax", payload.get("tax_amount"))), discount_amount=_decimal(payload.get("discount_amount")), total_amount=total, amount_paid=amount_paid, balance_due=residual,
        line_items=_line_items(raw_lines), attachments=payload.get("attachments") if isinstance(payload.get("attachments"), list) else [], notes=_odoo_optional(payload.get("notes")), created_at=_datetime(payload.get("create_date", payload.get("created_at"))), updated_at=_datetime(payload.get("write_date", payload.get("updated_at"))),
        provider_fields={"source_document_status": payload.get("state", payload.get("status")), "source_payment_status": payload.get("payment_state"), **{k: v for k, v in payload.items() if k not in known}}, raw_payload=payload, source_created_at=_datetime(payload.get("create_date", payload.get("created_at"))), source_updated_at=_datetime(payload.get("write_date", payload.get("updated_at"))),
    )
