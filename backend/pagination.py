"""Shared pagination parsing for the versioned API."""


def parse_pagination(page_value: str | int = 1, limit_value: str | int = 50) -> tuple[int, int]:
    try:
        page, limit = int(page_value), int(limit_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit and page must be integers.") from exc
    if page < 1:
        raise ValueError("page must be at least 1.")
    return page, min(max(limit, 1), 100)
