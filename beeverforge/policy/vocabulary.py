"""The areas and roles of ADR-0057 D2 and D3, a leaf that imports nothing."""

from __future__ import annotations

FLOOR = "floor"
PRODUCT = "product"
SCOPES = frozenset({FLOOR, PRODUCT})

VIEWER = "viewer"
REQUESTER = "requester"
PRODUCT_OWNER = "product-owner"
OPERATOR = "operator"
APPROVER = "approver"
ADMIN = "admin"
#: A machine that hands a product to the deployment and nothing else (#263).
PRODUCER = "producer"

ROLES = (VIEWER, REQUESTER, PRODUCT_OWNER, OPERATOR, APPROVER, ADMIN, PRODUCER)

ROLE_AREAS = {
    VIEWER: frozenset(SCOPES),
    REQUESTER: frozenset({PRODUCT}),
    PRODUCT_OWNER: frozenset({PRODUCT}),
    OPERATOR: frozenset({FLOOR}),
    APPROVER: frozenset({FLOOR}),
    ADMIN: frozenset(SCOPES),
    PRODUCER: frozenset({PRODUCT}),
}

ROLE_IMPLIES = {
    VIEWER: frozenset({VIEWER}),
    REQUESTER: frozenset({REQUESTER, VIEWER}),
    PRODUCT_OWNER: frozenset({PRODUCT_OWNER, REQUESTER, VIEWER}),
    OPERATOR: frozenset({OPERATOR, VIEWER}),
    APPROVER: frozenset({APPROVER}),
    ADMIN: frozenset({ADMIN, OPERATOR, REQUESTER, VIEWER}),
    PRODUCER: frozenset({PRODUCER}),
}


def satisfies(held: str, required: str) -> bool:
    return required in ROLE_IMPLIES.get(held, frozenset())


def areas_of(roles) -> frozenset[str]:
    return frozenset().union(*(ROLE_AREAS.get(r, frozenset()) for r in roles)) or frozenset()


def roles_from_group(name: str) -> tuple[str, ...]:
    name = str(name or "").strip()
    if name in ROLES:
        return (name,)
    if name == PRODUCT:
        return (REQUESTER,)
    if name == FLOOR:
        return (OPERATOR,)
    return ()
