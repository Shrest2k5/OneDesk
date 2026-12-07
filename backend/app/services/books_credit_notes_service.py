from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.zoho.books_client import ZohoBooksClient
from app.integrations.zoho.exceptions import ZohoAPIError
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.models.sync_history import SyncHistory
from app.repositories.integration_record_repository import IntegrationRecordRepository


class BooksCreditNotesService:
    """Zoho Books customer credit-note document synchronization only."""

    RESOURCE_TYPE = "customer_credit_notes"

    def __init__(self, session: AsyncSession, integration: Integration) -> None:
        self.session = session
        self.integration = integration
        self.records = IntegrationRecordRepository(session)

    def _organization(self) -> str:
        if not self.integration.selected_organization_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Select a Zoho Books organization first.")
        return self.integration.selected_organization_id

    async def synchronize(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> SyncHistory:
        organization = self._organization()
        job = SyncHistory(
            integration_id=self.integration.id,
            resource_type=self.RESOURCE_TYPE,
            status="in_progress",
            started_at=datetime.now(timezone.utc),
        )
        self.session.add(job)
        await self.session.commit()

        processed = inserted = updated = failed = 0
        try:
            client = ZohoBooksClient(self.integration, self.session)
            page = 1
            while True:
                response = await client.list_customer_credit_notes_page(
                    organization, page, 200, start_date, end_date
                )
                items = response["items"]
                for item in items:
                    processed += 1
                    try:
                        outcome = await self.records.upsert(
                            self.integration.user_id,
                            self.integration.id,
                            "zoho",
                            "books",
                            organization,
                            self.RESOURCE_TYPE,
                            item,
                        )
                        inserted += outcome == "inserted"
                        updated += outcome == "updated"
                    except (ValueError, TypeError, KeyError):
                        failed += 1
                await self.session.commit()
                if not response["page_context"].get("has_more_page", False) or not items:
                    break
                page += 1

            job.status = "completed" if not failed else "failed"
            job.successful_at = datetime.now(timezone.utc) if not failed else None
            job.error_message = "Some records could not be persisted." if failed else None
        except Exception as exc:
            await self.session.rollback()
            job = (await self.session.execute(select(SyncHistory).where(SyncHistory.id == job.id))).scalar_one()
            job.status = "failed"
            if isinstance(exc, ZohoAPIError) and exc.status_code in {401, 403}:
                job.error_message = f"Zoho Books authorization failed (HTTP {exc.status_code}): {exc}"
            else:
                job.error_message = str(exc)

        job.records_processed = processed
        job.records_inserted = inserted
        job.records_updated = updated
        job.records_failed = failed
        job.completed_at = datetime.now(timezone.utc)
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def rows(self):
        organization = self._organization()
        query = select(IntegrationRecord).where(
            IntegrationRecord.user_id == self.integration.user_id,
            IntegrationRecord.integration_id == self.integration.id,
            IntegrationRecord.provider == "zoho",
            IntegrationRecord.product == "books",
            IntegrationRecord.resource_type == self.RESOURCE_TYPE,
            IntegrationRecord.external_organization_id == organization,
        ).order_by(desc(IntegrationRecord.last_synced_at))
        return list((await self.session.execute(query)).scalars().all())

    async def status(self) -> Dict[str, Any]:
        query = select(SyncHistory).where(
            SyncHistory.integration_id == self.integration.id,
            SyncHistory.resource_type == self.RESOURCE_TYPE,
        ).order_by(desc(SyncHistory.started_at)).limit(1)
        latest = (await self.session.execute(query)).scalar_one_or_none()
        return {
            "sync_id": str(latest.id) if latest else None,
            "status": latest.status if latest else "never_synced",
            "error": latest.error_message if latest and latest.status == "failed" else None,
            "last_successful_sync": latest.successful_at if latest else None,
        }
