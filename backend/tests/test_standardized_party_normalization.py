from app.integrations.normalization.parties import map_odoo_partner_to_standard_party


def test_odoo_false_nullable_partner_values_become_none_but_booleans_survive():
    party = map_odoo_partner_to_standard_party({
        "id": 17, "name": "Vendor", "display_name": "Vendor", "active": False,
        "is_company": True, "email": False, "phone": False, "mobile": False,
        "street": False, "street2": False, "city": False, "zip": False,
        "parent_id": False, "commercial_partner_id": [17, "Vendor"],
        "state_id": False, "country_id": False, "customer_rank": 0,
        "supplier_rank": 2, "create_date": False, "write_date": False,
    })
    assert party.email is None and party.phone is None and party.mobile is None
    assert party.address is None
    assert party.parent_external_id is None
    assert party.is_active is False
    assert party.is_company is True
    assert party.party_types
