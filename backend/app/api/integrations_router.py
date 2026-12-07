from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import cast, func, String, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_db
from app.models.user import User
from app.models.integration_record import IntegrationRecord
from app.services.integration_service import IntegrationService
from app.integrations.business_central.client import BusinessCentralAPIError
from app.schemas.invoice import StandardizedInvoicesResponse
from app.schemas.bill import StandardizedBillsResponse
from app.schemas.party import PartyType, StandardizedPartiesResponse
from app.schemas.credit_note import StandardizedCreditNotesResponse
from app.schemas.payment import StandardizedPaymentsResponse
from app.services.standardized_invoice_service import StandardizedInvoiceService
from app.services.standardized_party_service import StandardizedPartyService
from app.services.standardized_bill_service import StandardizedBillService
from app.services.standardized_credit_note_service import StandardizedCreditNoteService
from app.services.standardized_payment_service import StandardizedPaymentService

router = APIRouter(prefix="/integrations", tags=["Integration Management"])


class IntegrationResponse(BaseModel):
    id: uuid.UUID
    provider: str
    product: str
    connection_name: str
    external_account_id: Optional[str] = None
    external_database: Optional[str] = None
    status: str
    api_domain: Optional[str] = None
    token_expires_at: Optional[datetime] = None
    selected_organization_id: Optional[str] = None
    business_central_tenant_id: Optional[str] = None
    business_central_environment_name: Optional[str] = None
    business_central_company_id: Optional[str] = None
    business_central_company_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


