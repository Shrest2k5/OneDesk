from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import select

from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.user import User
from app.services.standardized_invoice_service import StandardizedInvoiceService


def zoho_payload(invoice_id, status="paid", customer_id="c-1", date="2026-01-01"):
    return {"invoice_id": invoice_id, "invoice_number": f"Z-{invoice_id}", "customer_id": customer_id,
            "customer_name": "Zoho Customer", "status": status, "date": date,
            "currency_code": "USD", "sub_total": "10.00", "tax_total": "1.00",
            "total": "11.00", "balance": "0.00", "line_items": []}


def odoo_payload(invoice_id, status="posted", payment_state="paid", customer_id=1, date="2026-02-01"):
    return {"id": invoice_id, "invoice_number": f"O-{invoice_id}", "customer": {"id": customer_id, "name": "Odoo Customer"},
            "currency_code": "EUR", "invoice_date": date, "status": status, "payment_state": payment_state,
            "subtotal": "20.00", "tax_amount": "4.00", "total": "24.00", "balance_due": "0.00",
            "amount_paid": "24.00", "line_items": []}


async def add_integration(db_session, user, provider, product, scope):
    integration = Integration(user_id=user.id, provider=provider, product=product, connection_name=f"{provider}-{product}",
                              selected_organization_id=scope if provider == "zoho" else None,
                              external_database=scope if provider == "odoo" else None,
                              api_domain="https://odoo.example" if provider == "odoo" else None, status="active")
    db_session.add(integration)
    await db_session.flush()
    return integration


async def add_record(db_session, user, integration, payload, external_id):
    scope = integration.selected_organization_id or integration.external_database or integration.api_domain
    db_session.add(IntegrationRecord(user_id=user.id, integration_id=integration.id, provider=integration.provider,
                                     product=integration.product, resource_type="invoices", external_record_id=external_id,
                                     external_organization_id=scope, raw_data=payload,
                                     last_synced_at=datetime.now(timezone.utc)))
    await db_session.flush()


@pytest.mark.asyncio
async def test_standardized_service_supports_zoho_pagination_filtering_and_scope(db_session):
    user = User(name="Zoho", email=f"z-{uuid.uuid4().hex}@example.com", hashed_password="x")
    db_session.add(user); await db_session.flush()
    integration = await add_integration(db_session, user, "zoho", "books", "org-a")
    await add_record(db_session, user, integration, zoho_payload("1", "paid", date="2026-01-01"), "1")
    await add_record(db_session, user, integration, zoho_payload("2", "sent", date="2026-02-01"), "2")
    await add_record(db_session, user, integration, zoho_payload("3", "paid", date="2026-03-01"), "3")
    # Same tenant/integration ID cannot leak records from another organization.
    await add_record(db_session, user, integration, {**zoho_payload("other", "paid"), "customer_name": "Other Org"}, "other")
    row = (await db_session.execute(select(IntegrationRecord).where(IntegrationRecord.external_record_id == "other"))).scalar_one()
    row.external_organization_id = "org-b"
    await db_session.flush()
    result = await StandardizedInvoiceService(db_session, integration).list_invoices(page=2, per_page=1, payment_status="paid")
    assert result["pagination"] == {"page": 2, "per_page": 1, "count": 1, "total": 2, "more_records": False}
    assert result["data"][0].payment_status.value == "paid"


@pytest.mark.asyncio
async def test_standardized_service_supports_odoo_and_missing_fields(db_session):
    user = User(name="Odoo", email=f"o-{uuid.uuid4().hex}@example.com", hashed_password="x")
    db_session.add(user); await db_session.flush()
    integration = await add_integration(db_session, user, "odoo", "erp", "db-a")
    await add_record(db_session, user, integration, odoo_payload(1), "1")
    await add_record(db_session, user, integration, {"id": 2, "status": "draft", "payment_state": "not_paid"}, "2")
    result = await StandardizedInvoiceService(db_session, integration).list_invoices(document_status="posted")
    assert result["pagination"]["total"] == 1
    assert result["data"][0].currency_code == "EUR"
    missing = await StandardizedInvoiceService(db_session, integration).list_invoices(search="INV-2")
    assert missing["pagination"]["total"] == 1
    assert missing["data"][0].currency_code is None
    assert missing["data"][0].line_items == []


@pytest.mark.asyncio
async def test_standardized_endpoint_enforces_authenticated_tenant_ownership(client, db_session):
    email_a = f"api-a-{uuid.uuid4().hex}@example.com"
    email_b = f"api-b-{uuid.uuid4().hex}@example.com"
    password = "Password123!"
    reg_a = await client.post("/api/v1/auth/register", json={"name": "A", "email": email_a, "password": password})
    reg_b = await client.post("/api/v1/auth/register", json={"name": "B", "email": email_b, "password": password})
    assert reg_a.status_code == 201 and reg_b.status_code == 201
    user_b = (await db_session.execute(select(User).where(User.email == email_b))).scalar_one()
    integration_b = await add_integration(db_session, user_b, "odoo", "erp", "db-b")
    await add_record(db_session, user_b, integration_b, odoo_payload(90), "90")
    await db_session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email_a, "password": password})
    assert login.status_code == 200
    response = await client.get(
        f"/api/v1/integrations/{integration_b.id}/standardized/invoices",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert response.status_code == 404
