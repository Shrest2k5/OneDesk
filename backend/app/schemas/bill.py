from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.invoice import DocumentStatus, PaymentStatus


class BillLineItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    product_id: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    subtotal: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    account_id: Optional[str] = None
    tax_details: Optional[Any] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)


class StandardBill(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: str
    bill_id: str
    bill_number: Optional[str] = None
    reference_number: Optional[str] = None
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    vendor: Optional[Any] = None
    bill_date: Optional[date] = None
    due_date: Optional[date] = None
    document_status: DocumentStatus = DocumentStatus.UNKNOWN
    payment_status: PaymentStatus = PaymentStatus.UNKNOWN
    currency_code: Optional[str] = None
    currency_symbol: Optional[str] = None
    exchange_rate: Optional[Decimal] = None
    subtotal: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    amount_paid: Optional[Decimal] = None
    balance_due: Optional[Decimal] = None
    line_items: List[BillLineItem] = Field(default_factory=list)
    attachments: List[Any] = Field(default_factory=list)
    notes: Optional[Any] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)
    raw_payload: Dict[str, Any] = Field(default_factory=dict)
    source_created_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None


class StandardizedBillsResponse(BaseModel):
    data: List[StandardBill]
    pagination: Dict[str, Any]

