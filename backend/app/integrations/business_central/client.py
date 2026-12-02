from decimal import Decimal
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlparse

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import logger
from app.core.security import sanitize_data
from app.integrations.business_central.exceptions import BusinessCentralOAuthError, BusinessCentralTokenExpiredError
from app.integrations.business_central.token_manager import BusinessCentralTokenManager, business_central_token_manager
from app.models.integration import Integration


class BusinessCentralAPIError(Exception):
    def __init__(self, message: str, status_code: int, details: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.details = details or {}


class BusinessCentralClient:
    """HTTP client for official Business Central cloud APIs."""

    def __init__(
        self,
        integration: Integration,
        session: AsyncSession,
        token_manager: Optional[BusinessCentralTokenManager] = None,
    ) -> None:
        self.integration = integration
        self.session = session
        self.token_manager = token_manager or business_central_token_manager
        self.base_url = settings.BUSINESS_CENTRAL_API_BASE_URL.rstrip("/")

    def _api_url(self, environment_name: str, path: str = "companies") -> str:
        environment = quote(environment_name.strip(), safe="")
        return f"{self.base_url}/v2.0/{environment}/api/v2.0/{path.lstrip('/')}"

    def _admin_url(self, path: str) -> str:
        version = getattr(settings, "BUSINESS_CENTRAL_ADMIN_API_VERSION", "v2.29")
        return f"{self.base_url}/admin/{version}/{path.lstrip('/')}"

    def _validate_next_link(self, next_link: str) -> str:
        parsed = urlparse(next_link)
        base = urlparse(self.base_url)
        if parsed.scheme != "https" or parsed.netloc.lower() != base.netloc.lower():
            raise BusinessCentralAPIError("Business Central returned an unsafe pagination link.", 502)
        return next_link

    RESOURCE_ENDPOINTS = {
        "customers": ("customers",), "vendors": ("vendors",),
        "contacts": ("contacts",), "items": ("items",),
        "sales_invoices": ("salesInvoices",), "vendor_bills": ("purchaseInvoices",),
        "sales_credit_notes": ("salesCreditMemos",), "purchase_credit_notes": ("purchaseCreditMemos",),
        "customer_payments": ("customerPayments",), "vendor_payments": ("vendorPayments",),
        "transactions": ("generalLedgerEntries",),
        "credit_notes": ("salesCreditMemos", "purchaseCreditMemos"),
        "payments": ("customerPayments", "vendorPayments"),
    }

    @staticmethod
    def _json_safe(value: Any) -> Any:
        if isinstance(value, Decimal):
            return format(value, "f")
        if isinstance(value, list):
            return [BusinessCentralClient._json_safe(item) for item in value]
        if isinstance(value, dict):
            return {key: BusinessCentralClient._json_safe(item) for key, item in value.items()}
        return value

    @staticmethod
    def _money(value: Any) -> Any:
        if value is None or value == "":
            return value
        try:
            return format(Decimal(str(value)), "f")
        except (TypeError, ValueError, ArithmeticError):
            return value

    async def _request(
        self,
        method: str,
        url: str,
        *,
        retry_on_401: bool = True,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        try:
            token = await self.token_manager.get_valid_access_token(self.integration, self.session)
        except BusinessCentralTokenExpiredError:
            raise
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                response = await client.request(method, url, headers=headers, params=params)
            except httpx.TimeoutException as exc:
                raise BusinessCentralAPIError("Business Central request timed out.", 504) from exc
            except httpx.RequestError as exc:
                logger.warning("Business Central API network failure: %s", type(exc).__name__)
                raise BusinessCentralAPIError("Business Central could not be reached.", 502) from exc

        if response.status_code == 401 and retry_on_401:
            await self.token_manager.refresh_access_token(self.integration, self.session, force=True)
            return await self._request(method, url, retry_on_401=False, params=params)

        try:
            payload = response.json(parse_float=Decimal) if response.content else {}
        except Exception:
            payload = {}
        if response.status_code >= 400:
            error = payload.get("error", {}) if isinstance(payload, dict) else {}
            message = error.get("message") if isinstance(error, dict) else None
            raise BusinessCentralAPIError(
                message or "Business Central rejected the request.",
                response.status_code,
                sanitize_data(payload),
            )
        return payload if isinstance(payload, dict) else {}

    async def list_environments(self) -> Dict[str, Any]:
        """List environments through Admin Center, with verified production fallback."""
        try:
            payload = await self._request(
                "GET", self._admin_url("applications/BusinessCentral/environments")
            )
            environments = payload.get("value", [])
            return {"data": [self._normalize_environment(item) for item in environments], "source": "admin_center"}
        except BusinessCentralAPIError as exc:
            if exc.status_code not in {401, 403, 404}:
                raise
            logger.info("Business Central Admin Center environment discovery unavailable; verifying production fallback")
            try:
                await self.list_companies("production")
            except BusinessCentralAPIError as fallback_exc:
                if fallback_exc.status_code in {401, 403, 404}:
                    raise BusinessCentralAPIError(
                        "Business Central environments are unavailable and production could not be accessed.",
                        fallback_exc.status_code,
                        fallback_exc.details,
                    ) from fallback_exc
                raise
            return {
                "data": [{"name": "production", "type": "production", "status": "verified"}],
                "source": "verified_production_fallback",
                "warning": "Admin Center environment discovery requires additional tenant permissions.",
            }

    @staticmethod
    def _normalize_environment(item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "name": str(item.get("name") or item.get("environmentName") or "").strip(),
            "type": item.get("type") or item.get("environmentType"),
            "status": item.get("status"),
            "application_version": item.get("applicationVersion"),
            "raw": item,
        }

    async def list_companies(self, environment_name: str) -> List[Dict[str, Any]]:
        """Return all companies visible to the delegated Business Central user."""
        url = self._api_url(environment_name)
        companies: List[Dict[str, Any]] = []
        next_url: Optional[str] = url
        while next_url:
            payload = await self._request("GET", next_url)
            page = payload.get("value", [])
            if not isinstance(page, list):
                raise BusinessCentralAPIError("Business Central returned an invalid companies response.", 502)
            companies.extend(self._normalize_company(item) for item in page if isinstance(item, dict))
            raw_next = payload.get("@odata.nextLink") or payload.get("@odata.nextlink")
            next_url = self._validate_next_link(raw_next) if raw_next else None
        return companies

    async def list_resource(
        self,
        environment_name: str,
        company_id: str,
        resource_name: str,
        modified_since: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch every page of one standard API resource for one company."""
        if not company_id.strip() or not resource_name.strip():
            raise BusinessCentralAPIError("Business Central company and resource are required.", 400)
        endpoints = self.RESOURCE_ENDPOINTS.get(resource_name.strip())
        if not endpoints:
            raise BusinessCentralAPIError(f"Unsupported Business Central resource '{resource_name}'.", 400)
        safe_company_id = quote(company_id.strip(), safe="-")
        records: List[Dict[str, Any]] = []
        filter_field = "lastModifiedDateTime" if resource_name in {
            "sales_invoices", "vendor_bills", "sales_credit_notes", "purchase_credit_notes",
            "customer_payments", "vendor_payments", "transactions", "credit_notes", "payments",
        } else "systemModifiedAt"
        seen_records = set()
        for endpoint in endpoints:
            safe_resource = quote(endpoint, safe="")
            url = self._api_url(environment_name, f"companies({safe_company_id})/{safe_resource}")
            params: Optional[Dict[str, Any]] = {"$filter": f"{filter_field} ge {modified_since}"} if modified_since else None
            next_url: Optional[str] = url
            first_request = True
            while next_url:
                payload = await self._request("GET", next_url, params=params if first_request else None)
                first_request = False
                page = payload.get("value", [])
                if not isinstance(page, list):
                    raise BusinessCentralAPIError(f"Business Central returned an invalid {endpoint} response.", 502)
                for item in page:
                    if isinstance(item, dict):
                        record = self._json_safe(item)
                        record_key = (endpoint, str(record.get("id") or ""))
                        if record_key[1] and record_key in seen_records:
                            continue
                        if record_key[1]:
                            seen_records.add(record_key)
                        if resource_name in {"credit_notes", "payments"}:
                            record["_onedesk_source_resource"] = endpoint
                        records.append(record)
                raw_next = payload.get("@odata.nextLink") or payload.get("@odata.nextlink")
                next_url = self._validate_next_link(raw_next) if raw_next else None
        return records

    @staticmethod
    def _address(item: Dict[str, Any]) -> Dict[str, Any]:
        fields = {
            "line1": item.get("addressLine1"), "line2": item.get("addressLine2"),
            "city": item.get("city"), "state": item.get("state"),
            "country": item.get("country"), "postal_code": item.get("postalCode"),
        }
        return {key: value for key, value in fields.items() if value not in (None, "")}

    @classmethod
    def _base_record(cls, item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": item.get("id"),
            "external_id": str(item["id"]) if item.get("id") is not None else None,
            "display_name": item.get("displayName") or item.get("name"),
            "email": item.get("email"),
            "phone": item.get("phoneNumber") or item.get("phone"),
            "address": cls._address(item),
            "currency": item.get("currencyCode"),
            "status": item.get("status") or ("blocked" if item.get("blocked") is True else None),
            "created_at": item.get("systemCreatedAt"),
            "updated_at": item.get("systemModifiedAt") or item.get("lastModifiedDateTime"),
            "raw_data": item,
        }

    @classmethod
    def normalize_record(cls, resource_type: str, item: Dict[str, Any]) -> Dict[str, Any]:
        if resource_type in {"sales_invoices", "vendor_bills", "sales_credit_notes", "purchase_credit_notes", "credit_notes", "customer_payments", "vendor_payments", "payments", "transactions"}:
            item = dict(item)
            for key in {
                "totalAmountIncludingTax", "remainingAmount", "totalAmountExcludingTax", "totalTaxAmount",
                "amount", "debitAmount", "creditAmount", "additionalCurrencyDebitAmount", "additionalCurrencyCreditAmount",
            }:
                if key in item:
                    item[key] = cls._money(item[key])
        result = cls._base_record(item)
        if resource_type == "customers":
            result["customer_number"] = item.get("number")
        elif resource_type == "vendors":
            result["vendor_number"] = item.get("number")
        elif resource_type == "contacts":
            result.update({"contact_number": item.get("number"), "company_name": item.get("companyName"), "company_id": item.get("companyId")})
        elif resource_type == "items":
            result.update({
                "item_number": item.get("number"), "description": item.get("displayName") or item.get("description"),
                "unit_price": item.get("unitPrice"), "unit_of_measure": item.get("unitOfMeasureCode"),
                "inventory": item.get("inventory"), "unit_cost": item.get("unitCost"),
            })
        elif resource_type in {"sales_invoices", "vendor_bills", "sales_credit_notes", "purchase_credit_notes", "credit_notes"}:
            source = item.get("_onedesk_source_resource")
            is_purchase = resource_type in {"vendor_bills", "purchase_credit_notes"} or source == "purchaseCreditMemos"
            is_credit = resource_type in {"sales_credit_notes", "purchase_credit_notes", "credit_notes"}
            result.update({
                "document_number": item.get("number"),
                "external_document_number": item.get("externalDocumentNumber"),
                "customer_name": item.get("customerName") or item.get("billToName"),
                "vendor_name": item.get("vendorName") or item.get("buyFromVendorName"),
                "document_date": item.get("invoiceDate") or item.get("postingDate"),
                "invoice_date": item.get("invoiceDate"), "posting_date": item.get("postingDate"),
                "due_date": item.get("dueDate"), "currency_code": item.get("currencyCode"),
                "total_amount": cls._money(item.get("totalAmountIncludingTax")), "remaining_amount": cls._money(item.get("remainingAmount")),
                "status": item.get("status"), "document_type": "purchase" if is_purchase else "sales",
                "credit_note_type": "purchase" if is_purchase and is_credit else "sales" if is_credit else None,
            })
        elif resource_type in {"customer_payments", "vendor_payments", "payments"}:
            source = item.get("_onedesk_source_resource")
            result.update({
                "document_number": item.get("documentNumber"), "posting_date": item.get("postingDate"),
                "related_invoice": item.get("appliesToInvoiceNumber"), "related_invoice_id": item.get("appliesToInvoiceId"),
                "amount": cls._money(item.get("amount")), "currency_code": item.get("currencyCode"),
                "payment_type": "vendor" if resource_type == "vendor_payments" or source == "vendorPayments" else "customer",
                "description": item.get("description"),
            })
        elif resource_type == "transactions":
            result.update({
                "entry_number": item.get("entryNumber"), "posting_date": item.get("postingDate"),
                "document_number": item.get("documentNumber"), "account_number": item.get("accountNumber"),
                "description": item.get("description"), "debit_amount": cls._money(item.get("debitAmount")),
                "credit_amount": cls._money(item.get("creditAmount")),
            })
        else:
            raise BusinessCentralAPIError(f"Unsupported Business Central resource '{resource_type}'", 400)
        return result

    @staticmethod
    def _normalize_company(item: Dict[str, Any]) -> Dict[str, Any]:
        company_id = item.get("id")
        display_name = item.get("displayName") or item.get("name")
        return {
            "id": str(company_id).strip() if company_id is not None else "",
            "display_name": str(display_name).strip() if display_name is not None else "",
            "name": item.get("name"),
            "raw": item,
        }
