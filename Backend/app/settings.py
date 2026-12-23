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


LOCAL_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173", "http://127.0.0.1:4173"]


def cors_origins() -> list[str]:
    """Browser origins allowed to call the API: the local dev/preview servers plus CORS_ORIGINS,
    a comma-separated list such as https://tickets-frontend.onrender.com. A trailing slash or
    path is dropped, because a browser's Origin header never has one."""
    extra = []
    for item in os.getenv("CORS_ORIGINS", "").split(","):
        item = item.strip().strip('"').strip("'")
        if not item:
            continue
        if item == "*":
            extra.append("*")
            continue
        scheme, sep, rest = item.partition("://")
        extra.append(f"{scheme}{sep}{rest.split('/')[0]}" if sep else item.rstrip("/"))
    return list(dict.fromkeys(LOCAL_ORIGINS + extra))
