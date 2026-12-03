from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional

from app.schemas.invoice import (
    DocumentStatus,
    InvoiceLineItem,
    PaymentStatus,
    StandardInvoice,
)


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value if value is not None else "0"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _date(value: Any) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _status(value: Any) -> DocumentStatus:
    return {
        "draft": DocumentStatus.DRAFT,
        "sent": DocumentStatus.ISSUED,
        "overdue": DocumentStatus.ISSUED,
        "posted": DocumentStatus.POSTED,
        "cancel": DocumentStatus.CANCELLED,
        "cancelled": DocumentStatus.CANCELLED,
        "void": DocumentStatus.CANCELLED,
        # Zoho Books uses document status for payment terminal states too.
        # They still represent an issued invoice at the document level.
        "paid": DocumentStatus.ISSUED,
        "partially_paid": DocumentStatus.ISSUED,
    }.get(str(value or "").casefold(), DocumentStatus.UNKNOWN)


def _payment_status(value: Any, balance: Decimal, total: Optional[Decimal] = None) -> PaymentStatus:
    if value is None:
        return PaymentStatus.UNKNOWN
    mapped = {
        "paid": PaymentStatus.PAID,
        "partially_paid": PaymentStatus.PARTIALLY_PAID,
        "partial": PaymentStatus.PARTIALLY_PAID,
        "not_paid": PaymentStatus.UNPAID,
        "in_payment": PaymentStatus.IN_PAYMENT,
        "sent": PaymentStatus.UNPAID,
        "overdue": PaymentStatus.UNPAID,
    }.get(str(value or "").casefold())
    if mapped:
        return mapped
    return PaymentStatus.UNKNOWN


def _line_items(items: Iterable[Dict[str, Any]], odoo: bool = False) -> list[InvoiceLineItem]:
    result = []
    for item in items or []:
        product = item.get("product_id")
        product_id = product[0] if isinstance(product, (list, tuple)) and product else product
        result.append(InvoiceLineItem(
            external_id=str(item.get("id", item.get("line_item_id"))) if item.get("id", item.get("line_item_id")) is not None else None,
            product_id=str(product_id if product_id is not None else item.get("item_id")) if (product_id is not None or item.get("item_id") is not None) else None,
            description=item.get("name") or item.get("description") or item.get("product_name"),
            quantity=_decimal(item.get("quantity")),
            unit_price=_decimal(item.get("price_unit", item.get("rate"))),
            discount_amount=_decimal(item.get("discount_amount", item.get("discount"))),
            subtotal=_decimal(item.get("price_subtotal", item.get("sub_total", item.get("subtotal")))),
            tax_amount=_decimal(item.get("tax_amount", item.get("tax_total"))),
            total_amount=_decimal(item.get("price_total", item.get("total", item.get("price_subtotal")))),
            account_id=str(item.get("account_id")) if item.get("account_id") is not None else None,
            provider_fields=dict(item),
        ))
    return result


def map_zoho_books_invoice(payload: Dict[str, Any]) -> StandardInvoice:
    invoice_id = payload.get("invoice_id", payload.get("id"))
    if invoice_id is None:
        raise ValueError("Zoho Books invoice is missing invoice_id")
    total = _decimal(payload.get("total", payload.get("total_amount")))
    balance = _decimal(payload.get("balance", payload.get("balance_due")))
    paid = _decimal(payload.get("amount_paid")) if payload.get("amount_paid") is not None else total - balance
    return StandardInvoice(
        invoice_id=str(invoice_id), external_id=str(invoice_id),
        invoice_number=payload.get("invoice_number"),
        customer_id=str(payload["customer_id"]) if payload.get("customer_id") is not None else None,
        customer_name=payload.get("customer_name"), invoice_date=_date(payload.get("date", payload.get("invoice_date"))),
        due_date=_date(payload.get("due_date")), document_status=_status(payload.get("status")),
        payment_status=_payment_status(
            payload.get("payment_status") if "payment_status" in payload else
            (payload.get("status") if str(payload.get("status") or "").casefold() in {"sent", "overdue", "paid", "partially_paid"} else None),
            balance,
            total,
        ),
        currency_code=payload.get("currency_code"), subtotal=_decimal(payload.get("sub_total", payload.get("subtotal"))),
        tax_amount=_decimal(payload.get("tax_total", payload.get("tax_amount"))), total_amount=total,
        amount_paid=paid, balance_due=balance, line_items=_line_items(payload.get("line_items", [])),
        provider_fields={k: v for k, v in payload.items() if k not in {"id", "invoice_id", "invoice_number", "customer_id", "customer_name", "date", "invoice_date", "due_date", "status", "currency_code", "sub_total", "subtotal", "tax_total", "tax_amount", "total", "total_amount", "amount_paid", "balance", "balance_due", "line_items"}},
        raw_payload=payload, source_created_at=_datetime(payload.get("created_time")), source_updated_at=_datetime(payload.get("last_modified_time")),
    )


def map_odoo_invoice(payload: Dict[str, Any], lines: Optional[list[Dict[str, Any]]] = None) -> StandardInvoice:
    invoice_id = payload.get("id")
    if invoice_id is None:
        raise ValueError("Odoo invoice is missing id")
    partner = payload.get("partner_id") or payload.get("customer")
    currency = payload.get("currency_id")
    if currency is None and payload.get("currency_code"):
        currency = {"name": payload.get("currency_code")}
    customer_id = partner.get("id") if isinstance(partner, dict) else (partner[0] if isinstance(partner, (list, tuple)) and partner else None)
    customer_name = partner.get("name") if isinstance(partner, dict) else (partner[1] if isinstance(partner, (list, tuple)) and len(partner) > 1 else None)
    currency_code = currency.get("name") if isinstance(currency, dict) else (currency[1] if isinstance(currency, (list, tuple)) and len(currency) > 1 else None)
    total = _decimal(payload.get("amount_total", payload.get("total")))
    balance = _decimal(payload.get("amount_residual", payload.get("balance_due")))
    return StandardInvoice(
        invoice_id=str(invoice_id), external_id=str(invoice_id),
        invoice_number=payload.get("name") or payload.get("invoice_number") or f"INV-{invoice_id}", customer_id=str(customer_id) if customer_id is not None else None,
        customer_name=customer_name, invoice_date=_date(payload.get("invoice_date", payload.get("date"))), due_date=_date(payload.get("invoice_date_due")),
        document_status=_status(payload.get("state", payload.get("status"))), payment_status=_payment_status(payload.get("payment_state"), balance, total),
        currency_code=currency_code, subtotal=_decimal(payload.get("amount_untaxed", payload.get("subtotal"))), tax_amount=_decimal(payload.get("amount_tax", payload.get("tax_amount"))),
        total_amount=total, amount_paid=_decimal(payload.get("amount_paid", total - balance)), balance_due=balance, line_items=_line_items(lines if lines is not None else payload.get("line_items", []), odoo=True),
        provider_fields={k: v for k, v in payload.items() if k not in {"id", "name", "partner_id", "invoice_date", "date", "invoice_date_due", "state", "payment_state", "currency_id", "amount_untaxed", "amount_tax", "amount_total", "amount_residual"}},
        raw_payload=payload, source_created_at=_datetime(payload.get("create_date", payload.get("created_at"))), source_updated_at=_datetime(payload.get("write_date", payload.get("updated_at"))),
    )
