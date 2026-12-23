"""Number settings read from Backend/.env."""

import os


def positive_int(name: str, default: int) -> int:
    """The setting as a whole number above 0; `default` when unset or invalid."""
    try:
        value = int(os.getenv(name, str(default)).strip().replace("_", "").replace(",", ""))
    except ValueError:
        return default
    return value if value > 0 else default


def max_upload_mb() -> int:
    return positive_int("MAX_UPLOAD_MB", 100)


def max_tickets() -> int:
    return positive_int("MAX_TICKETS", 10_000)
