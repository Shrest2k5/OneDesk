from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class DocumentStatus(str, Enum):
    DRAFT = "draft"
    ISSUED = "issued"
    POSTED = "posted"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class PaymentStatus(str, Enum):
    UNPAID = "unpaid"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    IN_PAYMENT = "in_payment"
    UNKNOWN = "unknown"


class InvoiceLineItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    product_id: Optional[str] = None
    description: Optional[str] = None
    quantity: Decimal = Decimal("0")
    unit_price: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    subtotal: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    total_amount: Decimal = Decimal("0")
    account_id: Optional[str] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)


class StandardInvoice(BaseModel):
    """Provider-independent invoice contract.

    Decimal fields are intentionally kept as Decimal in Python and serialized
    by Pydantic as strings, avoiding floating-point monetary loss.
    """

    model_config = ConfigDict(extra="allow")

    invoice_id: str
    external_id: str
    invoice_number: Optional[str] = None
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    document_status: DocumentStatus = DocumentStatus.UNKNOWN
    payment_status: PaymentStatus = PaymentStatus.UNKNOWN
    currency_code: Optional[str] = None
    subtotal: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")
    total_amount: Decimal = Decimal("0")
    amount_paid: Decimal = Decimal("0")
    balance_due: Decimal = Decimal("0")
    line_items: List[InvoiceLineItem] = Field(default_factory=list)
    provider_fields: Dict[str, Any] = Field(default_factory=dict)
    raw_payload: Dict[str, Any] = Field(default_factory=dict)
    source_created_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None


class StandardizedInvoicesResponse(BaseModel):
    data: List[StandardInvoice]
    pagination: Dict[str, Any]
