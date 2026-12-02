import asyncio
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
from app.workers.sync_worker import RESOURCE_TYPES_BY_PRODUCT, is_retryable_sync_error, sync_resource_task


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
@pytest.mark.parametrize(
    ("resource", "endpoints"),
    [
        ("sales_invoices", ("salesInvoices",)),
        ("vendor_bills", ("purchaseInvoices",)),
        ("credit_notes", ("salesCreditMemos", "purchaseCreditMemos")),
        ("payments", ("customerPayments", "vendorPayments")),
        ("transactions", ("generalLedgerEntries",)),
    ],
)
async def test_financial_pagination_empty_pages_and_duplicate_ids(resource, endpoints):
    integration = make_integration(uuid.uuid4())
    client = BusinessCentralClient(integration, None, token_manager=type("Tokens", (), {
        "get_valid_access_token": AsyncMock(return_value="token"),
        "refresh_access_token": AsyncMock(),
    })())
    responses = []
    expected = []
    for index, endpoint in enumerate(endpoints):
        first_url = client._api_url("sandbox", f"companies(company-1)/{endpoint}")
        next_url = first_url + f"?$skiptoken={index}"
        final_url = first_url + f"?$skiptoken={index}-final"
        responses.append(httpx.Response(200, json={"value": [{"id": f"{endpoint}-1"}], "@odata.nextLink": next_url}, request=httpx.Request("GET", first_url)))
        responses.append(httpx.Response(200, json={"value": [], "@odata.nextLink": final_url}, request=httpx.Request("GET", next_url)))
        responses.append(httpx.Response(200, json={"value": [{"id": f"{endpoint}-1"}, {"id": f"{endpoint}-2"}]}, request=httpx.Request("GET", final_url)))
        expected.extend([f"{endpoint}-1", f"{endpoint}-2"])
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock, side_effect=responses) as request:
        records = await client.list_resource("sandbox", "company-1", resource)
    assert [record["id"] for record in records] == expected
    assert request.await_count == len(endpoints) * 3


def test_financial_float_values_are_decimal_safe_strings():
    normalized = BusinessCentralClient.normalize_record("sales_invoices", {
        "id": "invoice-float", "number": "INV-1", "totalAmountIncludingTax": 123.45,
        "remainingAmount": 10.20,
    })
    assert normalized["total_amount"] == "123.45"
    assert normalized["remaining_amount"] == "10.2"


