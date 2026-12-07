from datetime import datetime
from typing import Any, Dict, Iterable, Optional, Tuple

from app.schemas.party import PartyType, StandardAddress, StandardParty


def _odoo_optional(value: Any) -> Any:
    """Odoo uses JSON false for empty nullable fields; retain real booleans."""
    return None if value is False else value


def _datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _many2one(value: Any) -> Optional[Tuple[str, Optional[str]]]:
    value = _odoo_optional(value)
    if isinstance(value, dict):
        identifier = value.get("id")
        if identifier is None:
            return None
        return str(identifier), _odoo_optional(value.get("name"))
    if isinstance(value, (list, tuple)) and value:
        return str(value[0]), _odoo_optional(value[1]) if len(value) > 1 else None
    return None


def _types(values: Iterable[Any]) -> list[PartyType]:
    found = set()
    for value in values:
        if isinstance(value, (list, tuple, set)):
            found.update(_types(value))
            continue
        if value:
            for part in str(value).replace(";", ",").split(","):
                normalized = part.strip().casefold().replace(" ", "_")
                if normalized in {"customer", "customers"}:
                    found.add(PartyType.CUSTOMER)
                elif normalized in {"vendor", "vendors", "supplier", "suppliers"}:
                    found.add(PartyType.VENDOR)
                elif normalized == "contact":
                    found.add(PartyType.CONTACT)
                elif normalized in {"organization", "organisation", "company"}:
                    found.add(PartyType.ORGANIZATION)
    return [party_type for party_type in PartyType if party_type in found]


def _provider_fields(payload: Dict[str, Any], mapped: set[str]) -> Dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in mapped}


def map_zoho_books_contact_to_standard_party(payload: Dict[str, Any]) -> StandardParty:
    contact_id = payload.get("contact_id", payload.get("id"))
    if contact_id is None:
        raise ValueError("Zoho Books contact is missing contact_id")

    party_types = _types((
        payload.get("contact_type"),
        payload.get("contact_type_formatted"),
        "customer" if payload.get("is_customer") is True else None,
        "vendor" if payload.get("is_vendor") is True else None,
    ))
    mapped = {
        "contact_id", "id", "contact_type", "contact_type_formatted", "is_customer", "is_vendor",
        "contact_name", "name", "company_name", "email", "phone", "created_time", "last_modified_time",
    }
    return StandardParty(
        id=str(contact_id),
        external_id=str(contact_id),
        party_types=party_types,
        display_name=payload.get("contact_name") or payload.get("name"),
        legal_name=payload.get("company_name"),
        email=payload.get("email"),
        phone=payload.get("phone"),
        source_created_at=_datetime(payload.get("created_time")),
        source_updated_at=_datetime(payload.get("last_modified_time")),
        provider_fields=_provider_fields(payload, mapped),
        raw_payload=payload,
    )


def map_odoo_partner_to_standard_party(payload: Dict[str, Any]) -> StandardParty:
    partner_id = payload.get("id", payload.get("partner_id"))
    if partner_id is None:
        raise ValueError("Odoo partner is missing id")

    parent = _many2one(payload.get("parent_id", payload.get("parent")))
    commercial = _many2one(payload.get("commercial_partner_id", payload.get("commercial_partner")))
    customer_rank = payload.get("customer_rank", 0)
    supplier_rank = payload.get("supplier_rank", 0)
    try:
        is_customer = int(customer_rank or 0) > 0
    except (TypeError, ValueError):
        is_customer = False
    try:
        is_vendor = int(supplier_rank or 0) > 0
    except (TypeError, ValueError):
        is_vendor = False

    address_values = {
        "street": _odoo_optional(payload.get("street")),
        "street2": _odoo_optional(payload.get("street2")),
        "city": _odoo_optional(payload.get("city")),
        "postal_code": _odoo_optional(payload.get("zip", payload.get("postal_code"))),
        "state": _many2one(payload.get("state_id", payload.get("state"))),
        "country": _many2one(payload.get("country_id", payload.get("country"))),
    }
    state = address_values["state"]
    country = address_values["country"]
    address_values["state"] = state[1] if state else None
    address_values["country"] = country[1] if country else None
    address = StandardAddress(**address_values) if any(value is not None for value in address_values.values()) else None

    mapped = {
        "id", "partner_id", "name", "display_name", "active", "is_company", "company_type", "type",
        "contact_type", "parent_id", "parent", "commercial_partner_id", "commercial_partner", "email",
        "phone", "mobile", "street", "street2", "city", "zip", "postal_code", "state_id", "state",
        "country_id", "country", "customer_rank", "supplier_rank", "classifications", "create_date",
        "created_at", "write_date", "updated_at",
    }
    party_types = []
    if is_customer:
        party_types.append(PartyType.CUSTOMER)
    if is_vendor:
        party_types.append(PartyType.VENDOR)
    if not party_types and (payload.get("type") or payload.get("contact_type")):
        party_types = _types((payload.get("type"), payload.get("contact_type")))
    return StandardParty(
        id=str(partner_id),
        external_id=str(partner_id),
        party_types=party_types,
        display_name=_odoo_optional(payload.get("name")) or _odoo_optional(payload.get("display_name")),
        legal_name=_odoo_optional(payload.get("name")) if payload.get("is_company") else None,
        email=_odoo_optional(payload.get("email")),
        phone=_odoo_optional(payload.get("phone")),
        mobile=_odoo_optional(payload.get("mobile")),
        is_company=payload.get("is_company") if isinstance(payload.get("is_company"), bool) else None,
        is_active=payload.get("active") if isinstance(payload.get("active"), bool) else None,
        parent_external_id=parent[0] if parent else None,
        commercial_external_id=commercial[0] if commercial else None,
        address=address,
        source_created_at=_datetime(payload.get("create_date", payload.get("created_at"))),
        source_updated_at=_datetime(payload.get("write_date", payload.get("updated_at"))),
        provider_fields=_provider_fields(payload, mapped),
        raw_payload=payload,
    )
