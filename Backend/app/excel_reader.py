"""Read support tickets from an Excel workbook (.xlsx / .xlsm) or a CSV file.

The header row is the first row near the top that names a subject or description column, so
title lines above it are skipped. Columns are recognised by name
(case, spaces and punctuation ignored), so SUBJECT / Subject / Short Description all work.
A CSV file is read as one sheet named after the file.
"""

import csv
from collections import Counter
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import PurePath

from openpyxl import load_workbook

from . import settings
from .models import ColumnMapping, ExcelReadResult, Ticket

COLUMN_ALIASES = {
    "id": {"id", "ticketid", "ticketno", "ticketnumber", "ticket", "number", "incident", "incidentid",
           "incidentnumber", "caseid", "casenumber", "srnumber", "requestid"},
    "subject": {"subject", "title", "summary", "shortdescription", "issue", "topic"},
    "description": {"desc", "description", "details", "detail", "body", "problem", "problemdescription",
                    "longdescription", "issuedescription"},
}
HEADER_SCAN_ROWS = 10  # how many non-empty rows at the top may be searched for the header


class ExcelReadError(ValueError):
    """The file can't be read as tickets; the message is shown to the user."""


def _normalise(header) -> str:
    return "".join(ch for ch in str(header or "").lower() if ch.isalnum())


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M") if (value.hour or value.minute) else value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_tickets(content: bytes, file_name: str, sheet: str | None = None) -> ExcelReadResult:
    if file_name.lower().endswith(".csv"):
        title = PurePath(file_name).stem or "CSV"
        if sheet is not None and sheet != title:
            raise ExcelReadError(f"Sheet '{sheet}' was not found. A CSV file has one sheet: {title}.")
        return _read_sheets(file_name, [title], lambda _title: _csv_rows(content))

    try:
        wb = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several types for corrupt/non-Excel files
        raise ExcelReadError("This file could not be opened as an Excel workbook (.xlsx).") from exc
    try:
        if sheet is not None and sheet not in wb.sheetnames:
            raise ExcelReadError(f"Sheet '{sheet}' was not found. Sheets in this file: {', '.join(wb.sheetnames)}.")
        return _read_sheets(file_name, wb.sheetnames, lambda title: wb[title].iter_rows(values_only=True), sheet)
    finally:
        wb.close()


def _csv_rows(content: bytes):
    if content.startswith(b"PK\x03\x04"):
        raise ExcelReadError("This file is an Excel workbook saved with a .csv name. Rename it to .xlsx and try again.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")  # what Excel on Windows writes for "CSV"
    csv.field_size_limit(16 * 1024 * 1024)  # allow long descriptions in one cell
    reader = csv.reader(StringIO(text, newline=""), delimiter=_csv_delimiter(text))
    try:
        yield from reader
    except csv.Error as exc:
        raise ExcelReadError(f"This CSV file could not be read near row {reader.line_num}: {exc}.") from exc


CSV_DELIMITERS = (",", ";", "\t", "|")


def _csv_delimiter(text: str) -> str:
    """The separator that splits a top line into a known subject/description column; with
    several, the one giving the most columns. Comma when none does (the header error then
    shows what was found)."""
    lines = [line for line in text[:262144].splitlines()[:50] if line.strip()][:HEADER_SCAN_ROWS]
    best, best_cols = ",", 0
    for delim in CSV_DELIMITERS:
        for line in lines:
            try:
                cells = next(csv.reader([line], delimiter=delim))
            except (csv.Error, StopIteration):
                continue
            keys = {_normalise(c) for c in cells}
            if keys & (COLUMN_ALIASES["subject"] | COLUMN_ALIASES["description"]):
                if len(cells) > best_cols:
                    best, best_cols = delim, len(cells)
                break
    return best


