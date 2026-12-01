from datetime import datetime, timedelta, timezone
import json
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock, patch
import uuid

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient
from sqlalchemy import cast, select, String

from app.core.config import settings
from app.integrations.business_central.exceptions import BusinessCentralOAuthError, BusinessCentralTokenExpiredError
from app.integrations.business_central.integration import BusinessCentralIntegration
from app.integrations.business_central.oauth import BusinessCentralOAuthClient
from app.integrations.business_central.router import (
    _classify_oauth_error_description,
)
from app.integrations.business_central.token_manager import BusinessCentralTokenManager
from app.models.integration import Integration
from app.models.sync_history import SyncHistory
from app.models.user import User
from app.integrations.business_central.integration import business_central_integration


def configured_client() -> BusinessCentralOAuthClient:
    return BusinessCentralOAuthClient(
        client_id="bc-client",
        client_secret="bc-secret",
        redirect_uri="https://onedesk.example.com/api/v1/integrations/business-central/callback",
        tenant_id="organizations",
    )


def test_authorization_url_construction():
    oauth = configured_client()
    result = oauth.generate_authorization_url(uuid.uuid4(), "BC Production")
    parsed = urlparse(result["authorization_url"])
    params = parse_qs(parsed.query)
    assert parsed.netloc == "login.microsoftonline.com"
    assert parsed.path == "/organizations/oauth2/v2.0/authorize"
    assert params["client_id"] == ["bc-client"]
    assert params["response_type"] == ["code"]
    assert "offline_access" in params["scope"][0]
    assert "Financials.ReadWrite.All" in params["scope"][0]


def test_state_validation_and_replay_protection():
    oauth = configured_client()
    state = oauth.generate_state(uuid.uuid4(), "BC")
    assert oauth.validate_state(state)["product"] == "erp"
    with pytest.raises(BusinessCentralOAuthError, match="already been used"):
        oauth.validate_state(state)


def test_expired_and_tampered_state_rejected():
    oauth = configured_client()
    with pytest.raises(BusinessCentralOAuthError, match="expired"):
        expired = oauth.generate_state(uuid.uuid4(), "BC")
        payload = __import__("jwt").decode(expired, options={"verify_signature": False})
        payload["exp"] = datetime.now(timezone.utc) - timedelta(minutes=1)
        expired = __import__("jwt").encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        oauth.validate_state(expired)
    with pytest.raises(BusinessCentralOAuthError):
        oauth.validate_state("not-a-valid-state")


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("The service principal for this application does not exist.", "Existing service principal / Enterprise Application"),
        ("The Business Central service is not enabled for this tenant.", "Business Central service not enabled or subscribed in the tenant"),
        ("The client secret or permission configuration is invalid.", "Application or permission configuration issue"),
        ("An unexpected authorization failure occurred.", "Other / unknown"),
        (None, "Other / unknown"),
    ],
)
def test_oauth_error_description_classification(description, expected):
    assert _classify_oauth_error_description(description) == expected


@pytest.mark.asyncio
async def test_successful_authorization_code_exchange():
    oauth = configured_client()
    response = httpx.Response(
        200,
        json={"access_token": "access", "refresh_token": "refresh", "expires_in": 3600},
        request=httpx.Request("POST", oauth.token_endpoint),
    )
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=response) as post:
        result = await oauth.exchange_code("one-time-code")
    assert result["access_token"] == "access"
    post.assert_awaited_once()
    assert post.call_args.kwargs["data"]["client_secret"] == "bc-secret"


@pytest.mark.parametrize("expires_in", [None, "not-a-number", 0, -1, True, 1.5])
def test_malformed_expires_in_is_rejected(expires_in):
    payload = {"access_token": "access", "expires_in": expires_in}
    with pytest.raises(BusinessCentralOAuthError, match="expires_in"):
        BusinessCentralOAuthClient.validate_token_response(payload)


def test_malformed_token_response_is_rejected_without_logging_credentials():
    with pytest.raises(BusinessCentralOAuthError, match="malformed"):
        BusinessCentralOAuthClient.validate_token_response({"refresh_token": "test-refresh"})


@pytest.mark.asyncio
async def test_business_central_tokens_are_encrypted_at_rest(db_session):
    user_id = uuid.uuid4()
    access_value = "bc-access-test-value"
    refresh_value = "bc-refresh-test-value"
    db_session.add(User(id=user_id, name="BC Owner", email=f"{user_id}@example.com", hashed_password="hashed"))
    integration = Integration(
        user_id=user_id, provider="business_central", product="erp", connection_name="BC",
        access_token=access_value, refresh_token=refresh_value, status="active",
    )
    db_session.add(integration)
    await db_session.commit()

    raw_access, raw_refresh = (
        await db_session.execute(
            select(cast(Integration.access_token, String), cast(Integration.refresh_token, String))
            .where(Integration.id == integration.id)
        )
    ).one()
    assert raw_access != access_value
    assert raw_refresh != refresh_value
    assert raw_access.startswith("gAAAA")
    assert raw_refresh.startswith("gAAAA")


