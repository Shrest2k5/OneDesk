import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import uuid
from sqlalchemy import desc, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError

from app.core.logging import logger
from app.integrations.registry import integration_registry
from app.models.integration import Integration
from app.models.sync_history import SyncHistory
from app.repositories.integration_repository import IntegrationRepository
from app.repositories.integration_record_repository import IntegrationRecordRepository

SUPPORTED_RESOURCES_BY_CONNECTION = {
    ("zoho", "crm"): frozenset({"contacts", "leads", "deals", "accounts"}),
    ("zoho", "books"): frozenset({"contacts", "invoices"}),
    ("odoo", "erp"): frozenset({
        "contacts", "customers", "vendors", "invoices", "bills", "credit_notes",
        "payments", "transactions", "journal_entries", "bank_transactions",
    }),
    ("business_central", "erp"): frozenset({
        "customers", "vendors", "contacts", "items", "sales_invoices", "vendor_bills",
        "credit_notes", "payments", "transactions",
    }),
}

# Provider APIs can expose records a little after their source modification
# timestamp, and several providers have second-level timestamp precision.  A
# small overlap makes the next incremental run revisit the boundary safely;
# IntegrationRecord's external identity constraint turns that overlap into an
# update rather than a duplicate row.
INCREMENTAL_OVERLAP = timedelta(minutes=5)


