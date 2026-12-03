from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas import PartyType, StandardAddress, StandardParty


def test_standard_party_accepts_dual_roles_and_preserves_nullable_fields():
    party = StandardParty(
        id="party-1",
        external_id="provider-1",
        party_types=[PartyType.CUSTOMER, PartyType.VENDOR],
        display_name="Example Trading Co.",
        is_company=True,
        address=StandardAddress(city="Pune", postal_code="411001"),
        source_created_at=datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc),
        provider_fields={"customer_rank": 2},
        raw_payload={"id": 1, "customer_rank": 2},
    )

    assert party.party_types == [PartyType.CUSTOMER, PartyType.VENDOR]
    assert party.address is not None
    assert party.address.street is None
    assert party.tax_identifier is None
    assert party.currency_code is None
    assert party.source_created_at is not None


def test_standard_party_defaults_optional_collections_without_inference():
    party = StandardParty(id="1", external_id="external-1")

    assert party.party_types == []
    assert party.address is None
    assert party.is_company is None
    assert party.is_active is None
    assert party.provider_fields == {}
    assert party.raw_payload == {}


def test_standard_party_rejects_unknown_party_type_and_missing_ids():
    with pytest.raises(ValidationError):
        StandardParty(id="1", external_id="1", party_types=["employee"])

    with pytest.raises(ValidationError):
        StandardParty(external_id="1")


def test_standard_party_allows_unmapped_provider_fields_without_promoting_them():
    party = StandardParty(
        id="1",
        external_id="1",
        provider_fields={"vat": "IN123", "contact_type": "customer"},
        raw_payload={"vat": "IN123", "contact_type": "customer"},
    )

    assert party.tax_identifier is None
    assert party.provider_fields["vat"] == "IN123"
    assert party.raw_payload["contact_type"] == "customer"
