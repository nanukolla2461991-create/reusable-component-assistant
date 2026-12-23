from datetime import datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app  # note: this loads Backend/.env into the environment

from app import auth, components  # noqa: E402

AI_SETTINGS = ("AI_PROVIDER", "AI_MODE", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY",
               "APP_PASSWORD")


@pytest.fixture(autouse=True)
def isolate_ai_settings(monkeypatch):
    """Tests must not depend on (or spend) the real keys or password in Backend/.env."""
    for name in AI_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COMPONENTS_URL", "")  # no real component library in tests (test_components fakes one)
    auth.reset_for_tests()
    components.clear_cache()


def make_xlsx(rows: list[list], extra_sheets: dict[str, list[list]] | None = None, title: str = "Sheet1") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    for name, sheet_rows in (extra_sheets or {}).items():
        s = wb.create_sheet(name)
        for r in sheet_rows:
            s.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# The layout of the user's TICKETS.xlsx: SUBJECT, DESC.
USER_FORMAT = [
    ["SUBJECT", "DESC"],
    ["Gross Sales Item / Org SPE in SIOP Export Petmate report",
     "I noticed that the SIOP Export Petmate report shows different Gross $ in months prior to current."],
    ["ASN charges 12.16.2026.xlsx",
     "Please see attached spreadsheet.  MCX is claiming missing/inaccurate/unusable ASN for 850 PO."],
    ["Oracle - Ship stage lanes empty but unavailable",
     "Ship stage lanes 62 and 57 have not been used since 11/13/26 and are unavailable for assignment."],
    ["Problem with PO Extract",
     "I have attempted to extract/export and print PO#384190 from Oracle and I have been receiving errors."],
]

WITH_EXTRAS = [
    ["Ticket ID", "Title", "Description", "Priority", "Opened"],
    ["INC-1", "Printer down", "DC2 printer not printing", "High", datetime(2026, 12, 20, 9, 30)],
    ["INC-2", "VPN slow", "VPN slow since morning", None, datetime(2026, 12, 21)],
]


@pytest.fixture
def user_format_xlsx() -> bytes:
    return make_xlsx(USER_FORMAT)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
