from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import select

from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.user import User
from app.services.standardized_party_service import StandardizedPartyService


def zoho_contact(identifier, kind, name):
    return {"contact_id": identifier, "contact_name": name, "contact_type": kind, "email": f"{identifier}@example.com"}


def odoo_partner(identifier, customer=0, vendor=0, active=True, name=None, created=None):
    return {"id": identifier, "name": name or f"Partner {identifier}", "customer_rank": customer,
            "supplier_rank": vendor, "active": active, "create_date": created}


async def setup_integration(db_session, provider, product, scope):
    user = User(name=f"{provider} user", email=f"{provider}-{uuid.uuid4().hex}@example.com", hashed_password="x")
    db_session.add(user)
    await db_session.flush()
    integration = Integration(user_id=user.id, provider=provider, product=product, connection_name="Test",
                              selected_organization_id=scope if provider == "zoho" else None,
                              external_database=scope if provider == "odoo" else None,
                              api_domain="https://odoo.example" if provider == "odoo" else None, status="active")
    db_session.add(integration)
    await db_session.flush()
    return user, integration


async def add_record(db_session, user, integration, payload, external_id, scope=None):
    record_scope = scope or integration.selected_organization_id or integration.external_database or integration.api_domain
    db_session.add(IntegrationRecord(user_id=user.id, integration_id=integration.id, provider=integration.provider,
                                     product=integration.product, resource_type="contacts", external_record_id=str(external_id),
                                     external_organization_id=record_scope, raw_data=payload,
                                     last_synced_at=datetime.now(timezone.utc)))
    await db_session.flush()


@pytest.mark.asyncio
async def test_zoho_party_filter_search_sort_pagination_and_scope(db_session):
    user, integration = await setup_integration(db_session, "zoho", "books", "org-a")
    await add_record(db_session, user, integration, zoho_contact("1", "customer", "Alpha"), "1")
    await add_record(db_session, user, integration, zoho_contact("2", "vendor", "Beta"), "2")
    await add_record(db_session, user, integration, zoho_contact("3", "customer,vendor", "Gamma"), "3")
    await add_record(db_session, user, integration, zoho_contact("other", "customer", "Other Org"), "other", "org-b")
    result = await StandardizedPartyService(db_session, integration).list_parties(
        page=1, per_page=1, party_type="vendor", sort_by="name", sort_order="desc", search="a",
    )
    assert result["pagination"] == {"page": 1, "per_page": 1, "count": 1, "total": 2, "more_records": True}
    assert result["data"][0].display_name == "Gamma"
    assert len(result["data"][0].party_types) == 2


@pytest.mark.asyncio
async def test_odoo_dual_roles_archived_unknown_and_date_sort(db_session):
    user, integration = await setup_integration(db_session, "odoo", "erp", "db-a")
    await add_record(db_session, user, integration, odoo_partner(1, customer=1, vendor=1, name="Dual", created="2026-02-01"), 1)
    await add_record(db_session, user, integration, odoo_partner(2, vendor=1, active=False, name="Archived", created="2026-01-01"), 2)
    await add_record(db_session, user, integration, {"id": 3, "name": "Unknown Active"}, 3)
    result = await StandardizedPartyService(db_session, integration).list_parties(include_archived=False, sort_by="created_at", sort_order="asc")
    assert [item.external_id for item in result["data"]] == ["3", "1"]
    assert result["pagination"]["total"] == 2
    dual = await StandardizedPartyService(db_session, integration).list_parties(party_type="vendor")
    assert [item.external_id for item in dual["data"]] == ["2", "1"]


@pytest.mark.asyncio
async def test_malformed_payloads_and_empty_results_are_safe(db_session):
    user, integration = await setup_integration(db_session, "odoo", "erp", "db-a")
    await add_record(db_session, user, integration, {"name": "missing id"}, "bad")
    result = await StandardizedPartyService(db_session, integration).list_parties(search="no match")
    assert result["data"] == []
    assert result["pagination"]["total"] == 0


@pytest.mark.asyncio
async def test_standardized_party_endpoint_enforces_tenant_and_provider_scope(client, db_session):
    password = "Password123!"
    email_a = f"party-a-{uuid.uuid4().hex}@example.com"
    email_b = f"party-b-{uuid.uuid4().hex}@example.com"
    reg_a = await client.post("/api/v1/auth/register", json={"name": "A", "email": email_a, "password": password})
    reg_b = await client.post("/api/v1/auth/register", json={"name": "B", "email": email_b, "password": password})
    assert reg_a.status_code == 201 and reg_b.status_code == 201
    user_b = (await db_session.execute(select(User).where(User.email == email_b))).scalar_one()
    integration_b = Integration(user_id=user_b.id, provider="odoo", product="erp", connection_name="Odoo",
                                external_database="db-b", api_domain="https://odoo.example", status="active")
    db_session.add(integration_b)
    await db_session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email_a, "password": password})
    response = await client.get(f"/api/v1/integrations/{integration_b.id}/standardized/parties",
                                headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert response.status_code == 404
    user_a = (await db_session.execute(select(User).where(User.email == email_a))).scalar_one()
    wrong_product = Integration(user_id=user_a.id, provider="zoho", product="crm", connection_name="CRM", status="active")
    db_session.add(wrong_product)
    await db_session.commit()
    wrong_response = await client.get(f"/api/v1/integrations/{wrong_product.id}/standardized/parties",
                                      headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert wrong_response.status_code == 400
