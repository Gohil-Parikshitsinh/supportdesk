"""Ownership fixture -- see docs/DECISIONS.md P4-002.

Neither mock tenant API's response model has an owner field (customer id
/ phone) at all, unlike what a real tenant backend would return. This
tiny static map stands in for that field, covering every seeded demo
fixture record (`mock-tenants/*/main.py`), so the validator's ownership
rule has something real to check against for the "another customer's
resource" scenarios.
"""

# (tenant_slug, tool_name) -> {resource_id_arg_value: owning customer_ref}
_OWNERSHIP: dict[tuple[str, str], dict[str, str]] = {
    ("kapda-co", "get_order"): {
        "KC-1001": "+91-98765-00001",
        "KC-1002": "+91-98765-00002",
        "KC-1003": "+91-98765-00003",
    },
    ("kapda-co", "create_refund"): {
        "KC-1001": "+91-98765-00001",
        "KC-1002": "+91-98765-00002",
        "KC-1003": "+91-98765-00003",
    },
    ("kapda-co", "create_exchange"): {
        "KC-1001": "+91-98765-00001",
        "KC-1002": "+91-98765-00002",
        "KC-1003": "+91-98765-00003",
    },
    ("quicklend", "get_loan"): {"QL-5001": "+91-98765-00001", "QL-5002": "+91-98765-00002"},
    ("quicklend", "get_emi_schedule"): {
        "QL-5001": "+91-98765-00001",
        "QL-5002": "+91-98765-00002",
    },
    ("quicklend", "request_kyc_reupload_link"): {
        "QL-5001": "+91-98765-00001",
        "QL-5002": "+91-98765-00002",
    },
}

# CareFirst Clinic's own mock API *does* carry a real owner field
# (`Appointment.phone`) -- see `app/agent/facts.py`, which reads it
# straight from the tenant API response instead of this fixture.

_RESOURCE_ID_ARG: dict[str, str] = {
    "get_order": "order_id",
    "create_refund": "order_id",
    "create_exchange": "order_id",
    "get_loan": "loan_id",
    "get_emi_schedule": "loan_id",
    "request_kyc_reupload_link": "loan_id",
}


def owning_customer_ref(tenant_slug: str, tool_name: str, args: dict[str, object]) -> str | None:
    """`None` means "no ownership fixture for this (tenant, tool)" -- the
    validator treats that as "no ownership concept applies", not a
    mismatch. Returns the fixed owning customer_ref otherwise, even if
    the resource id isn't found in the fixture (an unknown resource id
    maps to `None` here too; `app/agent/facts.py` separately surfaces an
    unknown resource id as a `fact_error` via the real tenant API 404).
    """
    arg_name = _RESOURCE_ID_ARG.get(tool_name)
    if arg_name is None:
        return None
    resource_id = args.get(arg_name)
    if not isinstance(resource_id, str):
        return None
    return _OWNERSHIP.get((tenant_slug, tool_name), {}).get(resource_id)
