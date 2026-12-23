"""The connection to the Reusable Component Assistant, against a fake RCA (no real server needed)."""
import json

import httpx
import pytest

from app import components
from test_ai import ANALYSIS, TICKET
from test_ai_gemini import gemini_response, use_fake_gemini

SEARCH_RESULTS = [  # RCA returns files, best first; several can belong to one component
    {"id": 101, "component_id": 12035, "comp_name": "PO \x02Extract\x03 Outbound", "comp_type": "Interface",
     "module": "PO", "comp_status": "APPROVED", "attachment_type": "TEMPLATE",
     "file_name": "PO_Outbound_Interface.doc", "blob_bytes": 52224, "snippet": "SECRET CODE BODY"},
    {"id": 102, "component_id": 12035, "comp_name": "PO Extract Outbound", "comp_type": "Interface",
     "module": "PO", "comp_status": "APPROVED", "attachment_type": "CODE", "file_name": "po_extract.sql",
     "blob_bytes": 900, "snippet": "SELECT ..."},
    {"id": 201, "component_id": 13003, "comp_name": "PO PDF PRINT Report", "comp_type": "Report",
     "module": "Purchasing", "comp_status": "APPROVED", "attachment_type": "CODE",
     "file_name": "TTKPOPDFPRINT.rdf", "blob_bytes": 120000, "snippet": "..."},
] + [
    {"id": 300 + i, "component_id": 20000 + i, "comp_name": f"Other {i}", "comp_type": "", "module": "",
     "comp_status": "PENDING", "attachment_type": "DOCUMENT", "file_name": f"other{i}.doc", "blob_bytes": 10,
     "snippet": ""} for i in range(6)
]
DESCRIPTIONS = {101: "Extracts approved POs to the outbound interface file.", 201: "Prints POs as PDF."}


class FakeRCA:
    def __init__(self, nl_fails=False, down=False, download_status=200):
        self.nl_fails, self.down, self.download_status = nl_fails, down, download_status
        self.searches = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        path, params = request.url.path, dict(request.url.params)
        if path == "/api/stats":
            return httpx.Response(200, json={"components": 5649, "files": 6387})
        if path == "/api/search":
            self.searches.append(params)
            if params["nl"] == "true" and self.nl_fails:
                return httpx.Response(503, json={"detail": "Could not connect to Gemini"})
            return httpx.Response(200, json={"results": SEARCH_RESULTS, "total": len(SEARCH_RESULTS)})
        if path.endswith("/download"):
            if self.download_status != 200:
                return httpx.Response(self.download_status, json={"detail": "The file couldn't be read from Oracle: ORA-12541"})
            return httpx.Response(200, content=b"file-bytes", headers={
                "content-type": "application/msword",
                "content-disposition": "attachment; filename*=UTF-8''PO_Outbound_Interface.doc"})
        if path.startswith("/api/files/"):
            file_id = int(path.rsplit("/", 1)[1])
            other = [{"id": 102, "file_name": "po_extract.sql", "attachment_type": "CODE", "blob_bytes": 900}] \
                if file_id == 101 else []
            return httpx.Response(200, json={"comp_description": DESCRIPTIONS.get(file_id, ""), "other_files": other})
        return httpx.Response(404)


@pytest.fixture
def rca(monkeypatch):
    fake = FakeRCA()
    monkeypatch.setenv("COMPONENTS_URL", "http://rca.test")
    monkeypatch.setattr(components, "client", lambda timeout: httpx.AsyncClient(
        base_url="http://rca.test", transport=httpx.MockTransport(fake.handler)))
    return fake


def analyze(client, ticket=TICKET):
    return client.post("/api/ai/analyze", json={"ticket": ticket})


