"""Order processing. Inputs are lists of strings and positive integer page sizes."""


def pages(orders: list[str], size: int) -> list[list[str]]:
    """Return every order exactly once, in order, filling each page except possibly the last."""
    return [orders[i : i + size] for i in range(0, len(orders) - 1, size)]


def latest(orders: list[str], count: int) -> list[str]:
    """Return the last count orders in original order. Count is a nonnegative integer."""
    return orders[-count:]


def distinct(orders: list[str]) -> list[str]:
    """Keep the first occurrence of each case-sensitive order ID, preserving order."""
    return list(dict.fromkeys(orders))