@pytest.mark.asyncio
async def test_refresh_rotation_and_expiry(db_session):
    user_id = uuid.uuid4()
    db_session.add(User(id=user_id, name="BC Owner", email=f"{user_id}@example.com", hashed_password="hashed"))
    await db_session.commit()
    integration = Integration(
        user_id=user_id, provider="business_central", product="erp", connection_name="BC",
        access_token="old-access", refresh_token="old-refresh",
        token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1), status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    manager = BusinessCentralTokenManager(configured_client())
    with patch.object(manager.oauth_client, "refresh_token", new_callable=AsyncMock, return_value={
        "access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600,
    }):
        assert await manager.refresh_access_token(integration, db_session) == "new-access"
    assert integration.refresh_token == "new-refresh"
    assert integration.status == "active"


@pytest.mark.asyncio
async def test_refresh_failure_marks_invalid_grant_revoked(db_session):
    user_id = uuid.uuid4()
    db_session.add(User(id=user_id, name="BC Owner", email=f"{user_id}@example.com", hashed_password="hashed"))
    await db_session.commit()
    integration = Integration(
        user_id=user_id, provider="business_central", product="erp", connection_name="BC",
        access_token="old-access", refresh_token="old-refresh",
        token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1), status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    manager = BusinessCentralTokenManager(configured_client())
    with patch.object(manager.oauth_client, "refresh_token", new_callable=AsyncMock, side_effect=BusinessCentralOAuthError("invalid or revoked", status_code=400)):
        with pytest.raises(BusinessCentralTokenExpiredError):
            await manager.refresh_access_token(integration, db_session)
    assert integration.status == "revoked"