def test_components_are_found_grouped_and_described(client, rca, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    body = analyze(client).json()
    comps = body["components"]
    assert [c["component_id"] for c in comps] == [12035, 13003, 20000, 20001, 20002]  # top 5, files grouped
    first = comps[0]
    assert first["name"] == "PO Extract Outbound"  # search-hit marks removed
    assert first["description"] == DESCRIPTIONS[101] and first["status"] == "APPROVED" and first["module"] == "PO"
    assert [f["file_name"] for f in first["files"]] == ["PO_Outbound_Interface.doc", "po_extract.sql"]
    assert body["components_note"] is None
    assert rca.searches[0]["nl"] == "true" and rca.searches[0]["q"].startswith("Problem with PO Extract. ")


def test_plain_search_is_used_when_gemini_assisted_search_fails(client, rca, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    rca.nl_fails = True
    assert len(analyze(client).json()["components"]) == 5
    assert [s["nl"] for s in rca.searches] == ["true", "false"]


def test_the_ai_gets_names_and_descriptions_but_never_file_contents(client, rca, monkeypatch):
    fake = use_fake_gemini(monkeypatch, gemini_response(parsed=ANALYSIS.model_copy(update={
        "suggested_components": ["po extract outbound", "Invented Component", "PO PDF PRINT Report"]})))
    body = analyze(client).json()

    prompt = fake.calls[0]["contents"]
    assert "<reusable_components>" in prompt
    assert "- PO Extract Outbound [Interface | PO | APPROVED]: Extracts approved POs" in prompt
    assert "SECRET CODE BODY" not in prompt and "SELECT ..." not in prompt
    # matched to the real names; the invented one is dropped
    assert body["analysis"]["suggested_components"] == ["PO Extract Outbound", "PO PDF PRINT Report"]


def test_a_component_the_solution_uses_counts_as_suggested(client, rca, monkeypatch):
    # The model used a listed component in its steps but left the suggestion list empty.
    use_fake_gemini(monkeypatch, gemini_response(parsed=ANALYSIS.model_copy(update={
        "suggested_components": [],
        "resolution_steps": ["Run the component 'po pdf print report' for the PO.", "Ask the buyer to retry."]})))
    body = analyze(client).json()
    assert body["analysis"]["suggested_components"] == ["PO PDF PRINT Report"]


def test_ticket_is_still_analysed_when_the_library_is_down(client, rca, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    rca.down = True
    body = analyze(client).json()
    assert body["components"] == [] and "not running" in body["components_note"]
    assert body["analysis"]["resolution_steps"]


def test_feature_switched_off(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")  # conftest sets COMPONENTS_URL=""
    body = analyze(client).json()
    assert body["components"] == [] and "switched off" in body["components_note"]


def test_search_results_are_cached_per_ticket(client, rca, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    analyze(client)
    analyze(client)
    assert len(rca.searches) == 1


def test_status(client, rca):
    assert client.get("/api/components/status").json() == {"available": True, "components": 5649, "reason": None}
    rca.down = True
    s = client.get("/api/components/status").json()
    assert s["available"] is False and "not running" in s["reason"]


def test_file_download_is_passed_through(client, rca):
    r = client.get("/api/components/files/101/download")
    assert r.status_code == 200 and r.content == b"file-bytes"
    assert r.headers["content-type"] == "application/msword"
    assert "PO_Outbound_Interface.doc" in r.headers["content-disposition"]


def test_download_error_explains_why(client, rca):
    rca.download_status = 502
    r = client.get("/api/components/files/101/download")
    assert r.status_code == 502 and "ORA-12541" in r.json()["detail"]


def test_download_needs_sign_in_when_protected(client, rca, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "pw")
    assert client.get("/api/components/files/101/download").status_code == 401


def test_export_lists_suggested_components_with_status(client, rca, monkeypatch):
    use_fake_gemini(monkeypatch, gemini_response(parsed=ANALYSIS.model_copy(update={
        "suggested_components": ["PO Extract Outbound"]})))
    result = analyze(client).json()
    from io import BytesIO
    from openpyxl import load_workbook
    r = client.post("/api/excel/export", json={"file_name": "t.xlsx", "items": [{"ticket": TICKET, "result": result}]})
    ws = load_workbook(BytesIO(r.content))["AI solutions"]
    header = [c.value for c in ws[1]]
    assert ws.cell(row=2, column=header.index("Suggested reusable components") + 1).value == \
        "- PO Extract Outbound (APPROVED)"
    json.dumps(result)  # response is plain JSON
