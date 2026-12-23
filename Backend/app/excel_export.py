"""Write tickets and their AI solutions to a formatted Excel workbook."""

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import ExportRequest

# Brand colours (BRAND.md): ink header, status-pill fills for priorities.
HEADER_FILL = PatternFill("solid", fgColor="1B1F27")
HEADER_FONT = Font(bold=True, color="FFFFFF")
PRIORITY_STYLE = {  # fill, text
    "Critical": ("FDE7E9", "B0021A"),
    "High": ("FBE7CC", "8C4B00"),
    "Medium": ("E6EFFC", "1550A3"),
    "Low": ("F0F1F3", "51565F"),
}
HAIRLINE = Border(bottom=Side(style="thin", color="E7E6E6"))
WRAP = Alignment(wrap_text=True, vertical="top")

# (header, width) for the fixed columns; other Excel columns from the source file go after Description.
BEFORE = [("Ticket ID", 12), ("Excel row", 9), ("Subject", 36), ("Description", 60)]
AFTER = [("AI priority", 11), ("AI category", 26), ("AI summary", 50), ("Likely root cause", 50),
         ("Resolution steps", 80), ("Questions for the user", 50), ("Suggested reusable components", 40),
         ("Confidence", 11), ("AI source", 22)]


def build_export(request: ExportRequest) -> bytes:
    extra_keys: list[str] = []
    for item in request.items:
        for key in item.ticket.other_fields:
            if key not in extra_keys:
                extra_keys.append(key)

    wb = Workbook()
    ws = wb.active
    ws.title = "AI solutions"
    columns = BEFORE + [(k, 18) for k in extra_keys] + AFTER
    ws.append([name for name, _ in columns])
    for idx, (_, width) in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
        cell = ws.cell(row=1, column=idx)
        cell.fill, cell.font, cell.alignment = HEADER_FILL, HEADER_FONT, Alignment(vertical="center", wrap_text=True)
    priority_col = len(BEFORE) + len(extra_keys) + 1

    analysed = 0
    for item in request.items:
        t, r = item.ticket, item.result
        row = [t.id, t.row, t.subject, t.description] + [t.other_fields.get(k, "") for k in extra_keys]
        if r is None:
            row += ["", "", "Not analysed", "", "", "", "", "", ""]
        else:
            analysed += 1
            a = r.analysis
            source = "Demo (sample text, not AI)" if r.source == "demo" else f"{r.source}: {r.model}"
            by_name = {c.name: c for c in r.components}
            suggested = "\n".join(
                f"- {n}" + (f" ({by_name[n].status})" if n in by_name and by_name[n].status else "")
                for n in a.suggested_components)
            row += [a.priority, a.category, a.summary, a.likely_root_cause,
                    "\n".join(f"{i}. {s}" for i, s in enumerate(a.resolution_steps, start=1)),
                    "\n".join(f"- {q}" for q in a.questions_for_user), suggested, a.confidence, source]
        ws.append(row)
        excel_row = ws.max_row
        for cell in ws[excel_row]:
            cell.alignment, cell.border = WRAP, HAIRLINE
            if cell.data_type == "f":  # text starting with "=" must stay text, never become a formula
                cell.data_type = "s"
        if r is not None and r.analysis.priority in PRIORITY_STYLE:
            fill, text = PRIORITY_STYLE[r.analysis.priority]
            cell = ws.cell(row=excel_row, column=priority_col)
            cell.fill, cell.font = PatternFill("solid", fgColor=fill), Font(bold=True, color=text)

    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions

    about = wb.create_sheet("About")
    for label, value in [
        ("Source file", request.file_name),
        ("Sheet", request.sheet or ""),
        ("Exported", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Tickets", len(request.items)),
        ("Analysed", analysed),
        ("Note", "AI suggestions are not verified. Check each step before acting."),
    ]:
        about.append([label, value])
        about.cell(row=about.max_row, column=1).font = Font(bold=True)
    about.column_dimensions["A"].width = 14
    about.column_dimensions["B"].width = 70

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_file_name(source_name: str) -> str:
    stem = source_name.rsplit(".", 1)[0] or "tickets"
    return f"{stem} - AI solutions.xlsx"