class SyncService:
    """
    Core synchronization service managing on-demand and background sync jobs,
    incremental delta synchronization, error capture, and audit history.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.integration_repo = IntegrationRepository(session)
        self.record_repo = IntegrationRecordRepository(session)

    _local_sync_locks: Dict[str, asyncio.Lock] = {}

    @staticmethod
    def supported_resource_types(integration: Integration):
        return SUPPORTED_RESOURCES_BY_CONNECTION.get(
            (integration.provider.lower().strip(), integration.product.lower().strip()),
            frozenset(),
        )

    @classmethod
    def validate_resource_type(cls, integration: Integration, resource_type: str) -> None:
        resource = (resource_type or "").strip()
        supported = cls.supported_resource_types(integration)
        if not supported:
            raise ValueError(
                f"Synchronization is not supported for provider '{integration.provider}' "
                f"and product '{integration.product}'."
            )
        if resource not in supported:
            supported_names = ", ".join(sorted(supported))
            raise ValueError(
                f"Resource '{resource}' is not supported for {integration.provider} "
                f"{integration.product}. Supported resources: {supported_names}."
            )

    async def get_last_successful_sync(
        self,
        integration_id: uuid.UUID,
        resource_type: str,
    ) -> Optional[SyncHistory]:
        """Find the most recent successfully completed sync job for incremental timestamping."""
        query = (
            select(SyncHistory)
            .where(
                SyncHistory.integration_id == integration_id,
                SyncHistory.resource_type == resource_type,
                SyncHistory.status == "completed",
                SyncHistory.successful_at.is_not(None),
            )
            .order_by(desc(SyncHistory.successful_at))
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    @classmethod
    def _sync_lock_key(cls, integration_id: uuid.UUID, resource_type: str) -> str:
        return f"onedesk:sync:{integration_id}:{resource_type.strip().lower()}"

    @asynccontextmanager
    async def _sync_guard(self, integration_id: uuid.UUID, resource_type: str):
        """Serialize one integration/resource, including across worker processes.

        The local lock covers concurrent requests in one process. PostgreSQL's
        session advisory lock extends that protection across API/Celery
        processes without adding schema state. SQLite and other test/local
        databases use the local lock only.
        """
        key = self._sync_lock_key(integration_id, resource_type)
        local_lock = self._local_sync_locks.setdefault(key, asyncio.Lock())
        async with local_lock:
            bind = self.session.bind
            lock_connection = None
            is_postgres = getattr(getattr(bind, "dialect", None), "name", None) == "postgresql"
            if is_postgres:
                lock_connection = await bind.connect()
                await lock_connection.execute(
                    text("SELECT pg_advisory_lock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": key},
                )
            try:
                yield
            finally:
                if lock_connection is not None:
                    try:
                        await lock_connection.execute(
                            text("SELECT pg_advisory_unlock(hashtextextended(:lock_key, 0))"),
                            {"lock_key": key},
                        )
                    finally:
                        await lock_connection.close()

    async def _active_sync_record(
        self, integration_id: uuid.UUID, resource_type: str
    ) -> Optional[SyncHistory]:
        result = await self.session.execute(
            select(SyncHistory)
            .where(
                SyncHistory.integration_id == integration_id,
                SyncHistory.resource_type == resource_type,
                SyncHistory.status == "in_progress",
            )
            .order_by(desc(SyncHistory.started_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _record_covering_request(
        self,
        integration_id: uuid.UUID,
        resource_type: str,
        request_started_at: datetime,
    ) -> Optional[SyncHistory]:
        """Find a run that was already in progress when this request began."""
        result = await self.session.execute(
            select(SyncHistory)
            .where(
                SyncHistory.integration_id == integration_id,
                SyncHistory.resource_type == resource_type,
                SyncHistory.status.in_(("in_progress", "completed", "failed")),
                # If the caller entered while another request was waiting on
                # the guard, that run may have received its started_at just
                # after this request timestamp.
                SyncHistory.started_at >= request_started_at,
                (SyncHistory.completed_at.is_(None) | (SyncHistory.completed_at > request_started_at)),
            )
            .order_by(desc(SyncHistory.started_at))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def _start_sync_record_unlocked(
        self, integration_id: uuid.UUID, resource_type: str
    ) -> SyncHistory:
        existing = await self._active_sync_record(integration_id, resource_type)
        if existing:
            return existing
        sync_job = SyncHistory(
            integration_id=integration_id,
            resource_type=resource_type,
            status="in_progress",
            records_processed=0,
            started_at=datetime.now(timezone.utc),
        )
        self.session.add(sync_job)
        await self.session.commit()
        await self.session.refresh(sync_job)
        return sync_job

    async def start_sync_record(
        self,
        integration_id: uuid.UUID,
        resource_type: str,
    ) -> SyncHistory:
        """Create or reuse an in-progress SyncHistory record safely."""
        integration = await self.integration_repo.get_by_id(integration_id)
        if not integration:
            raise ValueError(f"Integration with id {integration_id} not found.")
        self.validate_resource_type(integration, resource_type)
        async with self._sync_guard(integration_id, resource_type):
            return await self._start_sync_record_unlocked(integration_id, resource_type)

    async def complete_sync_record(
        self,
        sync_id: uuid.UUID,
        records_count: int,
        records_inserted: int = 0,
        records_updated: int = 0,
        records_failed: int = 0,
    ) -> SyncHistory:
        """Mark a sync job as completed with total records count."""
        query = select(SyncHistory).where(SyncHistory.id == sync_id)
        result = await self.session.execute(query)
        sync_job = result.scalar_one()

        sync_job.status = "completed"
        sync_job.records_processed = records_count
        sync_job.records_inserted = records_inserted
        sync_job.records_updated = records_updated
        sync_job.records_failed = records_failed
        sync_job.completed_at = datetime.now(timezone.utc)
        sync_job.successful_at = sync_job.completed_at if records_failed == 0 else None

        await self.session.commit()
        await self.session.refresh(sync_job)
        return sync_job

    async def fail_sync_record(
        self,
        sync_id: uuid.UUID,
        error_message: str,
        records_processed: Optional[int] = None,
        records_inserted: Optional[int] = None,
        records_updated: Optional[int] = None,
        records_failed: Optional[int] = None,
    ) -> SyncHistory:
        """Mark a sync job as failed with captured error details."""
        query = select(SyncHistory).where(SyncHistory.id == sync_id)
        result = await self.session.execute(query)
        sync_job = result.scalar_one_or_none()
        if not sync_job:
            return None

        sync_job.status = "failed"
        sync_job.error_message = error_message
        sync_job.completed_at = datetime.now(timezone.utc)
        if records_processed is not None:
            sync_job.records_processed = records_processed
        if records_inserted is not None:
            sync_job.records_inserted = records_inserted
        if records_updated is not None:
            sync_job.records_updated = records_updated
        if records_failed is not None:
            sync_job.records_failed = records_failed

        await self.session.commit()
        await self.session.refresh(sync_job)
        return sync_job

    async def retry_sync_record(self, sync_id: uuid.UUID) -> Optional[SyncHistory]:
        """Return a retrying execution to in_progress without losing its audit row."""
        query = select(SyncHistory).where(SyncHistory.id == sync_id)
        result = await self.session.execute(query)
        sync_job = result.scalar_one_or_none()
        if not sync_job:
            return None
        sync_job.status = "in_progress"
        sync_job.error_message = None
        sync_job.completed_at = None
        await self.session.commit()
        return sync_job

    async def recover_abandoned_syncs(self, stale_after: timedelta = timedelta(hours=2)) -> int:
        """Fail only executions older than the worker's maximum task lifetime.

        This is intended for an operator/periodic cleanup job. The two-hour
        default is deliberately above Celery's one-hour hard limit, so active
        tasks are not interrupted by recovery.
        """
        cutoff = datetime.now(timezone.utc) - stale_after
        result = await self.session.execute(
            update(SyncHistory)
            .where(SyncHistory.status == "in_progress", SyncHistory.started_at < cutoff)
            .values(
                status="failed",
                completed_at=datetime.now(timezone.utc),
                error_message="Execution abandoned after exceeding the recovery grace period.",
            )
        )
        await self.session.commit()
        return result.rowcount or 0

    async def sync_resource(
        self,
        integration: Integration,
        resource_type: str,
        incremental: bool = True,
        sync_id: Optional[uuid.UUID] = None,
        fail_on_error: bool = True,
        per_page: int = 200,
    ) -> SyncHistory:
        """
        Execute full or incremental synchronization of an ERP resource type
        (contacts, leads, deals, accounts) across all available pages.
        """
        if integration.provider == "business_central" and integration.status != "active":
            raise ValueError(
                f"Business Central integration is in status '{integration.status}'; select a company before syncing."
            )

        self.validate_resource_type(integration, resource_type)

        provider = integration_registry.get(integration.provider, integration.product)
        if not provider:
            raise ValueError(f"Unsupported ERP provider '{integration.provider}'")

        request_started_at = datetime.now(timezone.utc)
        async with self._sync_guard(integration.id, resource_type):
            # Create the audit job before doing external work. A queued API request
            # passes its existing row so the worker updates the row the caller sees.
            sync_job = (
                await self._get_sync_record(sync_id)
                if sync_id
                else (
                    await self._active_sync_record(integration.id, resource_type)
                    or await self._record_covering_request(
                        integration.id, resource_type, request_started_at
                    )
                    or await self._start_sync_record_unlocked(integration.id, resource_type)
                )
            )
            if sync_job is None:
                raise ValueError(f"Sync execution {sync_id} not found")
            if sync_job.integration_id != integration.id or sync_job.resource_type != resource_type:
                raise ValueError(f"Sync execution {sync_job.id} does not match this integration/resource")
            # A duplicate task arriving after completion must be idempotent.
            if sync_job.status in {"completed", "failed"}:
                return sync_job
            sync_job.status = "in_progress"
            await self.session.commit()

            # Determine delta sync timestamp with an overlap. The overlap is
            # intentionally based on the last successful completion, never on
            # the current run's start or an incomplete/failed execution.
            modified_since: Optional[str] = None
            if incremental:
                last_sync = await self.get_last_successful_sync(integration.id, resource_type)
                if last_sync and last_sync.successful_at:
                    watermark = last_sync.successful_at
                    if watermark.tzinfo is None:
                        watermark = watermark.replace(tzinfo=timezone.utc)
                    watermark = watermark.astimezone(timezone.utc) - INCREMENTAL_OVERLAP
                    modified_since = watermark.strftime("%Y-%m-%dT%H:%M:%SZ")

            total_records = 0
            total_inserted = 0
            total_updated = 0
            total_failed = 0
            page = 1
            per_page = max(1, min(per_page, 500))
            sync_job_id = sync_job.id
            provider_context: Dict[str, Any] = {}

            try:
                while True:
                    response = await provider.fetch_records(
                        integration=integration,
                        resource_type=resource_type,
                        page=page,
                        per_page=per_page,
                        modified_since=modified_since,
                        session=self.session,
                        sync_context=provider_context,
                    )

                    items = response.get("data", [])
                    total_records += len(items)

                    page_inserted = page_updated = page_failed = 0
                    for item in items:
                        try:
                            external_organization_id = (
                                integration.selected_organization_id
                                if integration.product == "books"
                                else integration.external_account_id
                            )
                            if integration.provider == "odoo":
                                external_organization_id = integration.external_database or integration.api_domain or "odoo-default"
                            elif integration.provider == "business_central":
                                external_organization_id = integration.business_central_company_id
                            stored_resource_type = "contacts" if (integration.provider == "odoo" and resource_type in {"contacts", "customers", "vendors"}) else resource_type
                            outcome = await self.record_repo.upsert(
                                user_id=integration.user_id,
                                integration_id=integration.id,
                                provider=integration.provider,
                                product=integration.product,
                                external_organization_id=external_organization_id,
                                resource_type=stored_resource_type,
                                payload=item,
                            )
                            if outcome == "inserted":
                                page_inserted += 1
                            else:
                                page_updated += 1
                        except (ValueError, TypeError, KeyError) as exc:
                            page_failed += 1
                            logger.warning("Skipping invalid %s record during sync: %s", resource_type, type(exc).__name__)

                    total_inserted += page_inserted
                    total_updated += page_updated
                    total_failed += page_failed
                    # Commit each page so records from completed pages survive a later
                    # provider failure, while the final successful_at remains unset.
                    await self.session.commit()

                    info = response.get("info", {})
                    more_records = info.get("more_records", False)

                    if not more_records or not items:
                        break

                    page += 1

                return await self.complete_sync_record(
                    sync_job.id, total_records, total_inserted, total_updated, total_failed
                )

            except Exception as exc:
                logger.error(f"Sync failed for integration {integration.id} [{resource_type}]: {exc}")
                # A failed page-level database operation must not poison the session
                # used to record the failed execution. Provider/API errors leave the
                # transaction usable; only roll back actual database exceptions.
                if isinstance(exc, SQLAlchemyError):
                    await self.session.rollback()
                if fail_on_error:
                    await self.fail_sync_record(
                        sync_job_id,
                        str(exc),
                        total_records,
                        total_inserted,
                        total_updated,
                        total_failed,
                    )
                raise

    async def _get_sync_record(self, sync_id: uuid.UUID) -> Optional[SyncHistory]:
        result = await self.session.execute(select(SyncHistory).where(SyncHistory.id == sync_id))
        return result.scalar_one_or_none()

    async def get_history_by_integration(
        self,
        integration_id: uuid.UUID,
        limit: int = 50,
    ) -> List[SyncHistory]:
        """Fetch historical synchronization runs for an integration."""
        query = (
            select(SyncHistory)
            .where(SyncHistory.integration_id == integration_id)
            .order_by(desc(SyncHistory.started_at))
            .limit(limit)
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

