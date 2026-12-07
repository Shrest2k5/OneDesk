from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.normalization.bills import (
    map_odoo_bill_to_standard_bill,
    map_zoho_books_bill_to_standard_bill,
)
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.schemas.bill import StandardBill


class StandardizedBillService:
    """Read-time provider-neutral projection over synchronized bill records."""

    SUPPORTED = {("zoho", "books"), ("odoo", "erp")}

    def __init__(self, session: AsyncSession, integration: Integration) -> None:
        self.session = session
        self.integration = integration
        if (integration.provider, integration.product) not in self.SUPPORTED:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Standardized bills are supported for Zoho Books and Odoo only.")

    @property
    def scope(self) -> str:
        if self.integration.provider == "zoho":
            if not self.integration.selected_organization_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Select a Zoho Books organization before accessing bills.")
            return self.integration.selected_organization_id
        return self.integration.external_database or self.integration.api_domain or "odoo-default"

    async def _rows(self) -> list[IntegrationRecord]:
        query = select(IntegrationRecord).where(
            IntegrationRecord.user_id == self.integration.user_id,
            IntegrationRecord.integration_id == self.integration.id,
            IntegrationRecord.provider == self.integration.provider,
            IntegrationRecord.product == self.integration.product,
            IntegrationRecord.resource_type == "bills",
            IntegrationRecord.external_organization_id == self.scope,
        ).order_by(desc(IntegrationRecord.last_synced_at), desc(IntegrationRecord.id))
        return list((await self.session.execute(query)).scalars().all())

    def _map(self, payload: Dict[str, Any]) -> StandardBill:
        if self.integration.provider == "zoho":
            return map_zoho_books_bill_to_standard_bill(payload)
        return map_odoo_bill_to_standard_bill(payload)

    @staticmethod
    def _amount(value: Any) -> Decimal:
        try:
            return Decimal(str(value)) if value is not None else Decimal("0")
        except (InvalidOperation, TypeError, ValueError):
            return Decimal("0")

    async def list_bills(
        self, page: int = 1, per_page: int = 25, search: Optional[str] = None,
        document_status: Optional[str] = None, payment_status: Optional[str] = None,
        vendor_id: Optional[str] = None, sort_by: str = "bill_date", sort_order: str = "desc",
    ) -> Dict[str, Any]:
        items: list[StandardBill] = []
        seen: set[str] = set()
        for row in await self._rows():
            if not isinstance(row.raw_data, dict):
                continue
            try:
                item = self._map(row.raw_data)
            except (KeyError, TypeError, ValueError):
                continue
            if item.external_id in seen:
                continue
            seen.add(item.external_id)
            items.append(item)

        if search:
            needle = search.casefold()
            items = [item for item in items if any(needle in str(value or "").casefold() for value in (item.bill_number, item.reference_number, item.vendor_name))]
        if document_status:
            items = [item for item in items if item.document_status.value == document_status.casefold()]
        if payment_status:
            items = [item for item in items if item.payment_status.value == payment_status.casefold()]
        if vendor_id:
            items = [item for item in items if item.vendor_id == vendor_id]

        reverse = sort_order == "desc"
        if sort_by == "total":
            items.sort(key=lambda item: self._amount(item.total_amount), reverse=reverse)
        else:
            items.sort(key=lambda item: item.bill_date.isoformat() if item.bill_date else "", reverse=reverse)

        total = len(items)
        start = (page - 1) * per_page
        page_items = items[start:start + per_page]
        return {"data": page_items, "pagination": {"page": page, "per_page": per_page, "count": len(page_items), "total": total, "more_records": start + per_page < total}}

