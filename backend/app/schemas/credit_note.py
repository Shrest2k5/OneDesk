from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.invoice import DocumentStatus


class CreditNotePartyType(str, Enum):
    CUSTOMER = "customer"
    VENDOR = "vendor"


class SettlementStatus(str, Enum):
    UNSETTLED = "unsettled"
    PARTIALLY_SETTLED = "partially_settled"
    SETTLED = "settled"
    IN_PAYMENT = "in_payment"
    UNKNOWN = "unknown"


class RefundStatus(str, Enum):
    NOT_REFUNDED = "not_refunded"
    PARTIALLY_REFUNDED = "partially_refunded"
    REFUNDED = "refunded"
    UNKNOWN = "unknown"


class CreditNoteLineItem(BaseModel):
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


class CreditNoteLink(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    document_type: Optional[str] = None
    document_number: Optional[str] = None
    relationship: Optional[str] = None
    amount: Optional[Decimal] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)


class CreditNoteAllocation(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    target_document_type: Optional[str] = None
    target_document_id: Optional[str] = None
    target_document_number: Optional[str] = None
    allocation_date: Optional[date] = None
    amount: Optional[Decimal] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)


class CreditNoteRefund(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    refund_date: Optional[date] = None
    status: RefundStatus = RefundStatus.UNKNOWN
    amount: Optional[Decimal] = None
    currency_code: Optional[str] = None
    payment_method: Optional[str] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)


class StandardCreditNote(BaseModel):
    model_config = ConfigDict(extra="allow")

    credit_note_id: str
    external_id: str
    credit_note_number: Optional[str] = None
    reference_number: Optional[str] = None

    party_type: Optional[CreditNotePartyType] = None
    provider_document_type: Optional[str] = None
    party_id: Optional[str] = None
    party_name: Optional[str] = None
    party: Optional[Any] = None

    credit_note_date: Optional[date] = None
    document_status: DocumentStatus = DocumentStatus.UNKNOWN
    provider_status: Optional[str] = None
    settlement_status: SettlementStatus = SettlementStatus.UNKNOWN
    provider_payment_state: Optional[str] = None
    refund_status: RefundStatus = RefundStatus.UNKNOWN

    currency_code: Optional[str] = None
    currency_symbol: Optional[str] = None
    currency_id: Optional[str] = None

    subtotal: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    amount_settled: Optional[Decimal] = None
    balance_due: Optional[Decimal] = None
    amount_refunded: Optional[Decimal] = None

    source_document: Optional[str] = None
    reversed_document_id: Optional[str] = None
    linked_documents: List[CreditNoteLink] = Field(default_factory=list)
    allocations: List[CreditNoteAllocation] = Field(default_factory=list)
    refunds: List[CreditNoteRefund] = Field(default_factory=list)
    line_items: List[CreditNoteLineItem] = Field(default_factory=list)

    provider_fields: Dict[str, Any] = Field(default_factory=dict)
    raw_data: Dict[str, Any] = Field(default_factory=dict)
    source_created_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None


class StandardizedCreditNotesResponse(BaseModel):
    data: List[StandardCreditNote]
    pagination: Dict[str, Any]
