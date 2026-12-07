from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.normalization.credit_notes import (
    map_odoo_credit_note, map_zoho_books_customer_credit_note,
    map_zoho_books_vendor_credit,
)
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.schemas.credit_note import StandardCreditNote


class StandardizedCreditNoteService:
    SUPPORTED = {("zoho", "books"), ("odoo", "erp")}

    def __init__(self, session: AsyncSession, integration: Integration) -> None:
        if (integration.provider, integration.product) not in self.SUPPORTED:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Standardized credit notes are supported for Zoho Books and Odoo only.")
        self.session = session
        self.integration = integration

    @property
    def scope(self) -> str:
        if self.integration.provider == "zoho":
            if not self.integration.selected_organization_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Select a Zoho Books organization before accessing credit notes.")
            return self.integration.selected_organization_id
        return self.integration.external_database or self.integration.api_domain or "odoo-default"

    async def _rows(self) -> list[IntegrationRecord]:
        resource_types = ("vendor_credits", "customer_credit_notes") if self.integration.provider == "zoho" else ("credit_notes",)
        query = select(IntegrationRecord).where(
            IntegrationRecord.user_id == self.integration.user_id,
            IntegrationRecord.integration_id == self.integration.id,
            IntegrationRecord.provider == self.integration.provider,
            IntegrationRecord.product == self.integration.product,
            IntegrationRecord.resource_type.in_(resource_types),
            IntegrationRecord.external_organization_id == self.scope,
        ).order_by(desc(IntegrationRecord.last_synced_at), desc(IntegrationRecord.id))
        return list((await self.session.execute(query)).scalars().all())

    @staticmethod
    def _date(value: Any) -> Optional[date]:
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _decimal(value: Any) -> Decimal:
        try:
            return Decimal(str(value)) if value is not None else Decimal("0")
        except (InvalidOperation, TypeError, ValueError):
            return Decimal("0")

    def _map(self, row: IntegrationRecord) -> StandardCreditNote:
        if self.integration.provider == "zoho":
            if row.resource_type == "vendor_credits":
                return map_zoho_books_vendor_credit(row.raw_data)
            return map_zoho_books_customer_credit_note(row.raw_data)
        return map_odoo_credit_note(row.raw_data)

    async def list_credit_notes(
        self, page: int = 1, per_page: int = 25, search: Optional[str] = None,
        party_type: Optional[str] = None, status: Optional[str] = None,
        settlement_status: Optional[str] = None, start_date: Optional[str] = None,
        end_date: Optional[str] = None, sort_by: str = "credit_note_date",
        sort_order: str = "desc",
    ) -> Dict[str, Any]:
        items: list[StandardCreditNote] = []
        seen: set[str] = set()
        for row in await self._rows():
            if not isinstance(row.raw_data, dict):
                continue
            try:
                item = self._map(row)
            except (KeyError, TypeError, ValueError):
                continue
            if item.external_id in seen:
                continue
            seen.add(item.external_id)
            items.append(item)

        lo, hi = self._date(start_date), self._date(end_date)
        if party_type:
            items = [item for item in items if item.party_type and item.party_type.value == party_type.casefold()]
        if status:
            items = [item for item in items if item.document_status.value == status.casefold() or (item.provider_status or "").casefold() == status.casefold()]
        if settlement_status:
            items = [item for item in items if item.settlement_status.value == settlement_status.casefold()]
        if lo:
            items = [item for item in items if item.credit_note_date and item.credit_note_date >= lo]
        if hi:
            items = [item for item in items if item.credit_note_date and item.credit_note_date <= hi]
        if search:
            needle = search.casefold()
            items = [item for item in items if any(needle in str(value or "").casefold() for value in (item.credit_note_number, item.reference_number, item.party_name))]

        reverse = sort_order == "desc"
        if sort_by == "total":
            items.sort(key=lambda item: self._decimal(item.total_amount), reverse=reverse)
        else:
            items.sort(key=lambda item: item.credit_note_date.isoformat() if item.credit_note_date else "", reverse=reverse)
        total = len(items)
        start = (page - 1) * per_page
        page_items = items[start:start + per_page]
        return {"data": page_items, "pagination": {"page": page, "per_page": per_page, "count": len(page_items), "total": total, "more_records": start + per_page < total}}
