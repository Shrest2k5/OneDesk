from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PaymentDirection(str, Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class PaymentPartyType(str, Enum):
    CUSTOMER = "customer"
    VENDOR = "vendor"


class PaymentDocumentStatus(str, Enum):
    DRAFT = "draft"
    POSTED = "posted"
    CANCELLED = "cancelled"
    RECONCILED = "reconciled"
    UNKNOWN = "unknown"


class PaymentSettlementStatus(str, Enum):
    UNSETTLED = "unsettled"
    PARTIALLY_SETTLED = "partially_settled"
    SETTLED = "settled"
    IN_PAYMENT = "in_payment"
    UNKNOWN = "unknown"


class StandardPaymentAllocation(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    document_type: Optional[str] = None
    document_id: Optional[str] = None
    document_number: Optional[str] = None
    allocated_amount: Optional[Decimal] = None
    allocation_date: Optional[date] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "external_id", "document_type", "document_id", "document_number",
        mode="before",
    )
    @classmethod
    def false_to_none(cls, value: Any) -> Any:
        return None if value is False else value


class StandardPaymentRefund(BaseModel):
    model_config = ConfigDict(extra="allow")

    external_id: Optional[str] = None
    refund_date: Optional[date] = None
    amount: Optional[Decimal] = None
    currency_code: Optional[str] = None
    status: Optional[str] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("external_id", "currency_code", "status", mode="before")
    @classmethod
    def false_to_none(cls, value: Any) -> Any:
        return None if value is False else value


class StandardPayment(BaseModel):
    """Provider-neutral payment contract for Zoho Books and Odoo.

    Decimal fields remain Decimal in Python and are serialized by Pydantic as
    decimal strings, preserving monetary precision without floating point.
    """

    model_config = ConfigDict(extra="allow")

    payment_id: str
    external_id: str
    payment_number: Optional[str] = None
    reference_number: Optional[str] = None

    direction: PaymentDirection
    party_type: Optional[PaymentPartyType] = None
    party_id: Optional[str] = None
    party_name: Optional[str] = None

    payment_date: Optional[date] = None
    document_status: PaymentDocumentStatus = PaymentDocumentStatus.UNKNOWN
    provider_status: Optional[str] = None
    settlement_status: PaymentSettlementStatus = PaymentSettlementStatus.UNKNOWN

    currency_code: Optional[str] = None
    currency_symbol: Optional[str] = None
    currency_id: Optional[str] = None
    amount: Optional[Decimal] = None

    payment_method: Optional[str] = None
    journal_id: Optional[str] = None
    journal_name: Optional[str] = None

    # These remain null unless the provider explicitly supplies the values.
    amount_allocated: Optional[Decimal] = None
    amount_unallocated: Optional[Decimal] = None
    allocations: List[StandardPaymentAllocation] = Field(default_factory=list)
    refunds: List[StandardPaymentRefund] = Field(default_factory=list)

    source_document_type: Optional[str] = None
    source_document_id: Optional[str] = None

    provider_fields: Dict[str, Any] = Field(default_factory=dict)
    raw_data: Dict[str, Any] = Field(default_factory=dict)
    source_created_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None

    @field_validator(
        "payment_number", "reference_number", "provider_status", "currency_code",
        "currency_symbol", "currency_id", "payment_method", "journal_id",
        "journal_name", "source_document_type", "source_document_id",
        mode="before",
    )
    @classmethod
    def false_to_none(cls, value: Any) -> Any:
        # Odoo represents missing nullable values as JSON false.
        return None if value is False else value


class StandardizedPaymentsResponse(BaseModel):
    data: List[StandardPayment]
    pagination: Dict[str, Any]