def _read_sheets(file_name: str, sheets: list[str], open_rows, sheet: str | None = None) -> ExcelReadResult:
    """Read tickets from the chosen sheet, or the first sheet with ticket columns.
    `open_rows(title)` returns that sheet's rows as sequences of cell values."""
    # With no sheet chosen, use the first sheet that has ticket columns (a workbook often
    # starts with an instructions or summary sheet). Errors describe the first sheet tried.
    first_error = None
    for title in [sheet] if sheet else sheets:
        rows = open_rows(title)
        try:
            header_row, headers, field_col = _find_header(title, rows)
            break
        except ExcelReadError as exc:
            first_error = first_error or exc
    else:
        raise first_error

    extra_cols = [i for i in range(len(headers)) if i not in field_col.values()]
    max_tickets = settings.max_tickets()

    tickets: list[Ticket] = []
    rows_read = blank = 0
    for excel_row, row in enumerate(rows, start=header_row + 1):
        rows_read += 1
        cell = lambda i: _text(row[i]) if i is not None and i < len(row) else ""  # noqa: E731
        subject, description = cell(field_col.get("subject")), cell(field_col.get("description"))
        if not subject and not description:
            blank += 1
            continue
        if len(tickets) >= max_tickets:
            raise ExcelReadError(
                f"The sheet has more than {max_tickets:,} tickets. Split it into smaller files, "
                "or raise MAX_TICKETS in Backend/.env."
            )
        tickets.append(Ticket(
            row=excel_row,
            id=cell(field_col.get("id")) or f"T-{len(tickets) + 1:04d}",
            subject=subject,
            description=description,
            other_fields={headers[i]: cell(i) for i in extra_cols if cell(i)},
        ))

    warnings = []
    if not tickets:
        warnings.append("No tickets found: every row below the header is empty.")
    if "description" not in field_col:
        warnings.append("No description column found; only subjects were read.")
    if "subject" not in field_col:
        warnings.append("No subject column found; only descriptions were read.")
    missing_desc = [t.row for t in tickets if not t.description] if "description" in field_col else []
    if missing_desc:
        warnings.append(f"{len(missing_desc)} ticket(s) have no description (rows {_rows(missing_desc)}).")
    if "id" in field_col:
        dupes = [i for i, n in Counter(t.id for t in tickets).items() if n > 1]
        if dupes:
            warnings.append(f"Duplicate ticket IDs: {', '.join(dupes[:10])}{'…' if len(dupes) > 10 else ''}.")

    return ExcelReadResult(
        file_name=file_name,
        sheet=title,
        sheets=sheets,
        header_row=header_row,
        headers=headers,
        columns=ColumnMapping(**{f: headers[i] for f, i in field_col.items()}),
        tickets=tickets,
        rows_read=rows_read,
        blank_rows_skipped=blank,
        warnings=warnings,
    )


def _find_header(sheet_title: str, rows) -> tuple[int, list[str], dict[str, int]]:
    """Find the header row: the first of the top HEADER_SCAN_ROWS non-empty rows that names a
    subject or description column, so a title line above the header is skipped. Consumes `rows`
    up to and including the header, so the caller continues with the data rows."""
    first_headers = None
    seen = 0
    for excel_row, row in enumerate(rows, start=1):
        if not any(_text(c) for c in row):
            continue
        headers = [_text(h) or f"Column {i + 1}" for i, h in enumerate(row)]
        first_headers = first_headers or [_text(h) for h in row if _text(h)]
        field_col: dict[str, int] = {}
        for idx, h in enumerate(row):
            key = _normalise(h)
            for field, aliases in COLUMN_ALIASES.items():
                if key in aliases and field not in field_col:
                    field_col[field] = idx
        if "subject" in field_col or "description" in field_col:
            return excel_row, headers, field_col
        seen += 1
        if seen >= HEADER_SCAN_ROWS:
            break
    if first_headers is None:
        raise ExcelReadError(f"Sheet '{sheet_title}' is empty.")
    raise ExcelReadError(
        f"No ticket columns found in sheet '{sheet_title}'. The header row must contain a 'SUBJECT' or "
        f"'DESC' (Description) column. Found: {', '.join(first_headers)}."
    )


def _rows(nums: list[int]) -> str:
    shown = ", ".join(str(n) for n in nums[:10])
    return shown + ("…" if len(nums) > 10 else "")