@router.get(
    "",
    response_model=List[IntegrationResponse],
    status_code=status.HTTP_200_OK,
    summary="List all connected ERP integrations for current user",
)
async def list_integrations(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Retrieve all ERP connections belonging to the authenticated user.
    Tokens are strictly excluded from the response payload.
    """
    service = IntegrationService(session)
    return await service.list_user_integrations(current_user.id)


@router.get(
    "/{integration_id}",
    response_model=IntegrationResponse,
    status_code=status.HTTP_200_OK,
    summary="Get integration connection details",
)
async def get_integration(
    integration_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Get connection details for a specific integration with tenant ownership verification.
    """
    service = IntegrationService(session)
    return await service.get_user_integration(current_user.id, integration_id)


@router.get(
    "/{integration_id}/status",
    status_code=status.HTTP_200_OK,
    summary="Check live connection status against remote ERP provider",
)
async def check_integration_status(
    integration_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Query the external ERP API (e.g. Zoho CRM org API) to verify token validity and connectivity.
    """
    service = IntegrationService(session)
    return await service.get_integration_status(current_user.id, integration_id)


class SyncRequest(BaseModel):
    resource_type: str = "contacts"
    incremental: bool = True
    async_mode: bool = False
    per_page: int = Field(default=200, ge=1, le=500)


class SyncHistoryResponse(BaseModel):
    id: uuid.UUID
    integration_id: uuid.UUID
    resource_type: str
    status: str
    records_processed: int
    records_inserted: int
    records_updated: int
    records_failed: int
    started_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class BusinessCentralRecordResponse(BaseModel):
    id: uuid.UUID
    external_record_id: str
    external_organization_id: str
    resource_type: str
    raw_data: Dict[str, Any]
    source_created_at: Optional[datetime] = None
    source_modified_at: Optional[datetime] = None
    last_synced_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BusinessCentralRecordsResponse(BaseModel):
    data: List[BusinessCentralRecordResponse]
    pagination: Dict[str, Any]


@router.get(
    "/{integration_id}/standardized/invoices",
    response_model=StandardizedInvoicesResponse,
    status_code=status.HTTP_200_OK,
    summary="List provider-neutral standardized invoices",
)
async def list_standardized_invoices(
    integration_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=500),
    search: Optional[str] = Query(None, max_length=200),
    document_status: Optional[str] = Query(None, max_length=50),
    payment_status: Optional[str] = Query(None, max_length=50),
    customer_id: Optional[str] = Query(None, max_length=100),
    sort_by: str = Query("invoice_date", pattern="^(invoice_date|total)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    integration = await IntegrationService(session).get_user_integration(current_user.id, integration_id)
    if (integration.provider, integration.product) not in {("zoho", "books"), ("odoo", "erp")}:
        raise HTTPException(status_code=400, detail="Standardized invoices are supported for Zoho Books and Odoo only.")
    result = await StandardizedInvoiceService(session, integration).list_invoices(
        page=page, per_page=per_page, search=search, document_status=document_status,
        payment_status=payment_status, customer_id=customer_id, sort_by=sort_by, sort_order=sort_order,
    )
    return result


@router.get(
    "/{integration_id}/standardized/bills",
    response_model=StandardizedBillsResponse,
    status_code=status.HTTP_200_OK,
    summary="List provider-neutral standardized vendor bills",
)
async def list_standardized_bills(
    integration_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=500),
    search: Optional[str] = Query(None, max_length=200),
    document_status: Optional[str] = Query(None, max_length=50),
    payment_status: Optional[str] = Query(None, max_length=50),
    vendor_id: Optional[str] = Query(None, max_length=100),
    sort_by: str = Query("bill_date", pattern="^(bill_date|total)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    integration = await IntegrationService(session).get_user_integration(current_user.id, integration_id)
    if (integration.provider, integration.product) not in {("zoho", "books"), ("odoo", "erp")}:
        raise HTTPException(status_code=400, detail="Standardized bills are supported for Zoho Books and Odoo only.")
    return await StandardizedBillService(session, integration).list_bills(
        page=page, per_page=per_page, search=search, document_status=document_status,
        payment_status=payment_status, vendor_id=vendor_id, sort_by=sort_by, sort_order=sort_order,
    )


@router.get(
    "/{integration_id}/standardized/credit-notes",
    response_model=StandardizedCreditNotesResponse,
    status_code=status.HTTP_200_OK,
    summary="List provider-neutral standardized credit notes",
)
async def list_standardized_credit_notes(
    integration_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=500),
    search: Optional[str] = Query(None, max_length=200),
    party_type: Optional[str] = Query(None, pattern="^(customer|vendor)$"),
    status: Optional[str] = Query(None, max_length=50),
    settlement_status: Optional[str] = Query(None, max_length=50),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    sort_by: str = Query("credit_note_date", pattern="^(credit_note_date|total)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    integration = await IntegrationService(session).get_user_integration(current_user.id, integration_id)
    return await StandardizedCreditNoteService(session, integration).list_credit_notes(
        page=page, per_page=per_page, search=search, party_type=party_type,
        status=status, settlement_status=settlement_status, start_date=start_date,
        end_date=end_date, sort_by=sort_by, sort_order=sort_order,
    )


@router.get(
    "/{integration_id}/standardized/payments",
    response_model=StandardizedPaymentsResponse,
    status_code=status.HTTP_200_OK,
    summary="List provider-neutral standardized payments",
)
async def list_standardized_payments(
    integration_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=500),
    search: Optional[str] = Query(None, max_length=200),
    direction: Optional[str] = Query(None, pattern="^(inbound|outbound)$"),
    party_type: Optional[str] = Query(None, pattern="^(customer|vendor)$"),
    status: Optional[str] = Query(None, max_length=50),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    sort_by: str = Query("payment_date", pattern="^(payment_date|amount)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    integration = await IntegrationService(session).get_user_integration(current_user.id, integration_id)
    return await StandardizedPaymentService(session, integration).list_payments(
        page=page, per_page=per_page, search=search, direction=direction,
        party_type=party_type, status=status, start_date=start_date,
        end_date=end_date, sort_by=sort_by, sort_order=sort_order,
    )


@router.get(
    "/{integration_id}/standardized/parties",
    response_model=StandardizedPartiesResponse,
    status_code=status.HTTP_200_OK,
    summary="List provider-neutral standardized parties",
)
async def list_standardized_parties(
    integration_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=500),
    search: Optional[str] = Query(None, max_length=200),
    party_type: Optional[PartyType] = Query(None),
    include_archived: bool = True,
    sort_by: str = Query("name", pattern="^(name|created_at|updated_at)$"),
    sort_order: str = Query("asc", pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    integration = await IntegrationService(session).get_user_integration(current_user.id, integration_id)
    if (integration.provider, integration.product) not in {("zoho", "books"), ("odoo", "erp")}:
        raise HTTPException(status_code=400, detail="Standardized parties are supported for Zoho Books and Odoo only.")
    return await StandardizedPartyService(session, integration).list_parties(
        page=page, per_page=per_page, search=search, party_type=party_type,
        include_archived=include_archived, sort_by=sort_by, sort_order=sort_order,
    )


@router.get(
    "/{integration_id}/records",
    response_model=BusinessCentralRecordsResponse,
    status_code=status.HTTP_200_OK,
    summary="List synchronized Business Central records",
)
async def list_business_central_records(
    integration_id: uuid.UUID,
    resource_type: str = "contacts",
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=25, ge=1, le=100),
    search: Optional[str] = None,
    subtype: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """Return persisted records for the selected Business Central company only."""
    integration = await IntegrationService(session).get_user_integration(current_user.id, integration_id)
    if integration.provider != "business_central" or integration.product != "erp":
        raise HTTPException(status_code=400, detail="This is not a Business Central integration.")
    if resource_type not in {
        "customers", "vendors", "contacts", "items", "sales_invoices", "vendor_bills",
        "credit_notes", "payments", "transactions",
    }:
        raise HTTPException(status_code=400, detail="Unsupported Business Central resource.")
    subtype_options = {
        "credit_notes": {"sales", "purchase"},
        "payments": {"customer", "vendor"},
    }
    if subtype is not None and subtype not in subtype_options.get(resource_type, set()):
        raise HTTPException(status_code=400, detail="Unsupported subtype for this Business Central resource.")
    if not integration.business_central_company_id:
        raise HTTPException(status_code=409, detail="Select a Business Central company before viewing synchronized data.")

    page = max(page, 1)
    query = select(IntegrationRecord).where(
        IntegrationRecord.user_id == current_user.id,
        IntegrationRecord.integration_id == integration.id,
        IntegrationRecord.provider == "business_central",
        IntegrationRecord.product == "erp",
        IntegrationRecord.resource_type == resource_type,
        IntegrationRecord.external_organization_id == integration.business_central_company_id,
    )
    if search and search.strip():
        query = query.where(cast(IntegrationRecord.raw_data, String).ilike(f"%{search.strip()}%"))
    if subtype:
        subtype_field = "credit_note_type" if resource_type == "credit_notes" else "payment_type"
        query = query.where(IntegrationRecord.raw_data[subtype_field].as_string() == subtype)

    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    result = await session.execute(
        query.order_by(IntegrationRecord.last_synced_at.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    records = list(result.scalars().all())
    return {
        "data": records,
        "pagination": {
            "page": page,
            "per_page": per_page,
            "count": len(records),
            "total": int(total or 0),
            "more_records": page * per_page < int(total or 0),
        },
    }


@router.post(
    "/{integration_id}/sync",
    response_model=SyncHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Trigger on-demand or background synchronization",
)
async def trigger_sync(
    integration_id: uuid.UUID,
    request: SyncRequest = SyncRequest(),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Trigger data synchronization for a specific ERP integration.
    Verifies tenant ownership. If async_mode is true, dispatches to Celery background worker.
    """
    int_service = IntegrationService(session)
    integration = await int_service.get_user_integration(current_user.id, integration_id)

    if integration.provider == "business_central" and (
        integration.status != "active"
        or not integration.business_central_environment_name
        or not integration.business_central_company_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Select a Business Central environment and company before synchronization.",
        )

    from app.services.sync_service import SyncService
    sync_service = SyncService(session)
    try:
        sync_service.validate_resource_type(integration, request.resource_type)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if request.async_mode:
        from app.workers.sync_worker import sync_resource_task
        sync_job = await sync_service.start_sync_record(integration.id, request.resource_type)
        task = sync_resource_task.delay(
            integration_id=str(integration.id),
            resource_type=request.resource_type,
            incremental=request.incremental,
            sync_id=str(sync_job.id),
            per_page=request.per_page,
        )
        return sync_job

    # Synchronous inline execution
    try:
        sync_job = await sync_service.sync_resource(
            integration=integration,
            resource_type=request.resource_type,
            incremental=request.incremental,
            per_page=request.per_page,
        )
    except BusinessCentralAPIError as exc:
        raise _business_central_sync_error(exc) from exc
    return sync_job


def _business_central_sync_error(exc: BusinessCentralAPIError) -> HTTPException:
    """Map provider failures to stable, non-sensitive API responses."""
    if exc.status_code == 401:
        return HTTPException(status_code=401, detail="Business Central authentication failed. Reauthorize the connection.")
    if exc.status_code == 403:
        return HTTPException(status_code=403, detail="Business Central denied access to this resource.")
    if exc.status_code == 404:
        return HTTPException(status_code=404, detail="The requested Business Central resource was not found.")
    if exc.status_code == 429:
        return HTTPException(status_code=429, detail="Business Central is rate limiting requests. Retry shortly.")
    if exc.status_code in {408, 504}:
        return HTTPException(status_code=504, detail="Business Central did not respond in time. Retry shortly.")
    if exc.status_code >= 500:
        return HTTPException(status_code=502, detail="Business Central is temporarily unavailable. Retry shortly.")
    return HTTPException(status_code=502, detail="Business Central synchronization failed. Retry shortly.")


@router.get(
    "/{integration_id}/sync-history",
    response_model=List[SyncHistoryResponse],
    status_code=status.HTTP_200_OK,
    summary="Get synchronization history and job logs for an integration",
)
async def get_sync_history(
    integration_id: uuid.UUID,
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Retrieve historical synchronization audit logs for an integration.
    """
    int_service = IntegrationService(session)
    await int_service.get_user_integration(current_user.id, integration_id)

    from app.services.sync_service import SyncService
    sync_service = SyncService(session)
    return await sync_service.get_history_by_integration(integration_id, limit=limit)


@router.delete(
    "/{integration_id}",
    status_code=status.HTTP_200_OK,
    summary="Disconnect and delete an ERP connection",
)
async def disconnect_integration(
    integration_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    """
    Disconnect and remove an ERP integration.
    Associated background sync histories are automatically cascade-deleted.
    """
    service = IntegrationService(session)
    await service.delete_user_integration(current_user.id, integration_id)
    return {
        "status": "success",
        "message": f"Integration '{integration_id}' disconnected successfully.",
    }

