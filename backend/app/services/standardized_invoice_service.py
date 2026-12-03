from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.normalization.invoices import map_odoo_invoice, map_zoho_books_invoice
from app.models.integration import Integration
from app.models.integration_record import IntegrationRecord
from app.schemas.invoice import StandardInvoice


class StandardizedInvoiceService:
    """Read-time provider-neutral invoice projection.

    This service deliberately does not write records or alter existing provider
    services. It scopes the query from the authenticated Integration object and
    normalizes each persisted payload at read time.
    """

    def __init__(self, session: AsyncSession, integration: Integration) -> None:
        self.session = session
        self.integration = integration

    @property
    def scope(self) -> str:
        if self.integration.provider == "zoho" and self.integration.product == "books":
            if not self.integration.selected_organization_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Select a Zoho Books organization before accessing invoices.")
            return self.integration.selected_organization_id
        return self.integration.external_database or self.integration.api_domain or "odoo-default"

    def _map(self, payload: Dict[str, Any]) -> StandardInvoice:
        if self.integration.provider == "zoho" and self.integration.product == "books":
            return map_zoho_books_invoice(payload)
        if self.integration.provider == "odoo" and self.integration.product == "erp":
            return map_odoo_invoice(payload)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Standardized invoices are not supported for this integration.")

    async def _rows(self) -> list[IntegrationRecord]:
        query = select(IntegrationRecord).where(
            IntegrationRecord.user_id == self.integration.user_id,
            IntegrationRecord.integration_id == self.integration.id,
            IntegrationRecord.provider == self.integration.provider,
            IntegrationRecord.product == self.integration.product,
            IntegrationRecord.resource_type == "invoices",
            IntegrationRecord.external_organization_id == self.scope,
        ).order_by(desc(IntegrationRecord.last_synced_at))
        return list((await self.session.execute(query)).scalars().all())

    @staticmethod
    def _decimal(value: Any) -> Decimal:
        try:
            return Decimal(str(value or 0))
        except (InvalidOperation, TypeError, ValueError):
            return Decimal("0")

    async def list_invoices(
        self,
        page: int = 1,
        per_page: int = 25,
        search: Optional[str] = None,
        document_status: Optional[str] = None,
        payment_status: Optional[str] = None,
        customer_id: Optional[str] = None,
        sort_by: str = "invoice_date",
        sort_order: str = "desc",
    ) -> Dict[str, Any]:
        items = [self._map(row.raw_data) for row in await self._rows() if isinstance(row.raw_data, dict)]
        if search:
            needle = search.casefold()
            items = [item for item in items if needle in str(item.invoice_number or "").casefold() or needle in str(item.customer_name or "").casefold()]
        if document_status:
            items = [item for item in items if item.document_status.value == document_status.casefold()]
        if payment_status:
            items = [item for item in items if item.payment_status.value == payment_status.casefold()]
        if customer_id:
            items = [item for item in items if item.customer_id == customer_id]

        reverse = sort_order == "desc"
        if sort_by == "total":
            items.sort(key=lambda item: item.total_amount, reverse=reverse)
        else:
            items.sort(key=lambda item: item.invoice_date.isoformat() if item.invoice_date else "", reverse=reverse)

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
