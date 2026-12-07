from datetime import datetime, timezone
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select

from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.user import User
from app.services.standardized_credit_note_service import StandardizedCreditNoteService


def zoho_vendor(credit_id, total="10", date="2026-01-01"):
    return {"vendor_credit_id": credit_id, "vendor_credit_number": f"VC-{credit_id}", "vendor_id": "v-1", "vendor_name": "Vendor", "date": date, "status": "open", "total": total, "balance": total, "currency_code": "USD"}


def zoho_customer(credit_id, total="20", date="2026-02-01"):
    return {"creditnote_id": credit_id, "creditnote_number": f"CN-{credit_id}", "customer_id": "c-1", "customer_name": "Customer", "date": date, "status": "sent", "total": total, "balance": total, "currency_code": "USD"}


def odoo_note(note_id, move_type="out_refund", total="30", date="2026-03-01"):
    return {"id": note_id, "name": f"O-{note_id}", "move_type": move_type, "partner_id": [1, "Odoo Party"], "currency_id": [1, "EUR"], "invoice_date": date, "state": "posted", "payment_state": "not_paid", "amount_untaxed": total, "amount_total": total, "amount_residual": total}


async def integration_for(db_session, provider, scope):
    user = User(name=provider, email=f"{provider}-{uuid.uuid4().hex}@example.com", hashed_password="x")
    db_session.add(user)
    await db_session.flush()
    integration = Integration(user_id=user.id, provider=provider, product="books" if provider == "zoho" else "erp", connection_name=provider, selected_organization_id=scope if provider == "zoho" else None, external_database=scope if provider == "odoo" else None, api_domain="https://odoo.example" if provider == "odoo" else None, status="active")
    db_session.add(integration)
    await db_session.flush()
    return user, integration


async def add_record(db_session, user, integration, resource_type, payload, external_id, scope=None, synced_at=None):
    db_session.add(IntegrationRecord(user_id=user.id, integration_id=integration.id, provider=integration.provider, product=integration.product, resource_type=resource_type, external_record_id=external_id, external_organization_id=scope or integration.selected_organization_id or integration.external_database or integration.api_domain, raw_data=payload, last_synced_at=synced_at or datetime.now(timezone.utc)))
    await db_session.flush()


@pytest.mark.asyncio
async def test_zoho_lists_vendor_and_customer_credit_notes_with_filters_and_precision(db_session):
    user, integration = await integration_for(db_session, "zoho", "org-a")
    await add_record(db_session, user, integration, "vendor_credits", zoho_vendor("1", "10.000000000000000001"), "1")
    await add_record(db_session, user, integration, "customer_credit_notes", zoho_customer("2", "20.25"), "2")
    await add_record(db_session, user, integration, "credit_note_refunds", {"creditnote_refund_id": "refund-1", "creditnote_id": "1", "amount": "10"}, "refund-1")
    result = await StandardizedCreditNoteService(db_session, integration).list_credit_notes(party_type="vendor", sort_by="total")
    assert result["pagination"]["total"] == 1
    assert result["data"][0].total_amount == Decimal("10.000000000000000001")
    assert result["data"][0].refunds == []


@pytest.mark.asyncio
async def test_odoo_lists_both_directions_and_skips_malformed_duplicates(db_session):
    user, integration = await integration_for(db_session, "odoo", "db-a")
    await add_record(db_session, user, integration, "credit_notes", odoo_note(1), "1")
    await add_record(db_session, user, integration, "credit_notes", odoo_note(2, "in_refund", "40", "2026-04-01"), "2")
    await add_record(db_session, user, integration, "credit_notes", odoo_note(1, total="99"), "duplicate", synced_at=None)
    await add_record(db_session, user, integration, "credit_notes", {"bad": True}, "bad")
    result = await StandardizedCreditNoteService(db_session, integration).list_credit_notes(party_type="vendor", start_date="2026-04-01", end_date="2026-04-01")
    assert result["pagination"]["total"] == 1
    assert result["data"][0].party_type.value == "vendor"


@pytest.mark.asyncio
async def test_service_isolation_excludes_other_scope_and_other_user(db_session):
    user, integration = await integration_for(db_session, "zoho", "org-a")
    await add_record(db_session, user, integration, "vendor_credits", zoho_vendor("a"), "a", "org-a")
    await add_record(db_session, user, integration, "vendor_credits", zoho_vendor("b"), "b", "org-b")
    other_user, other_integration = await integration_for(db_session, "zoho", "org-a")
    await add_record(db_session, other_user, other_integration, "vendor_credits", zoho_vendor("other"), "other")
    result = await StandardizedCreditNoteService(db_session, integration).list_credit_notes()
    assert result["pagination"]["total"] == 1
    assert result["data"][0].external_id == "a"


@pytest.mark.asyncio
async def test_standardized_credit_note_endpoint_returns_scoped_data(client, db_session):
    email = f"endpoint-{uuid.uuid4().hex}@example.com"
    password = "Password123!"
    assert (await client.post("/api/v1/auth/register", json={"name": "Endpoint", "email": email, "password": password})).status_code == 201
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    integration = Integration(user_id=user.id, provider="odoo", product="erp", connection_name="Odoo", external_database="db-endpoint", api_domain="https://odoo.example", status="active")
    db_session.add(integration)
    await db_session.flush()
    await add_record(db_session, user, integration, "credit_notes", odoo_note(7), "7")
    await db_session.commit()
    token = (await client.post("/api/v1/auth/login", json={"email": email, "password": password})).json()["access_token"]
    response = await client.get(f"/api/v1/integrations/{integration.id}/standardized/credit-notes", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["pagination"]["total"] == 1