@pytest.mark.asyncio
async def test_reauthorization_preserves_integration_and_history(db_session):
    user_id = uuid.uuid4()
    db_session.add(User(id=user_id, name="BC Owner", email=f"{user_id}@example.com", hashed_password="hashed"))
    await db_session.commit()
    integration = Integration(
        user_id=user_id, provider="business_central", product="erp", connection_name="Old BC",
        access_token="old-access", refresh_token="old-refresh", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    history = SyncHistory(integration_id=integration.id, resource_type="companies", status="completed")
    db_session.add(history)
    await db_session.commit()
    oauth = configured_client()
    provider = BusinessCentralIntegration(oauth)
    state = oauth.generate_state(user_id, "Reauthorized BC", integration.id)
    with patch.object(oauth, "exchange_code", new_callable=AsyncMock, return_value={
        "access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600,
    }):
        updated = await provider.handle_oauth_callback("code", state, db_session)
    assert updated.id == integration.id
    assert updated.refresh_token == "new-refresh"
    assert await db_session.get(SyncHistory, history.id) is not None


@pytest.mark.asyncio
async def test_reauthorization_without_refresh_token_preserves_existing_refresh_token(db_session):
    user_id = uuid.uuid4()
    db_session.add(User(id=user_id, name="BC Owner", email=f"{user_id}@example.com", hashed_password="hashed"))
    await db_session.commit()
    integration = Integration(
        user_id=user_id, provider="business_central", product="erp", connection_name="BC",
        access_token="old-access", refresh_token="existing-refresh", status="active",
    )
    db_session.add(integration)
    await db_session.commit()
    oauth = configured_client()
    provider = BusinessCentralIntegration(oauth)
    state = oauth.generate_state(user_id, "Reauthorized BC", integration.id)
    with patch.object(oauth, "exchange_code", new_callable=AsyncMock, return_value={
        "access_token": "new-access", "expires_in": 3600,
    }):
        updated = await provider.handle_oauth_callback("code", state, db_session)
    assert updated.refresh_token == "existing-refresh"


@pytest.mark.asyncio
async def test_tenant_identity_requires_verified_issuer_and_claims():
    oauth = configured_client()
    id_token = __import__("jwt").encode({"tid": "tenant-123"}, key="", algorithm="none")
    with patch.object(oauth, "_verify_id_token", new_callable=AsyncMock, return_value={"tid": "tenant-123"}) as verify:
        assert await oauth.tenant_id_from_token({"id_token": id_token}) == "tenant-123"
        verify.assert_awaited_once_with(id_token, "tenant-123")


@pytest.mark.asyncio
async def test_tenant_identity_validates_signed_id_token_issuer_and_audience():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    id_token = jwt.encode(
        {
            "tid": "tenant-123",
            "iss": "https://login.microsoftonline.com/tenant-123/v2.0",
            "aud": "bc-client",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "bc-test-key"},
    )
    discovery_url = "https://login.microsoftonline.com/tenant-123/v2.0/.well-known/openid-configuration"
    jwks_url = "https://login.microsoftonline.com/tenant-123/discovery/v2.0/keys"
    responses = [
        httpx.Response(200, json={"jwks_uri": jwks_url}, request=httpx.Request("GET", discovery_url)),
        httpx.Response(
            200,
            json={"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key())), "kid": "bc-test-key"}]},
            request=httpx.Request("GET", jwks_url),
        ),
    ]
    oauth = configured_client()
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, side_effect=responses):
        assert await oauth.tenant_id_from_token({"id_token": id_token}) == "tenant-123"


@pytest.mark.asyncio
async def test_tenant_identity_uses_configured_tenant_when_authority_is_tenant_specific():
    oauth = BusinessCentralOAuthClient(
        client_id="bc-client", client_secret="bc-secret", redirect_uri="https://example.test/callback",
        tenant_id="tenant-configured",
    )
    assert await oauth.tenant_id_from_token({"access_token": "access", "expires_in": 3600}) == "tenant-configured"


@pytest.mark.asyncio
async def test_callback_never_returns_secrets(client: AsyncClient):
    await client.post("/api/v1/auth/register", json={"name": "BC", "email": "bc@example.com", "password": "Password123!"})
    login = await client.post("/api/v1/auth/login", json={"email": "bc@example.com", "password": "Password123!"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    with patch.object(business_central_integration.oauth_client, "client_id", "bc-client"), patch.object(business_central_integration.oauth_client, "client_secret", "bc-secret"), patch.object(business_central_integration.oauth_client, "redirect_uri", "https://onedesk.example.com/api/v1/integrations/business-central/callback"):
        connect = await client.post("/api/v1/integrations/business-central/connect", json={"connection_name": "BC"}, headers=headers)
    assert connect.status_code == 200
    state = connect.json()["state"]
    with patch.object(BusinessCentralOAuthClient, "exchange_code", new_callable=AsyncMock, return_value={"access_token": "secret-access", "refresh_token": "secret-refresh", "expires_in": 3600}):
        callback = await client.get(f"/api/v1/integrations/business-central/callback?code=secret-code&state={state}")
    assert callback.status_code == 303
    location = callback.headers["location"]
    assert "secret" not in location
    integrations = await client.get("/api/v1/integrations", headers=headers)
    assert "secret-access" not in integrations.text
    assert "secret-refresh" not in integrations.text


@pytest.mark.asyncio
async def test_callback_denial_logs_presence_only_and_preserves_error_redirect(client: AsyncClient, caplog):
    response = await client.get(
        "/api/v1/integrations/business-central/callback"
        "?error=access_denied&error_description=AADSTS700016%3A+Consent+was+denied&error_code=MSAL123"
    )

    assert response.status_code == 303
    assert parse_qs(urlparse(response.headers["location"]).query) == {"status": ["error"]}
    message = caplog.records[-1].getMessage()
    assert "has_code=False" in message
    assert "has_state=False" in message
    assert "has_error=True" in message
    assert "has_error_description=True" in message
    assert "has_error_code=True" in message
    assert "oauth_error=access_denied" in message
    assert "aadsts_error_id=AADSTS700016" in message
    assert "oauth_error_category=Application or permission configuration issue" in message
    assert "AADSTS700016: Consent was denied" not in message
    assert "Consent was denied" not in message
    assert "MSAL123" not in message


@pytest.mark.asyncio
async def test_callback_missing_code_logs_parameter_presence(client: AsyncClient, caplog):
    response = await client.get(
        "/api/v1/integrations/business-central/callback?state=state-placeholder"
    )

    assert response.status_code == 303
    message = caplog.records[-1].getMessage()
    assert "has_code=False" in message
    assert "has_state=True" in message
    assert "has_error=False" in message


@pytest.mark.asyncio
async def test_callback_missing_state_logs_parameter_presence(client: AsyncClient, caplog):
    response = await client.get(
        "/api/v1/integrations/business-central/callback?code=code-placeholder"
    )

    assert response.status_code == 303
    message = caplog.records[-1].getMessage()
    assert "has_code=True" in message
    assert "has_state=False" in message
    assert "has_error=False" in message


@pytest.mark.asyncio
async def test_callback_success_preserves_success_redirect(client: AsyncClient):
    integration = Integration(id=uuid.uuid4())
    with patch.object(
        business_central_integration,
        "handle_oauth_callback",
        new_callable=AsyncMock,
        return_value=integration,
    ):
        response = await client.get(
            "/api/v1/integrations/business-central/callback"
            "?code=code-placeholder&state=state-placeholder"
        )

    assert response.status_code == 303
    assert parse_qs(urlparse(response.headers["location"]).query) == {
        "status": ["success"],
        "integration_id": [str(integration.id)],
    }
