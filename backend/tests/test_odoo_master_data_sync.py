from unittest.mock import AsyncMock, patch
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.odoo.client import OdooClient
from app.integrations.odoo.exceptions import OdooAuthenticationError, OdooConnectionError, OdooUnsupportedError
from app.integrations.odoo.integration import OdooIntegration, odoo_integration
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.sync_history import SyncHistory
from app.models.user import User
from app.services.odoo_contacts_service import OdooContactsService
from app.services.sync_service import SyncService


async def register_odoo_test_user(client):
    email = f"odoo_partners_{uuid.uuid4().hex}@example.com"
    registration = await client.post(
        "/api/v1/auth/register",
        json={"name": "Odoo Partners", "email": email, "password": "Password123!"},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    return uuid.UUID(registration.json()["id"]), {"Authorization": f"Bearer {login.json()['access_token']}"}


def partner_payload(partner_id: int, *, customer_rank: int = 0, supplier_rank: int = 0, parent=None, active=True):
    return {
        "id": partner_id,
        "name": f"Partner {partner_id}",
        "display_name": f"Partner {partner_id}",
        "active": active,
        "is_company": parent is None,
        "parent_id": parent,
        "customer_rank": customer_rank,
        "supplier_rank": supplier_rank,
        "email": None,
    }


def test_normalize_partner_classifies_dual_role_and_relationship():
    normalized = OdooIntegration.normalize_partner({
        **partner_payload(10, customer_rank=2, supplier_rank=3, parent=[20, "Parent Co"]),
        "country_id": [91, "India"],
    })
    assert normalized["id"] == "10"
    assert normalized["classifications"] == ["customer", "vendor"]
    assert normalized["parent"] == {"id": 20, "name": "Parent Co"}
    assert normalized["country"] == {"id": 91, "name": "India"}
    assert normalized["email"] is None


@pytest.mark.asyncio
async def test_odoo_search_read_pagination_and_fields():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(return_value={field: {} for field in OdooIntegration.PARTNER_FIELDS if field != "id"})
    client.search_read_partners = AsyncMock(return_value=[partner_payload(1)])
    integration = Integration(
        user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="encrypted-value", status="active",
    )
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        result = await odoo_integration.fetch_records(
            integration=integration, resource_type="contacts", page=3, per_page=50, session=None,
        )
    client.search_read_partners.assert_awaited_once()
    args, kwargs = client.search_read_partners.await_args
    assert args[1:3] == (100, 50)
    assert "customer_rank" in args[3]
    assert result["data"][0]["partner_id"] == "1"


@pytest.mark.asyncio
async def test_odoo_sync_is_idempotent_and_uses_shared_history(db_session: AsyncSession):
    user = User(name="Sync Owner", email=f"sync_{uuid.uuid4().hex}@example.com", hashed_password="hashed")
    db_session.add(user)
    await db_session.commit()
    integration = Integration(
        user_id=user.id, provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="api-key", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    pages = [
        {"data": [OdooIntegration.normalize_partner(partner_payload(1, customer_rank=1, supplier_rank=1)), OdooIntegration.normalize_partner(partner_payload(2, supplier_rank=1))], "info": {"more_records": True}},
        {"data": [OdooIntegration.normalize_partner(partner_payload(1, customer_rank=2, supplier_rank=1))], "info": {"more_records": False}},
    ]
    with patch.object(odoo_integration, "fetch_records", new_callable=AsyncMock, side_effect=pages):
        result = await SyncService(db_session).sync_resource(integration, "contacts", incremental=False, per_page=2)
    assert result.status == "completed"
    assert result.records_processed == 3
    assert result.records_inserted == 2
    assert result.records_updated == 1
    count = await db_session.scalar(select(func.count()).select_from(IntegrationRecord).where(IntegrationRecord.integration_id == integration.id))
    assert count == 2
    stored = await db_session.scalar(select(IntegrationRecord.raw_data).where(IntegrationRecord.external_record_id == "1"))
    assert stored["classifications"] == ["customer", "vendor"]


@pytest.mark.asyncio
async def test_odoo_local_reads_are_tenant_scoped(db_session: AsyncSession):
    owner = User(name="Owner", email=f"owner_{uuid.uuid4().hex}@example.com", hashed_password="hashed")
    other = User(name="Other", email=f"other_{uuid.uuid4().hex}@example.com", hashed_password="hashed")
    db_session.add_all([owner, other])
    await db_session.commit()
    owner_int = Integration(user_id=owner.id, provider="odoo", product="erp", connection_name="Owner", api_domain="https://odoo.example.com", status="active")
    other_int = Integration(user_id=other.id, provider="odoo", product="erp", connection_name="Other", api_domain="https://odoo.example.com", status="active")
    db_session.add_all([owner_int, other_int])
    await db_session.commit()
    for current_user, current_int, partner_id in ((owner, owner_int, 1), (other, other_int, 2)):
        db_session.add(IntegrationRecord(
            user_id=current_user.id, integration_id=current_int.id, provider="odoo", product="erp",
            external_organization_id="https://odoo.example.com", resource_type="contacts",
            external_record_id=str(partner_id), raw_data=OdooIntegration.normalize_partner(partner_payload(partner_id, customer_rank=1)),
        ))
    await db_session.commit()
    result = await OdooContactsService(db_session, owner_int).list_local()
    assert [item["partner_id"] for item in result["data"]] == ["1"]


@pytest.mark.asyncio
async def test_odoo_api_errors_are_not_silently_normalized():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(return_value={field: {} for field in OdooIntegration.PARTNER_FIELDS if field != "id"})
    client.search_read_partners = AsyncMock(side_effect=RuntimeError("provider failure"))
    integration = Integration(user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo", api_domain="https://odoo.example.com", access_token="key", status="active")
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        with pytest.raises(RuntimeError, match="provider failure"):
            await odoo_integration.fetch_records(integration=integration, resource_type="contacts", page=1, per_page=25, session=None)


def partner_schema(*missing):
    return {
        field: {}
        for field in OdooIntegration.PARTNER_FIELDS
        if field not in missing and field != "id"
    }


@pytest.mark.asyncio
async def test_odoo_partner_schema_excludes_mobile_without_failing():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(return_value=partner_schema("mobile"))
    client.search_read_partners = AsyncMock(return_value=[partner_payload(1, customer_rank=1)])
    integration = Integration(
        user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="key", status="active",
    )
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        result = await odoo_integration.fetch_records(
            integration=integration, resource_type="contacts", page=1, per_page=25, session=None,
        )
    requested = client.search_read_partners.await_args.args[3]
    assert result["data"][0]["mobile"] is None
    assert "mobile" not in requested
    client.fields_get.assert_awaited_once_with("res.partner")


@pytest.mark.asyncio
async def test_odoo_partner_schema_omits_multiple_optional_fields():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(return_value=partner_schema("mobile", "street2", "commercial_partner_id", "comment"))
    client.search_read_partners = AsyncMock(return_value=[partner_payload(2, supplier_rank=1)])
    integration = Integration(
        user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="key", status="active",
    )
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        result = await odoo_integration.fetch_records(
            integration=integration, resource_type="contacts", page=1, per_page=25, session=None,
        )
    requested = client.search_read_partners.await_args.args[3]
    assert result["data"][0]["classifications"] == ["vendor"]
    assert not set(requested).intersection({"mobile", "street2", "commercial_partner_id", "comment"})


@pytest.mark.asyncio
async def test_odoo_partner_schema_missing_classification_field_fails_actionably():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(return_value=partner_schema("supplier_rank"))
    client.search_read_partners = AsyncMock()
    integration = Integration(
        user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="key", status="active",
    )
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        with pytest.raises(OdooUnsupportedError, match="supplier_rank"):
            await odoo_integration.fetch_records(
                integration=integration, resource_type="contacts", page=1, per_page=25, session=None,
            )
    client.search_read_partners.assert_not_awaited()


@pytest.mark.asyncio
async def test_odoo_partner_field_discovery_failure_does_not_fallback_to_unsupported_fields():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(side_effect=OdooConnectionError("fields_get unavailable", status_code=502))
    client.search_read_partners = AsyncMock()
    integration = Integration(
        user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="key", status="active",
    )
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        with pytest.raises(OdooConnectionError, match="fields_get unavailable"):
            await odoo_integration.fetch_records(
                integration=integration, resource_type="contacts", page=1, per_page=25, session=None,
            )
    client.search_read_partners.assert_not_awaited()


@pytest.mark.asyncio
async def test_odoo_partner_fields_are_discovered_once_for_all_pages():
    client = OdooClient.__new__(OdooClient)
    client.fields_get = AsyncMock(return_value=partner_schema("mobile"))
    client.search_read_partners = AsyncMock(side_effect=[
        [partner_payload(1, customer_rank=1)],
        [partner_payload(2, supplier_rank=1)],
    ])
    integration = Integration(
        user_id=uuid.uuid4(), provider="odoo", product="erp", connection_name="Odoo",
        api_domain="https://odoo.example.com", access_token="key", status="active",
    )
    sync_context = {}
    with patch("app.integrations.odoo.integration.OdooClient", return_value=client):
        first = await odoo_integration.fetch_records(
            integration=integration, resource_type="contacts", page=1, per_page=1,
            session=None, sync_context=sync_context,
        )
        second = await odoo_integration.fetch_records(
            integration=integration, resource_type="contacts", page=2, per_page=1,
            session=None, sync_context=sync_context,
        )
    assert first["data"][0]["classifications"] == ["customer"]
    assert second["data"][0]["classifications"] == ["vendor"]
    assert client.fields_get.await_count == 1
    assert client.search_read_partners.await_args_list[0].args[3] == client.search_read_partners.await_args_list[1].args[3]


@pytest.mark.asyncio
async def test_odoo_partners_endpoint_persists_and_returns_counters(client, db_session: AsyncSession):
    user_id, headers = await register_odoo_test_user(client)
    integration = Integration(
        user_id=user_id, provider="odoo", product="erp", connection_name="Odoo Partners",
        api_domain="https://odoo.example.com", access_token="api-key", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    payload = [
        OdooIntegration.normalize_partner(partner_payload(1, customer_rank=1, parent=None)),
        OdooIntegration.normalize_partner(partner_payload(2, supplier_rank=1, parent=[1, "Partner 1"])),
        OdooIntegration.normalize_partner(partner_payload(3, customer_rank=1, supplier_rank=1, active=False)),
    ]

    with patch.object(odoo_integration, "fetch_records", new_callable=AsyncMock, return_value={"data": payload, "info": {}}):
        response = await client.post(
            f"/api/v1/integrations/odoo/{integration.id}/contacts/refresh?async_mode=false",
            headers=headers,
        )

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    records = await client.get(f"/api/v1/integrations/odoo/{integration.id}/contacts", headers=headers)
    stats = await client.get(f"/api/v1/integrations/odoo/{integration.id}/contacts/stats", headers=headers)
    assert records.status_code == stats.status_code == 200
    assert records.json()["pagination"]["total"] == 3
    assert stats.json() == {"total": 3, "customers": 2, "vendors": 2, "companies": 2, "archived": 1}
    history = (await db_session.execute(
        select(SyncHistory).where(SyncHistory.integration_id == integration.id)
    )).scalar_one()
    assert history.status == "completed"
    assert history.successful_at == history.completed_at


@pytest.mark.asyncio
async def test_odoo_partner_empty_response_completes_without_records(client, db_session: AsyncSession):
    user_id, headers = await register_odoo_test_user(client)
    integration = Integration(
        user_id=user_id, provider="odoo", product="erp", connection_name="Empty Odoo",
        api_domain="https://odoo.example.com", access_token="api-key", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    with patch.object(odoo_integration, "fetch_records", new_callable=AsyncMock, return_value={"data": [], "info": {}}):
        response = await client.post(
            f"/api/v1/integrations/odoo/{integration.id}/contacts/refresh?async_mode=false",
            headers=headers,
        )
    assert response.status_code == 200
    assert response.json()["records_processed"] == 0
    result = await client.get(f"/api/v1/integrations/odoo/{integration.id}/contacts", headers=headers)
    assert result.json()["pagination"]["total"] == 0


@pytest.mark.asyncio
async def test_odoo_partner_api_auth_failure_fails_history_safely(client, db_session: AsyncSession):
    user_id, headers = await register_odoo_test_user(client)
    integration = Integration(
        user_id=user_id, provider="odoo", product="erp", connection_name="Failing Odoo",
        api_domain="https://odoo.example.com", access_token="api-key", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    with patch.object(
        odoo_integration, "fetch_records", new_callable=AsyncMock,
        side_effect=OdooAuthenticationError("Odoo API key rejected", status_code=401),
    ):
        response = await client.post(
            f"/api/v1/integrations/odoo/{integration.id}/contacts/refresh?async_mode=false",
            headers=headers,
        )
    assert response.status_code == 401
    history = (await db_session.execute(
        select(SyncHistory).where(SyncHistory.integration_id == integration.id)
    )).scalar_one()
    assert history.status == "failed"
    assert history.successful_at is None
    assert "api key" in response.json()["message"].lower()


@pytest.mark.asyncio
async def test_odoo_partner_network_failure_fails_history(client, db_session: AsyncSession):
    user_id, headers = await register_odoo_test_user(client)
    integration = Integration(
        user_id=user_id, provider="odoo", product="erp", connection_name="Offline Odoo",
        api_domain="https://odoo.example.com", access_token="api-key", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    with patch.object(
        odoo_integration, "fetch_records", new_callable=AsyncMock,
        side_effect=OdooConnectionError("Odoo instance unavailable", status_code=502),
    ):
        response = await client.post(
            f"/api/v1/integrations/odoo/{integration.id}/contacts/refresh?async_mode=false",
            headers=headers,
        )
    assert response.status_code == 502
    history = (await db_session.execute(
        select(SyncHistory).where(SyncHistory.integration_id == integration.id)
    )).scalar_one()
    assert history.status == "failed"


@pytest.mark.asyncio
async def test_odoo_partner_queue_failure_marks_history_failed(client, db_session: AsyncSession):
    user_id, headers = await register_odoo_test_user(client)
    integration = Integration(
        user_id=user_id, provider="odoo", product="erp", connection_name="Queue Odoo",
        api_domain="https://odoo.example.com", access_token="api-key", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    with patch("app.workers.sync_worker.sync_resource_task.delay", side_effect=RuntimeError("broker unavailable")):
        response = await client.post(
            f"/api/v1/integrations/odoo/{integration.id}/contacts/refresh",
            headers=headers,
        )
    assert response.status_code == 503
    history = (await db_session.execute(
        select(SyncHistory).where(SyncHistory.integration_id == integration.id)
    )).scalar_one()
    assert history.status == "failed"
    assert history.error_message == "Unable to queue Odoo partner synchronization. Retry shortly."
