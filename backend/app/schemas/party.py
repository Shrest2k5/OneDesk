from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PartyType(str, Enum):
    CUSTOMER = "customer"
    VENDOR = "vendor"
    CONTACT = "contact"
    ORGANIZATION = "organization"


class StandardAddress(BaseModel):
    """Provider-independent postal address.

    Provider-specific address attributes belong in ``provider_fields`` on the
    party and are not inferred into this schema.
    """

    model_config = ConfigDict(extra="allow")

    street: Optional[str] = None
    street2: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None


class StandardParty(BaseModel):
    """Provider-independent customer, vendor, contact, or organization."""

    model_config = ConfigDict(extra="allow")

    id: str
    external_id: str
    party_types: List[PartyType] = Field(default_factory=list)
    display_name: Optional[str] = None
    legal_name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    mobile: Optional[str] = None
    is_company: Optional[bool] = None
    is_active: Optional[bool] = None
    parent_external_id: Optional[str] = None
    commercial_external_id: Optional[str] = None
    address: Optional[StandardAddress] = None
    currency_code: Optional[str] = None
    tax_identifier: Optional[str] = None
    source_created_at: Optional[datetime] = None
    source_updated_at: Optional[datetime] = None
    provider_fields: Dict[str, Any] = Field(default_factory=dict)
    raw_payload: Dict[str, Any] = Field(default_factory=dict)


class StandardizedPartiesResponse(BaseModel):
    data: List[StandardParty]
    pagination: Dict[str, Any]