@pytest.mark.asyncio
async def test_financial_records_endpoint_filters_subtype_company_and_tenant(client, db_session):
    email = f"bc_records_{uuid.uuid4().hex}@example.com"
    registration = await client.post("/api/v1/auth/register", json={"name": "BC Records", "email": email, "password": "Password123!"})
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "Password123!"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    user = await db_session.get(User, uuid.UUID(registration.json()["id"]))
    selected = make_integration(user.id, "company-1", "Selected")
    other_company = make_integration(user.id, "company-2", "Other Company")
    db_session.add_all([selected, other_company])
    await db_session.commit()
    now = datetime.now(timezone.utc)
    db_session.add_all([
        IntegrationRecord(
            user_id=user.id, integration_id=selected.id, provider="business_central", product="erp",
            external_organization_id="company-1", resource_type="credit_notes", external_record_id="sales-1",
            raw_data={"document_number": "SC-1", "credit_note_type": "sales", "total_amount": "10.00"},
            last_synced_at=now,
        ),
        IntegrationRecord(
            user_id=user.id, integration_id=selected.id, provider="business_central", product="erp",
            external_organization_id="company-1", resource_type="credit_notes", external_record_id="purchase-1",
            raw_data={"document_number": "PC-1", "credit_note_type": "purchase", "total_amount": "20.00"},
            last_synced_at=now,
        ),
        IntegrationRecord(
            user_id=user.id, integration_id=other_company.id, provider="business_central", product="erp",
            external_organization_id="company-2", resource_type="credit_notes", external_record_id="other-1",
            raw_data={"document_number": "OTHER", "credit_note_type": "sales"}, last_synced_at=now,
        ),
        IntegrationRecord(
            user_id=user.id, integration_id=selected.id, provider="business_central", product="erp",
            external_organization_id="company-2", resource_type="credit_notes", external_record_id="wrong-company",
            raw_data={"document_number": "WRONG", "credit_note_type": "sales"}, last_synced_at=now,
        ),
    ])
    await db_session.commit()

    sales = await client.get(f"/api/v1/integrations/{selected.id}/records", params={"resource_type": "credit_notes", "subtype": "sales", "search": "SC-1", "per_page": 1}, headers=headers)
    assert sales.status_code == 200
    assert sales.json()["pagination"] == {"page": 1, "per_page": 1, "count": 1, "total": 1, "more_records": False}
    assert sales.json()["data"][0]["external_record_id"] == "sales-1"

    purchase = await client.get(f"/api/v1/integrations/{selected.id}/records", params={"resource_type": "credit_notes", "subtype": "purchase"}, headers=headers)
    assert purchase.status_code == 200
    assert [item["external_record_id"] for item in purchase.json()["data"]] == ["purchase-1"]

    selected_company_records = await client.get(f"/api/v1/integrations/{selected.id}/records", params={"resource_type": "credit_notes"}, headers=headers)
    assert selected_company_records.status_code == 200
    assert {item["external_record_id"] for item in selected_company_records.json()["data"]} == {"sales-1", "purchase-1"}

    other_user = User(name="Other Tenant", email=f"other_{uuid.uuid4().hex}@example.com", hashed_password="hashed")
    db_session.add(other_user)
    await db_session.commit()
    other_tenant = make_integration(other_user.id, "company-1", "Other Tenant Connection")
    db_session.add(other_tenant)
    await db_session.commit()
    cross_tenant = await client.get(f"/api/v1/integrations/{other_tenant.id}/records", params={"resource_type": "credit_notes"}, headers=headers)
    assert cross_tenant.status_code == 404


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
@pytest.mark.parametrize(
    ("resource", "endpoint"),
    [
        ("sales_invoices", "salesInvoices"),
        ("vendor_bills", "purchaseInvoices"),
        ("sales_credit_notes", "salesCreditMemos"),
        ("purchase_credit_notes", "purchaseCreditMemos"),
        ("customer_payments", "customerPayments"),
        ("vendor_payments", "vendorPayments"),
        ("transactions", "generalLedgerEntries"),
    ],
)
async def test_financial_resource_endpoint_uses_last_modified_filter(resource, endpoint):
    integration = make_integration(uuid.uuid4())
    client = BusinessCentralClient(integration, None, token_manager=type("Tokens", (), {
        "get_valid_access_token": AsyncMock(return_value="token"),
        "refresh_access_token": AsyncMock(),
    })())
    url = client._api_url("sandbox", f"companies(company-1)/{endpoint}")
    with patch("httpx.AsyncClient.request", new_callable=AsyncMock, return_value=httpx.Response(
        200, json={"value": [{"id": "financial-1", "lastModifiedDateTime": "2026-01-02T03:04:05Z"}]},
        request=httpx.Request("GET", url),
    )) as request:
        records = await client.list_resource("sandbox", "company-1", resource, "2026-01-01T00:00:00Z")
    assert records[0]["id"] == "financial-1"
    assert request.call_args.kwargs["params"] == {"$filter": "lastModifiedDateTime ge 2026-01-01T00:00:00Z"}
    assert f"companies(company-1)/{endpoint}" in request.call_args.args[1]


