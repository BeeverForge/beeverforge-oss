"""The totals of an invoice — a generic fixture for the readiness replay."""


def total(lines):
    return sum(line["amount"] for line in lines)
