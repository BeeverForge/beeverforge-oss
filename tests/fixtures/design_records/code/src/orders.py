"""Orders. Kept in a relational store (ADR-0001) and never deleted (ADR-0002)."""


def cancel(order: dict) -> dict:
    return {**order, "cancelled": True}
