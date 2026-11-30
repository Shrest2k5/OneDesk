from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.integrations.business_central.client import BusinessCentralAPIError, BusinessCentralClient
from app.integrations.business_central.integration import BusinessCentralIntegration
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.sync_history import SyncHistory
from app.models.user import User
from app.services.sync_service import SyncService
from app.workers.sync_worker import RESOURCE_TYPES_BY_PRODUCT, sync_resource_task


def raw_record(resource: str, record_id: str = "r1"):
    common = {
        "id": record_id, "displayName": f"{resource.title()} {record_id}",
        "email": "person@example.com", "phoneNumber": "+1 555 0100",
        "addressLine1": "1 Main Street", "city": "Redmond", "country": "US",
        "postalCode": "98052", "currencyCode": "USD", "systemModifiedAt": "2026-01-02T03:04:05Z",
    }
    if resource in {"customers", "vendors", "contacts", "items"}:
        common["number"] = f"{resource[:3].upper()}-{record_id}"
    if resource == "contacts":
        common.update({"companyName": "Contoso", "companyId": "company-1"})
    if resource == "items":
        common.update({"unitPrice": 12.5, "unitOfMeasureCode": "PCS", "inventory": 7})
    return common


def make_integration(user_id, company_id="company-1", name="BC"):
    return Integration(
        user_id=user_id, provider="business_central", product="erp", connection_name=name,
        access_token="access", refresh_token="refresh", token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        status="active", business_central_tenant_id="tenant-1",
        business_central_environment_name="sandbox", business_central_company_id=company_id,
        business_central_company_name=company_id,
    )


@pytest.mark.parametrize("resource", ["customers", "vendors", "contacts", "items"])
def test_business_central_normalization(resource):
    normalized = BusinessCentralClient.normalize_record(resource, raw_record(resource))
    assert normalized["external_id"] == "r1"
    assert normalized["display_name"] == f"{resource.title()} r1"
    assert normalized["raw_data"]["id"] == "r1"
    assert normalized["address"]["city"] == "Redmond"
    if resource == "customers":
        assert normalized["customer_number"] == "CUS-r1"
    elif resource == "vendors":
        assert normalized["vendor_number"] == "VEN-r1"
    elif resource == "contacts":
        assert normalized["company_id"] == "company-1"
    else:
        assert normalized["unit_price"] == 12.5


def test_business_central_normalization_tolerates_missing_optional_fields():
    normalized = BusinessCentralClient.normalize_record("items", {"id": "item-1", "number": "I-1"})
    assert normalized["external_id"] == "item-1"
    assert normalized["display_name"] is None
    assert normalized["address"] == {}
    assert normalized["unit_price"] is None


@pytest.mark.asyncio
async def test_resource_client_scopes_company_follows_next_link_and_filter():
    integration = make_integration(uuid.uuid4())
    client = BusinessCentralClient(integration, None, token_manager=type("Tokens", (), {
        "get_valid_access_token": AsyncMock(return_value="token"),
        "refresh_access_token": AsyncMock(),
    })())
    first_url = client._api_url("sandbox", "companies(company-1)/customers")
    next_url = first_url + "?$skiptoken=next"
    calls = [
        httpx.Response(200, json={"value": [raw_record("customers", "1")], "@odata.nextLink": next_url}, request=httpx.Request("GET", first_url)),
        httpx.Response(200, json={"value": [raw_record("customers", "2")]}, request=httpx.Request("GET", next_url)),
    ]
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock, side_effect=calls) as request:
        records = await client.list_resource("sandbox", "company-1", "customers", "2026-01-01T00:00:00Z")
    assert [item["id"] for item in records] == ["1", "2"]
    assert request.call_args_list[0].kwargs["params"] == {"$filter": "systemModifiedAt ge 2026-01-01T00:00:00Z"}
    assert "companies(company-1)/customers" in request.call_args_list[0].args[1]


@pytest.mark.asyncio
async def test_sync_persists_records_updates_duplicates_and_isolates_companies(db_session):
    user = User(name="BC Sync", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id, "company-1")
    other = make_integration(user.id, "company-2", "Other Company")
    db_session.add_all([integration, other])
    await db_session.commit()
    provider = BusinessCentralIntegration()
    payload = [raw_record("customers", "customer-1")]
    with patch("app.integrations.business_central.client.BusinessCentralClient.list_resource", new_callable=AsyncMock, return_value=payload):
        job = await SyncService(db_session).sync_resource(integration, "customers", incremental=False)
        second_job = await SyncService(db_session).sync_resource(integration, "customers", incremental=False)
        other_job = await SyncService(db_session).sync_resource(other, "customers", incremental=False)
    assert job.status == second_job.status == other_job.status == "completed"
    assert second_job.records_inserted == 0
    assert second_job.records_updated == 1
    rows = (await db_session.execute(select(IntegrationRecord).where(IntegrationRecord.resource_type == "customers"))).scalars().all()
    assert len(rows) == 2
    assert {row.external_organization_id for row in rows} == {"company-1", "company-2"}
    histories = (await db_session.execute(select(SyncHistory).where(SyncHistory.integration_id == integration.id))).scalars().all()
    assert len(histories) == 2
    assert all(history.successful_at is not None for history in histories)


@pytest.mark.asyncio
async def test_failed_provider_sync_is_failed_not_successful(db_session):
    user = User(name="BC Failure", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()
    with patch("app.integrations.business_central.client.BusinessCentralClient.list_resource", new_callable=AsyncMock, side_effect=BusinessCentralAPIError("forbidden", 403)):
        with pytest.raises(BusinessCentralAPIError):
            await SyncService(db_session).sync_resource(integration, "customers", incremental=False)
    history = (await db_session.execute(select(SyncHistory).where(SyncHistory.integration_id == integration.id))).scalar_one()
    assert history.status == "failed"
    assert history.successful_at is None
    assert "forbidden" in history.error_message


def test_business_central_worker_resources_and_task_registration():
    assert set(("customers", "vendors", "contacts", "items")).issubset(set(RESOURCE_TYPES_BY_PRODUCT["erp"]))
    assert sync_resource_task.name == "app.workers.sync_worker.sync_resource_task"
