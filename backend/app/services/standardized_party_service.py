from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.normalization.parties import (
    map_odoo_partner_to_standard_party,
    map_zoho_books_contact_to_standard_party,
)
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.schemas.party import PartyType, StandardParty


class StandardizedPartyService:
    """Read-time provider-neutral party projection over synchronized records."""

    def __init__(self, session: AsyncSession, integration: Integration) -> None:
        self.session = session
        self.integration = integration

    @property
    def scope(self) -> str:
        if self.integration.provider == "zoho" and self.integration.product == "books":
            if not self.integration.selected_organization_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Select a Zoho Books organization before accessing parties.")
            return self.integration.selected_organization_id
        return self.integration.external_database or self.integration.api_domain or "odoo-default"

    async def _rows(self) -> list[IntegrationRecord]:
        query = select(IntegrationRecord).where(
            IntegrationRecord.user_id == self.integration.user_id,
            IntegrationRecord.integration_id == self.integration.id,
            IntegrationRecord.provider == self.integration.provider,
            IntegrationRecord.product == self.integration.product,
            IntegrationRecord.resource_type == "contacts",
            IntegrationRecord.external_organization_id == self.scope,
        ).order_by(desc(IntegrationRecord.last_synced_at))
        return list((await self.session.execute(query)).scalars().all())

    def _map(self, payload: Dict[str, Any]) -> StandardParty:
        if self.integration.provider == "zoho" and self.integration.product == "books":
            return map_zoho_books_contact_to_standard_party(payload)
        if self.integration.provider == "odoo" and self.integration.product == "erp":
            return map_odoo_partner_to_standard_party(payload)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Standardized parties are not supported for this integration.")

    async def list_parties(
        self,
        page: int = 1,
        per_page: int = 25,
        search: Optional[str] = None,
        party_type: Optional[PartyType] = None,
        include_archived: bool = True,
        sort_by: str = "name",
        sort_order: str = "asc",
    ) -> Dict[str, Any]:
        items: list[StandardParty] = []
        for row in await self._rows():
            if not isinstance(row.raw_data, dict):
                continue
            try:
                items.append(self._map(row.raw_data))
            except (KeyError, TypeError, ValueError):
                # Historical records may predate the common provider shape.
                continue

        if party_type:
            items = [item for item in items if party_type in item.party_types]
        if not include_archived:
            items = [item for item in items if item.is_active is not False]
        if search:
            needle = search.casefold()
            items = [item for item in items if any(
                needle in str(value or "").casefold()
                for value in (item.display_name, item.legal_name, item.email, item.phone, item.mobile)
            )]

        reverse = sort_order == "desc"
        if sort_by == "created_at":
            items.sort(key=lambda item: item.source_created_at or datetime.min, reverse=reverse)
        elif sort_by == "updated_at":
            items.sort(key=lambda item: item.source_updated_at or datetime.min, reverse=reverse)
        else:
            items.sort(key=lambda item: (item.display_name or item.legal_name or "").casefold(), reverse=reverse)

        total = len(items)
        start = (page - 1) * per_page
        page_items = items[start:start + per_page]
        return {
            "data": page_items,
            "pagination": {
                "page": page,
                "per_page": per_page,
                "count": len(page_items),
                "total": total,
                "more_records": start + per_page < total,
            },
        }
