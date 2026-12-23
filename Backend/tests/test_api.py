from conftest import USER_FORMAT, make_xlsx

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def post(client, content, name="TICKETS.xlsx", sheet=None):
    data = {"sheet": sheet} if sheet else None
    return client.post("/api/excel/read", files={"file": (name, content, XLSX)}, data=data)


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_read_excel(client, user_format_xlsx):
    r = post(client, user_format_xlsx)
    assert r.status_code == 200
    body = r.json()
    assert body["file_name"] == "TICKETS.xlsx" and len(body["tickets"]) == 4
    assert body["tickets"][3]["subject"] == "Problem with PO Extract"


def test_read_specific_sheet(client):
    content = make_xlsx([["x"]], extra_sheets={"Tickets": USER_FORMAT})
    assert post(client, content, sheet="Tickets").json()["sheet"] == "Tickets"


def test_rejects_wrong_extension(client):
    r = post(client, b"a,b", name="tickets.txt")
    assert r.status_code == 400 and ".csv" in r.json()["detail"]


def test_rejects_old_xls(client):
    assert post(client, b"x", name="tickets.xls").status_code == 400


def test_rejects_empty_file(client):
    assert post(client, b"").json()["detail"] == "The file is empty."


def test_rejects_large_file(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1024)
    r = post(client, b"0" * 1025)
    assert r.status_code == 413 and f"{main.MAX_UPLOAD_MB} MB" in r.json()["detail"]


def test_accepts_file_over_old_10_mb_limit(client):
    # Not a workbook, so it fails to open, but it must get past the size check.
    assert post(client, b"0" * (10 * 1024 * 1024 + 1)).status_code == 400


def test_number_settings(monkeypatch):
    from app import settings
    for raw, expected in [("250", 250), (" 50_000 ", 50_000), ("50,000", 50_000), ("abc", 100), ("0", 100), ("-5", 100)]:
        monkeypatch.setenv("MAX_UPLOAD_MB", raw)
        assert settings.max_upload_mb() == expected
    monkeypatch.delenv("MAX_UPLOAD_MB")
    monkeypatch.delenv("MAX_TICKETS", raising=False)
    assert settings.max_upload_mb() == 100 and settings.max_tickets() == 10_000


def test_cors_origins_setting(monkeypatch):
    from app import settings
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert settings.cors_origins() == settings.LOCAL_ORIGINS
    monkeypatch.setenv("CORS_ORIGINS", ' https://tickets.onrender.com/ , "https://a.example.com/app",, http://localhost:5173 ')
    assert settings.cors_origins() == settings.LOCAL_ORIGINS + ["https://tickets.onrender.com", "https://a.example.com"]


def test_cors_allows_only_listed_origins(client):
    def preflight(origin):
        return client.options("/api/excel/read", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization",
        })
    ok = preflight("http://localhost:5173")
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in preflight("https://evil.example.com").headers


def test_read_csv_upload(client):
    r = client.post("/api/excel/read", files={"file": ("tickets.csv", b"SUBJECT,DESC\nA,B\n", "text/csv")})
    assert r.status_code == 200 and r.json()["tickets"][0]["subject"] == "A"


def test_bad_workbook_message(client):
    r = post(client, b"not really excel")
    assert r.status_code == 400 and "could not be opened" in r.json()["detail"]


def test_missing_columns_message(client):
    r = post(client, make_xlsx([["Name"], ["x"]]))
    assert r.status_code == 400 and "SUBJECT" in r.json()["detail"]