def test_financial_normalization_preserves_decimal_values_and_document_fields():
    invoice = BusinessCentralClient.normalize_record("sales_invoices", {
        "id": "invoice-1", "number": "INV-1", "customerName": "Contoso",
        "invoiceDate": "2026-01-01", "dueDate": "2026-01-31", "currencyCode": "USD",
        "totalAmountIncludingTax": "172.94", "remainingAmount": "42.10", "status": "Open",
    })
    assert invoice["document_number"] == "INV-1"
    assert invoice["customer_name"] == "Contoso"
    assert invoice["total_amount"] == "172.94"
    assert invoice["remaining_amount"] == "42.10"

    entry = BusinessCentralClient.normalize_record("transactions", {
        "id": "entry-1", "entryNumber": 7, "postingDate": "2026-01-01",
        "documentNumber": "DOC-1", "accountNumber": "1000", "debitAmount": "10.25", "creditAmount": "0",
    })
    assert entry["entry_number"] == 7
    assert entry["debit_amount"] == "10.25"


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("resource", "records", "subtype_field", "subtypes"),
    [
        ("credit_notes", [
            {"id": "sales-credit-1", "number": "SC-1", "totalAmountIncludingTax": "12.34", "_onedesk_source_resource": "salesCreditMemos"},
            {"id": "purchase-credit-1", "number": "PC-1", "totalAmountIncludingTax": "56.78", "_onedesk_source_resource": "purchaseCreditMemos"},
        ], "credit_note_type", {"sales", "purchase"}),
        ("payments", [
            {"id": "customer-payment-1", "documentNumber": "CP-1", "amount": "12.34", "_onedesk_source_resource": "customerPayments"},
            {"id": "vendor-payment-1", "documentNumber": "VP-1", "amount": "56.78", "_onedesk_source_resource": "vendorPayments"},
        ], "payment_type", {"customer", "vendor"}),
    ],
)
async def test_financial_sync_updates_duplicates_and_preserves_subtypes(db_session, resource, records, subtype_field, subtypes):
    user = User(name="BC Financial Sync", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id, "company-financial")
    db_session.add(integration)
    await db_session.commit()
    with patch("app.integrations.business_central.client.BusinessCentralClient.list_resource", new_callable=AsyncMock, return_value=records):
        first_job = await SyncService(db_session).sync_resource(integration, resource, incremental=False)
        second_job = await SyncService(db_session).sync_resource(integration, resource, incremental=False)
    assert first_job.status == second_job.status == "completed"
    assert second_job.records_inserted == 0
    assert second_job.records_updated == len(records)
    rows = (await db_session.execute(select(IntegrationRecord).where(
        IntegrationRecord.integration_id == integration.id,
        IntegrationRecord.resource_type == resource,
    ))).scalars().all()
    assert len(rows) == len(records)
    assert {row.raw_data[subtype_field] for row in rows} == subtypes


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


@pytest.mark.parametrize(
    ("status_code", "expected_retry"),
    [(400, False), (401, False), (403, False), (404, False), (429, True), (500, True), (504, True)],
)
def test_business_central_worker_error_retry_policy(status_code, expected_retry):
    assert is_retryable_sync_error(BusinessCentralAPIError("safe provider failure", status_code)) is expected_retry


