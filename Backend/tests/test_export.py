from io import BytesIO

from openpyxl import load_workbook

from test_ai import ANALYSIS

TICKETS = [
    {"row": 2, "id": "T-0001", "subject": "ASN charges", "description": "MCX claims missing ASN.",
     "other_fields": {"Priority": "High"}},
    {"row": 3, "id": "T-0002", "subject": "Problem with PO Extract", "description": "Errors printing PO#384190.",
     "other_fields": {"Assigned To": "Purchasing IT"}},
]


def result_for(ticket, source="gemini"):
    return {"ticket_id": ticket["id"], "row": ticket["row"], "source": source,
            "model": None if source == "demo" else "gemini-3.5-flash-lite",
            "analysis": ANALYSIS.model_dump() | {"resolution_steps": ["Open the log.", "Fix the PO."],
                                                 "questions_for_user": ["Exact error?"]}}


def export(client, items, file_name="TICKETS (1).xlsx"):
    return client.post("/api/excel/export", json={"file_name": file_name, "sheet": "Sheet1", "items": items})


def test_exports_tickets_with_solutions(client):
    r = export(client, [{"ticket": TICKETS[0], "result": result_for(TICKETS[0])}, {"ticket": TICKETS[1]}])
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "filename*=UTF-8''TICKETS%20%281%29%20-%20AI%20solutions.xlsx" in r.headers["content-disposition"]

    wb = load_workbook(BytesIO(r.content))
    ws = wb["AI solutions"]
    rows = [[c.value for c in row] for row in ws.iter_rows()]
    header = rows[0]
    # source columns, then the extra Excel columns from all tickets, then the AI columns
    assert header[:6] == ["Ticket ID", "Excel row", "Subject", "Description", "Priority", "Assigned To"]
    assert header[6:] == ["AI priority", "AI category", "AI summary", "Likely root cause", "Resolution steps",
                          "Questions for the user", "Suggested reusable components", "Confidence", "AI source"]
    row = dict(zip(header, rows[1]))
    assert row["Ticket ID"] == "T-0001" and row["Priority"] == "High" and row["AI priority"] == "Medium"
    assert row["Resolution steps"] == "1. Open the log.\n2. Fix the PO."
    assert row["Questions for the user"] == "- Exact error?"
    assert row["AI source"] == "gemini: gemini-3.5-flash-lite"

    unanalysed = dict(zip(header, rows[2]))
    assert unanalysed["Assigned To"] == "Purchasing IT" and unanalysed["AI summary"] == "Not analysed"
    assert unanalysed["AI priority"] is None

    assert ws.freeze_panes == "C2" and ws.auto_filter.ref
    about = {r[0].value: r[1].value for r in wb["About"].iter_rows()}
    assert about["Source file"] == "TICKETS (1).xlsx" and about["Tickets"] == 2 and about["Analysed"] == 1
    assert "not verified" in about["Note"]


def test_demo_answers_are_labelled_in_the_export(client):
    r = export(client, [{"ticket": TICKETS[0], "result": result_for(TICKETS[0], "demo")}])
    ws = load_workbook(BytesIO(r.content))["AI solutions"]
    header = [c.value for c in ws[1]]
    assert ws.cell(row=2, column=header.index("AI source") + 1).value == "Demo (sample text, not AI)"


def test_text_that_looks_like_a_formula_stays_text(client):
    ticket = TICKETS[0] | {"subject": '=HYPERLINK("http://example.com","click")', "description": "=1+1"}
    r = export(client, [{"ticket": ticket}])
    ws = load_workbook(BytesIO(r.content))["AI solutions"]
    assert ws["C2"].data_type == "s" and ws["C2"].value.startswith("=HYPERLINK")
    assert ws["D2"].data_type == "s" and ws["D2"].value == "=1+1"


def test_empty_export_is_rejected(client):
    assert export(client, []).status_code == 400
