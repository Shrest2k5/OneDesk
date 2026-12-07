from datetime import datetime, timezone
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select

from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.user import User
from app.services.standardized_payment_service import StandardizedPaymentService


def zoho_customer(payment_id, amount="10", date="2026-01-01"):
    return {"payment_id": payment_id, "payment_number": f"CP-{payment_id}", "customer_id": "c-1", "customer_name": "Customer", "date": date, "status": "paid", "amount": amount, "currency_code": "USD"}


def zoho_vendor(payment_id, amount="20", date="2026-02-01"):
    return {"payment_id": payment_id, "payment_number": f"VP-{payment_id}", "vendor_id": "v-1", "vendor_name": "Vendor", "date": date, "status": "sent", "amount": amount, "currency_code": "EUR"}


def odoo_payment(payment_id, direction="inbound", date="2026-03-01", amount="30"):
    return {"id": payment_id, "name": f"PAY-{payment_id}", "payment_type": direction, "partner_type": "customer" if direction == "inbound" else "supplier", "partner_id": [1, "Party"], "amount": amount, "currency_id": [2, "EUR"], "date": date, "state": "posted", "is_reconciled": True}


async def integration_for(db_session, provider, scope):
    user = User(name=provider, email=f"payments-{provider}-{uuid.uuid4().hex}@example.com", hashed_password="x")
    db_session.add(user)
    await db_session.flush()
    integration = Integration(user_id=user.id, provider=provider, product="books" if provider == "zoho" else "erp", connection_name=provider, selected_organization_id=scope if provider == "zoho" else None, external_database=scope if provider == "odoo" else None, api_domain="https://odoo.example" if provider == "odoo" else None, status="active")
    db_session.add(integration)
    await db_session.flush()
    return user, integration


async def add_record(db_session, user, integration, resource_type, payload, external_id, scope=None):
    db_session.add(IntegrationRecord(user_id=user.id, integration_id=integration.id, provider=integration.provider, product=integration.product, resource_type=resource_type, external_record_id=external_id, external_organization_id=scope or integration.selected_organization_id or integration.external_database or integration.api_domain, raw_data=payload, last_synced_at=datetime.now(timezone.utc)))
    await db_session.flush()


@pytest.mark.asyncio
async def test_zoho_filters_sorts_paginates_and_excludes_refunds(db_session):
    user, integration = await integration_for(db_session, "zoho", "org-a")
    await add_record(db_session, user, integration, "customer_payments", zoho_customer("1", "10.000000000000000001"), "1")
    await add_record(db_session, user, integration, "vendor_payments", zoho_vendor("2", "20"), "2")
    await add_record(db_session, user, integration, "customer_payment_refunds", {"payment_refund_id": "refund-1", "payment_id": "1", "amount": "10"}, "refund-1")
    result = await StandardizedPaymentService(db_session, integration).list_payments(direction="inbound", sort_by="amount", page=1, per_page=1)
    assert result["pagination"] == {"page": 1, "per_page": 1, "count": 1, "total": 1, "more_records": False}
    assert result["data"][0].amount == Decimal("10.000000000000000001")


@pytest.mark.asyncio
async def test_odoo_filters_searches_and_skips_malformed_and_duplicates(db_session):
    user, integration = await integration_for(db_session, "odoo", "db-a")
    await add_record(db_session, user, integration, "payments", odoo_payment(1, "inbound", "2026-01-01", "10"), "1")
    await add_record(db_session, user, integration, "payments", odoo_payment(2, "outbound", "2026-02-01", "40"), "2")
    await add_record(db_session, user, integration, "payments", odoo_payment(1, "inbound", "2026-01-01", "99"), "duplicate")
    await add_record(db_session, user, integration, "payments", {"bad": True}, "bad")
    result = await StandardizedPaymentService(db_session, integration).list_payments(search="PAY-2", start_date="2026-02-01", end_date="2026-02-01")
    assert result["pagination"]["total"] == 1
    assert result["data"][0].direction.value == "outbound"


@pytest.mark.asyncio
async def test_payment_service_isolation_excludes_other_scope_and_user(db_session):
    user, integration = await integration_for(db_session, "zoho", "org-a")
    await add_record(db_session, user, integration, "customer_payments", zoho_customer("a"), "a", "org-a")
    await add_record(db_session, user, integration, "customer_payments", zoho_customer("b"), "b", "org-b")
    other_user, other_integration = await integration_for(db_session, "zoho", "org-a")
    await add_record(db_session, other_user, other_integration, "customer_payments", zoho_customer("other"), "other")
    result = await StandardizedPaymentService(db_session, integration).list_payments()
    assert result["pagination"]["total"] == 1
    assert result["data"][0].external_id == "a"


@pytest.mark.asyncio
async def test_standardized_payment_endpoint_enforces_authenticated_owner(client, db_session):
    email_a = f"owner-{uuid.uuid4().hex}@example.com"
    email_b = f"other-{uuid.uuid4().hex}@example.com"
    password = "Password123!"
    assert (await client.post("/api/v1/auth/register", json={"name": "A", "email": email_a, "password": password})).status_code == 201
    assert (await client.post("/api/v1/auth/register", json={"name": "B", "email": email_b, "password": password})).status_code == 201
    owner = (await db_session.execute(select(User).where(User.email == email_b))).scalar_one()
    integration = Integration(user_id=owner.id, provider="odoo", product="erp", connection_name="Odoo", external_database="db-b", api_domain="https://odoo.example", status="active")
    db_session.add(integration)
    await db_session.flush()
    await add_record(db_session, owner, integration, "payments", odoo_payment(1), "1")
    await db_session.commit()
    token = (await client.post("/api/v1/auth/login", json={"email": email_a, "password": password})).json()["access_token"]
    response = await client.get(f"/api/v1/integrations/{integration.id}/standardized/payments", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 404