@pytest.mark.asyncio
async def test_business_central_unsupported_resource_fails_before_history(db_session):
    user = User(name="BC Validation", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()

    with pytest.raises(ValueError, match="not supported"):
        await SyncService(db_session).sync_resource(integration, "invoices", incremental=False)

    histories = (await db_session.execute(select(SyncHistory).where(SyncHistory.integration_id == integration.id))).scalars().all()
    assert histories == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_status", "api_status"),
    [(403, 403), (404, 404), (429, 429), (500, 502), (504, 504)],
)
async def test_business_central_sync_provider_errors_are_mapped_safely(
    client, db_session, provider_status, api_status,
):
    email = f"bc_api_{uuid.uuid4()}@example.com"
    registration = await client.post(
        "/api/v1/auth/register",
        json={"name": "BC API", "email": email, "password": "Password123!"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    user = await db_session.get(User, uuid.UUID(registration.json()["id"]))
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()

    with patch(
        "app.integrations.business_central.client.BusinessCentralClient.list_resource",
        new_callable=AsyncMock,
        side_effect=BusinessCentralAPIError("provider-internal-detail", provider_status),
    ):
        response = await client.post(
            f"/api/v1/integrations/{integration.id}/sync",
            json={"resource_type": "customers", "incremental": False},
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )

    assert response.status_code == api_status
    assert "provider-internal-detail" not in response.text
    history = (await db_session.execute(select(SyncHistory).where(SyncHistory.integration_id == integration.id))).scalar_one()
    assert history.status == "failed"
    assert history.successful_at is None


@pytest.mark.asyncio
async def test_business_central_invalid_resource_is_rejected_without_history(client, db_session):
    email = f"bc_invalid_{uuid.uuid4()}@example.com"
    registration = await client.post(
        "/api/v1/auth/register",
        json={"name": "BC Invalid", "email": email, "password": "Password123!"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    user = await db_session.get(User, uuid.UUID(registration.json()["id"]))
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/integrations/{integration.id}/sync",
        json={"resource_type": "invoices", "incremental": False},
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert response.status_code == 400
    assert "not supported" in response.json()["detail"]
    histories = (await db_session.execute(select(SyncHistory).where(SyncHistory.integration_id == integration.id))).scalars().all()
    assert histories == []


@pytest.mark.asyncio
async def test_business_central_async_sync_validates_before_dispatch(client, db_session):
    email = f"bc_async_{uuid.uuid4()}@example.com"
    registration = await client.post(
        "/api/v1/auth/register",
        json={"name": "BC Async", "email": email, "password": "Password123!"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    user = await db_session.get(User, uuid.UUID(registration.json()["id"]))
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()

    with patch("app.workers.sync_worker.sync_resource_task.delay") as dispatch:
        response = await client.post(
            f"/api/v1/integrations/{integration.id}/sync",
            json={"resource_type": "invoices", "async_mode": True},
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
    assert response.status_code == 400
    dispatch.assert_not_called()


def test_business_central_worker_rejects_unsupported_resource_without_retry():
    error = ValueError("Resource 'invoices' is not supported for business_central erp.")
    assert is_retryable_sync_error(error) is False
    with patch(
        "app.workers.sync_worker._create_sync_record",
        new_callable=AsyncMock,
        side_effect=error,
    ):
        with pytest.raises(ValueError, match="not supported"):
            sync_resource_task.apply(
                args=[str(uuid.uuid4()), "invoices", False],
                throw=True,
            ).get()


@pytest.mark.asyncio
async def test_incremental_watermark_uses_safe_overlap_window(db_session):
    user = User(name="BC Watermark", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()

    completed_at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1)
    db_session.add(SyncHistory(
        integration_id=integration.id,
        resource_type="customers",
        status="completed",
        started_at=completed_at - timedelta(minutes=1),
        completed_at=completed_at,
        successful_at=completed_at,
    ))
    await db_session.commit()

    with patch(
        "app.integrations.business_central.client.BusinessCentralClient.list_resource",
        new_callable=AsyncMock,
        return_value=[],
    ) as fetch:
        result = await SyncService(db_session).sync_resource(integration, "customers", incremental=True)

    assert result.status == "completed"
    expected_watermark = (completed_at - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert fetch.await_args.args[3] == expected_watermark


@pytest.mark.asyncio
async def test_delayed_provider_update_is_revisited_without_duplicate_record(db_session):
    user = User(name="BC Delayed", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()
    delayed = raw_record("customers", "customer-1")

    with patch(
        "app.integrations.business_central.client.BusinessCentralClient.list_resource",
        new_callable=AsyncMock,
        side_effect=[[delayed], [delayed, raw_record("customers", "customer-2")]],
    ) as fetch:
        first = await SyncService(db_session).sync_resource(integration, "customers", incremental=False)
        second = await SyncService(db_session).sync_resource(integration, "customers", incremental=True)

    assert first.records_inserted == 1
    assert second.records_inserted == 1
    assert second.records_updated == 1
    assert fetch.await_args_list[1].args[3] is not None
    rows = (await db_session.execute(
        select(IntegrationRecord).where(IntegrationRecord.integration_id == integration.id)
    )).scalars().all()
    assert {row.external_record_id for row in rows} == {"customer-1", "customer-2"}


@pytest.mark.asyncio
async def test_concurrent_same_resource_syncs_are_coalesced(db_session):
    user = User(name="BC Concurrent", email=f"{uuid.uuid4()}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = make_integration(user.id)
    db_session.add(integration)
    await db_session.commit()

    async def delayed_fetch(**kwargs):
        await asyncio.sleep(0.02)
        return {"data": [BusinessCentralClient.normalize_record("customers", raw_record("customers"))], "info": {}}

    with patch(
        "app.integrations.business_central.integration.BusinessCentralIntegration.fetch_records",
        new_callable=AsyncMock,
        side_effect=delayed_fetch,
    ) as fetch:
        first, second = await asyncio.gather(
            SyncService(db_session).sync_resource(integration, "customers", incremental=False),
            SyncService(db_session).sync_resource(integration, "customers", incremental=False),
        )

    assert first.id == second.id
    assert fetch.await_count == 1
    histories = (await db_session.execute(
        select(SyncHistory).where(SyncHistory.integration_id == integration.id)
    )).scalars().all()
    assert len(histories) == 1
    assert histories[0].status == "completed"
