from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.integrations.zoho.books_client import ZohoBooksClient
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.user import User
from app.services.books_credit_notes_service import BooksCreditNotesService
from app.workers.sync_worker import sync_books_customer_credit_notes_task


async def setup_books(db_session, organization="org-1"):
    user = User(name="Credit User", email=f"credit_{uuid.uuid4().hex[:8]}@example.com", hashed_password="unused")
    db_session.add(user)
    await db_session.flush()
    integration = Integration(
        user_id=user.id, provider="zoho", product="books", connection_name="Books",
        selected_organization_id=organization, api_domain="https://www.zohoapis.eu",
        access_token="access", refresh_token="refresh",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1), status="active",
    )
    db_session.add(integration)
    await db_session.flush()
    return user, integration


def credit_note(credit_id="cn-1", number="CN-1"):
    return {
        "creditnote_id": credit_id,
        "creditnote_number": number,
        "customer_id": "customer-1",
        "customer_name": "Customer",
        "date": "2026-11-01",
        "status": "open",
        "currency_code": "USD",
        "sub_total": "10.00",
        "tax_total": "2.00",
        "total": "12.00",
        "balance": "12.00",
    }


@pytest.mark.asyncio
async def test_client_fetches_customer_credit_notes_with_org_pagination(db_session):
    _, integration = await setup_books(db_session)
    client = ZohoBooksClient(integration, db_session, token_manager=type("Tokens", (), {"get_valid_access_token": AsyncMock(return_value="token")})())
    response = httpx.Response(
        200,
        json={"creditnotes": [credit_note()], "page_context": {"has_more_page": True}},
        request=httpx.Request("GET", "https://www.zohoapis.eu/books/v3/creditnotes"),
    )
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock, return_value=response) as request:
        result = await client.list_customer_credit_notes_page("org-1", 2, 200)
    assert result["items"][0]["creditnote_id"] == "cn-1"
    assert result["page_context"]["has_more_page"] is True
    assert request.call_args.kwargs["params"] == {"organization_id": "org-1", "page": 2, "per_page": 200}


@pytest.mark.asyncio
async def test_sync_paginates_persists_distinct_records_and_updates_duplicates(db_session):
    user, integration = await setup_books(db_session)
    pages = AsyncMock(side_effect=[
        {"items": [credit_note()], "page_context": {"has_more_page": True}},
        {"items": [credit_note("cn-2", "CN-2")], "page_context": {"has_more_page": False}},
    ])
    with patch.object(ZohoBooksClient, "list_customer_credit_notes_page", pages):
        job = await BooksCreditNotesService(db_session, integration).synchronize()
    assert job.status == "completed"
    assert job.records_processed == 2
    rows = (await db_session.execute(select(IntegrationRecord).where(IntegrationRecord.integration_id == integration.id))).scalars().all()
    assert {row.resource_type for row in rows} == {"customer_credit_notes"}
    assert {row.external_record_id for row in rows} == {"cn-1", "cn-2"}

    with patch.object(ZohoBooksClient, "list_customer_credit_notes_page", AsyncMock(return_value={"items": [credit_note()], "page_context": {"has_more_page": False}})):
        second = await BooksCreditNotesService(db_session, integration).synchronize()
    assert second.records_inserted == 0 and second.records_updated == 1
    rows = (await db_session.execute(select(IntegrationRecord).where(IntegrationRecord.integration_id == integration.id))).scalars().all()
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_sync_requires_selected_organization(db_session):
    _, integration = await setup_books(db_session, organization=None)
    with pytest.raises(Exception) as exc_info:
        await BooksCreditNotesService(db_session, integration).synchronize()
    assert "selected" in str(exc_info.value).lower() or "organization" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_sync_records_provider_failure_and_does_not_persist_partial_page(db_session):
    _, integration = await setup_books(db_session)
    with patch.object(ZohoBooksClient, "list_customer_credit_notes_page", AsyncMock(side_effect=RuntimeError("provider unavailable"))):
        job = await BooksCreditNotesService(db_session, integration).synchronize()
    assert job.status == "failed"
    assert "provider unavailable" in job.error_message
    rows = (await db_session.execute(select(IntegrationRecord).where(IntegrationRecord.integration_id == integration.id))).scalars().all()
    assert rows == []


def test_customer_credit_note_worker_is_registered():
    assert sync_books_customer_credit_notes_task.name == "app.workers.sync_worker.sync_books_customer_credit_notes_task"
