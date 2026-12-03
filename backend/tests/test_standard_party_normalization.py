from datetime import datetime

import pytest

from app.integrations.normalization.parties import (
    map_odoo_partner_to_standard_party,
    map_zoho_books_contact_to_standard_party,
)
from app.schemas.party import PartyType


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"contact_id": "z-c", "contact_type": "customer"}, [PartyType.CUSTOMER]),
        ({"contact_id": "z-v", "contact_type_formatted": ["Vendor"]}, [PartyType.VENDOR]),
        ({"contact_id": "z-b", "is_customer": True, "is_vendor": True}, [PartyType.CUSTOMER, PartyType.VENDOR]),
    ],
)
def test_zoho_books_roles_are_normalized_without_duplication(payload, expected):
    party = map_zoho_books_contact_to_standard_party(payload)
    assert party.party_types == expected
    assert party.id == party.external_id == payload["contact_id"]


def test_zoho_books_preserves_metadata_timestamps_and_does_not_infer_fields():
    payload = {
        "contact_id": 42,
        "contact_name": "Example Contact",
        "company_name": "Example Co",
        "created_time": "2026-01-02T03:04:05+00:00",
        "last_modified_time": "2026-01-03T03:04:05Z",
        "vat": "provider-tax-id",
        "currency_code": "USD",
        "billing_address": {"city": "Pune"},
    }
    party = map_zoho_books_contact_to_standard_party(payload)
    assert party.display_name == "Example Contact"
    assert party.legal_name == "Example Co"
    assert party.source_created_at == datetime.fromisoformat("2026-01-02T03:04:05+00:00")
    assert party.source_updated_at == datetime.fromisoformat("2026-01-03T03:04:05+00:00")
    assert party.tax_identifier is None
    assert party.currency_code is None
    assert party.address is None
    assert party.provider_fields["vat"] == "provider-tax-id"
    assert party.raw_payload == payload


@pytest.mark.parametrize(
    ("customer_rank", "supplier_rank", "expected"),
    [(2, 0, [PartyType.CUSTOMER]), (0, 3, [PartyType.VENDOR]), (1, 1, [PartyType.CUSTOMER, PartyType.VENDOR])],
)
def test_odoo_roles_are_derived_from_ranks(customer_rank, supplier_rank, expected):
    party = map_odoo_partner_to_standard_party({"id": 7, "customer_rank": customer_rank, "supplier_rank": supplier_rank})
    assert party.party_types == expected
    assert party.id == party.external_id == "7"


def test_odoo_original_payload_maps_relationships_address_and_timestamps():
    payload = {
        "id": 9, "name": "Odoo Co", "display_name": "Odoo Co", "is_company": True, "active": False,
        "customer_rank": 1, "supplier_rank": 1, "parent_id": [3, "Parent"],
        "commercial_partner_id": [9, "Odoo Co"], "email": "a@example.com", "phone": "123", "mobile": "456",
        "street": "Main", "street2": "Floor 2", "city": "Pune", "zip": "411001",
        "state_id": [1, "Maharashtra"], "country_id": [91, "India"],
        "create_date": "2026-01-02 03:04:05", "write_date": "2026-01-03T03:04:05Z", "vat": "VAT-1",
    }
    party = map_odoo_partner_to_standard_party(payload)
    assert party.party_types == [PartyType.CUSTOMER, PartyType.VENDOR]
    assert party.is_active is False
    assert party.parent_external_id == "3"
    assert party.commercial_external_id == "9"
    assert party.address is not None and party.address.state == "Maharashtra" and party.address.country == "India"
    assert party.source_created_at == datetime.fromisoformat("2026-01-02T03:04:05")
    assert party.source_updated_at == datetime.fromisoformat("2026-01-03T03:04:05+00:00")
    assert party.provider_fields["vat"] == "VAT-1"
    assert party.raw_payload == payload


def test_odoo_persisted_normalized_payload_is_supported():
    payload = {
        "id": "10", "partner_id": "10", "name": "Persisted Partner", "active": True, "is_company": False,
        "parent": {"id": 4, "name": "Parent"}, "commercial_partner": {"id": 10, "name": "Persisted Partner"},
        "customer_rank": "1", "supplier_rank": "0", "email": "p@example.com", "phone": "123",
        "street": "Street", "city": "City", "zip": "10000", "state": {"id": 1, "name": "State"},
        "country": {"id": 2, "name": "Country"}, "created_at": "2026-02-01 00:00:00", "updated_at": "2026-02-02 00:00:00",
        "custom_provider_value": "preserve",
    }
    party = map_odoo_partner_to_standard_party(payload)
    assert party.party_types == [PartyType.CUSTOMER]
    assert party.parent_external_id == "4"
    assert party.address is not None and party.address.postal_code == "10000"
    assert party.provider_fields["custom_provider_value"] == "preserve"
    assert party.raw_payload == payload


def test_party_mappers_handle_malformed_optional_fields_without_inference():
    zoho = map_zoho_books_contact_to_standard_party({"contact_id": "z", "contact_type": {"unexpected": True}, "created_time": "bad"})
    odoo = map_odoo_partner_to_standard_party({"id": "o", "customer_rank": "bad", "supplier_rank": None, "parent_id": "bad", "active": "yes", "state_id": 1})
    assert zoho.party_types == [] and zoho.source_created_at is None
    assert odoo.party_types == [] and odoo.parent_external_id is None and odoo.is_active is None
    assert odoo.address is None
