from typing import Literal

from pydantic import BaseModel, Field


class Ticket(BaseModel):
    row: int                      # row number in the Excel sheet (1-based, as Excel shows it)
    id: str                       # from a Ticket ID column, or generated as T-0001...
    subject: str = ""
    description: str = ""
    other_fields: dict[str, str] = {}  # any extra columns, e.g. Priority, Category


class ColumnMapping(BaseModel):
    id: str | None = None         # header text of the column used for each field
    subject: str | None = None
    description: str | None = None


class ExcelReadResult(BaseModel):
    file_name: str
    sheet: str
    sheets: list[str]
    header_row: int
    headers: list[str]
    columns: ColumnMapping
    tickets: list[Ticket]
    rows_read: int                # data rows below the header, including blank ones
    blank_rows_skipped: int
    warnings: list[str]


# ---- Phase 2: AI analysis -------------------------------------------------------------


class TicketAnalysis(BaseModel):
    """What Claude returns for one ticket. Also the structured-output schema sent to Claude,
    so the field descriptions double as instructions."""

    category: str = Field(description="Short area/category, e.g. 'Oracle EBS - Purchasing', 'EDI / ASN', 'Reporting'.")
    priority: Literal["Low", "Medium", "High", "Critical"] = Field(
        description="Business priority judged from impact and urgency described in the ticket.")
    summary: str = Field(description="One or two sentences restating the problem in plain language.")
    likely_root_cause: str = Field(description="The most likely cause, stated as a hypothesis.")
    resolution_steps: list[str] = Field(
        description="Ordered, concrete steps a support analyst should take to resolve the ticket (3-8 steps).")
    questions_for_user: list[str] = Field(
        description="Information to request from the ticket raiser if needed; empty list if none.")
    confidence: Literal["low", "medium", "high"] = Field(
        description="How confident the analysis is, given how much detail the ticket contains.")
    suggested_components: list[str] = Field(
        default_factory=list,
        description="Names of components from the provided reusable_components list that would help resolve "
                    "this ticket, copied exactly. Empty if none fit or no list was provided. Never invent names.")


class ComponentFile(BaseModel):
    id: int
    file_name: str
    attachment_type: str = ""
    size_bytes: int | None = None


class ReusableComponent(BaseModel):
    """A component from the Reusable Component Assistant's library."""

    component_id: int
    name: str
    description: str = ""
    type: str = ""
    module: str = ""
    status: str = ""
    files: list[ComponentFile] = []


class AnalyzeRequest(BaseModel):
    ticket: Ticket


class AnalyzeResponse(BaseModel):
    ticket_id: str
    row: int
    source: Literal["claude", "gemini", "demo"]
    model: str | None = None
    analysis: TicketAnalysis
    components: list[ReusableComponent] = []  # matches from the component library, best first
    components_note: str | None = None  # why there are none, e.g. the library isn't running


class ExportItem(BaseModel):
    ticket: Ticket
    result: AnalyzeResponse | None = None  # None = not analysed yet


class ExportRequest(BaseModel):
    file_name: str = "tickets.xlsx"
    sheet: str | None = None
    items: list[ExportItem] = Field(max_length=10_000)


class LoginRequest(BaseModel):
    password: str = Field(max_length=200)


class LoginResponse(BaseModel):
    token: str
    expires_in_hours: int


class AIStatus(BaseModel):
    mode: Literal["claude", "gemini", "demo"]
    model: str | None
    reason: str
