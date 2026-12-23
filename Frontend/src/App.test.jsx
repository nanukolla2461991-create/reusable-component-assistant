import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "./App.jsx";

const RESULT = {
  file_name: "TICKETS.xlsx",
  sheet: "Sheet1",
  sheets: ["Sheet1", "Archive"],
  header_row: 1,
  headers: ["SUBJECT", "DESC", "Priority"],
  columns: { id: null, subject: "SUBJECT", description: "DESC" },
  rows_read: 3,
  blank_rows_skipped: 1,
  warnings: ["1 ticket(s) have no description (rows 4)."],
  tickets: [
    { row: 2, id: "T-0001", subject: "ASN charges 12.16.2026.xlsx", description: "MCX is claiming missing ASN.", other_fields: { Priority: "High" } },
    { row: 3, id: "T-0002", subject: "Problem with PO Extract", description: "Errors printing PO#384190.", other_fields: {} },
    { row: 4, id: "T-0003", subject: "Ship stage lanes", description: "", other_fields: {} },
  ],
};

const CLAUDE = { mode: "claude", model: "claude-opus-5-5", reason: "Using the Claude API." };
const DEMO = { mode: "demo", model: null, reason: "No ANTHROPIC_API_KEY found." };

function analysisFor(ticket, source = "claude") {
  return {
    ticket_id: ticket.id,
    row: ticket.row,
    source,
    model: source === "claude" ? "claude-opus-5-5" : null,
    analysis: {
      category: `Category for ${ticket.id}`,
      priority: "High",
      summary: `Summary of ${ticket.subject}`,
      likely_root_cause: "Concurrent program error.",
      resolution_steps: ["Open the request log.", "Fix the PO data."],
      questions_for_user: ["What is the exact error?"],
      confidence: "medium",
    },
  };
}

const reply = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });

// Routes fetch calls by URL. `handlers` may override any route.
function mockBackend(handlers = {}) {
  const routes = {
    "/api/ai/status": () => reply(CLAUDE),
    "/api/excel/read": () => reply(RESULT),
    "/api/ai/analyze": (options) => reply(analysisFor(JSON.parse(options.body).ticket)),
    ...handlers,
  };
  const fn = vi.fn(async (url, options) => routes[url](options));
  vi.stubGlobal("fetch", fn);
  return fn;
}

const callsTo = (fetch, url) => fetch.mock.calls.filter(([u]) => u === url);

async function upload(user) {
  await user.upload(screen.getByLabelText("Excel file"), new File(["x"], "TICKETS.xlsx"));
  await screen.findByText("Problem with PO Extract");
}

describe("reading Excel", () => {
  it("uploads a file and lists the tickets", async () => {
    const fetch = mockBackend();
    const user = userEvent.setup();
    render(<App />);
    await upload(user);

    expect(callsTo(fetch, "/api/excel/read")).toHaveLength(1);
    const summary = screen.getByRole("region", { name: "Summary" });
    expect(within(summary).getByText("TICKETS.xlsx")).toBeInTheDocument();
    expect(within(summary).getByText("3")).toBeInTheDocument();
    expect(screen.getByText(RESULT.warnings[0])).toBeInTheDocument();
    expect(screen.getByText("Showing 3 of 3")).toBeInTheDocument();
  });

  it("filters tickets by search words", async () => {
    mockBackend();
    const user = userEvent.setup();
    render(<App />);
    await upload(user);

    await user.type(screen.getByLabelText("Search tickets"), "384190");
    expect(screen.getByText("Showing 1 of 3")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Search tickets"));
    await user.type(screen.getByLabelText("Search tickets"), "nothing-like-this");
    expect(screen.getByText("No tickets match your search.")).toBeInTheDocument();
  });

  it("opens the detail panel with the full description and other fields", async () => {
    mockBackend();
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByText("ASN charges 12.16.2026.xlsx"));

    const detail = screen.getByRole("complementary", { name: "Ticket detail" });
    expect(within(detail).getByText("MCX is claiming missing ASN.")).toBeInTheDocument();
    expect(within(detail).getByText("Priority")).toBeInTheDocument();
    await user.click(within(detail).getByLabelText("Close detail"));
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });

  it("re-reads the file when another sheet is chosen", async () => {
    const fetch = mockBackend({
      "/api/excel/read": (options) =>
        reply(options.body.get("sheet") === "Archive" ? { ...RESULT, sheet: "Archive", tickets: [] } : RESULT),
    });
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.selectOptions(screen.getByLabelText("Sheet"), "Archive");

    expect(await screen.findByText("Showing 0 of 0")).toBeInTheDocument();
    expect(callsTo(fetch, "/api/excel/read")[1][1].body.get("sheet")).toBe("Archive");
  });

  it("shows the server's error message", async () => {
    mockBackend({ "/api/excel/read": () => reply({ detail: "No ticket columns found." }, 400) });
    const user = userEvent.setup();
    render(<App />);
    await user.upload(screen.getByLabelText("Excel file"), new File(["x"], "bad.xlsx"));
    expect(await screen.findByRole("alert")).toHaveTextContent("No ticket columns found.");
  });

  it("explains when the backend is not reachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const user = userEvent.setup();
    render(<App />);
    await user.upload(screen.getByLabelText("Excel file"), new File(["x"], "a.xlsx"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the backend");
  });
});

describe("reusable components", () => {
  const COMPONENTS = [
    { component_id: 1, name: "PO Delta extract", description: "", type: "", module: "PO", status: "APPROVED",
      files: [{ id: 11, file_name: "PO DELTA EXTRACT.sql", attachment_type: "CODE", size_bytes: 2048 }] },
    { component_id: 2, name: "PO Extract Outbound", description: "Extracts approved POs.", type: "Interface",
      module: "PO", status: "APPROVED",
      files: [{ id: 21, file_name: "PO_Outbound_Interface.doc", attachment_type: "TEMPLATE", size_bytes: 52224 }] },
    { component_id: 3, name: "Bank Statement Upload", description: "", type: "", module: "CM", status: "PENDING",
      files: [] },
  ];
  const withComponents = (suggested, extra = {}) => (o) => {
    const a = analysisFor(JSON.parse(o.body).ticket);
    a.analysis.suggested_components = suggested;
    return reply({ ...a, components: COMPONENTS, components_note: null, ...extra });
  };

  async function openSolution(user) {
    await upload(user);
    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));
    return screen.findByRole("region", { name: "Reusable components" });
  }

  const names = (el) => [...el.querySelectorAll(".component strong")].map((s) => s.textContent);

  it("shows only the components relevant to the ticket, others folded away", async () => {
    mockBackend({ "/api/ai/analyze": withComponents(["PO Extract Outbound"]) });
    const user = userEvent.setup();
    render(<App />);
    const section = await openSolution(user);

    const others = section.querySelector("details.other-matches");
    expect(others.open).toBe(false);
    expect(within(others).getByText(/Other library matches \(2\)/)).toBeInTheDocument();
    expect(names(others)).toEqual(["PO Delta extract", "Bank Statement Upload"]);

    const shown = [...section.querySelectorAll(":scope > ul.components > li.component")];
    expect(shown.map((li) => li.querySelector("strong").textContent)).toEqual(["PO Extract Outbound"]);
    expect(within(shown[0]).getByText("Extracts approved POs.")).toBeInTheDocument();
    expect(within(shown[0]).getByText("TEMPLATE · 51 KB")).toBeInTheDocument();
    expect(within(others).getByText("Pending")).toBeInTheDocument();

    expect(within(screen.getByRole("row", { name: /T-0002/ })).getByText("♻ 1 reusable")).toBeInTheDocument();
    const stats = within(screen.getByLabelText("Key numbers")).getAllByRole("definition").map((d) => d.textContent);
    expect(stats[3]).toBe("1"); // Reuse suggested
  });

  it("says so when the AI found no clear fit", async () => {
    mockBackend({ "/api/ai/analyze": withComponents([]) });
    const user = userEvent.setup();
    render(<App />);
    const section = await openSolution(user);
    expect(within(section).getByText("No component in the library fits this ticket.")).toBeInTheDocument();
    expect(section.querySelector(":scope > ul.components")).toBeNull();
    expect(names(section.querySelector("details.other-matches"))).toHaveLength(3);
  });

  it("explains when the component library is not available", async () => {
    mockBackend({
      "/api/ai/analyze": withComponents([], {
        components: [],
        components_note: "The Reusable Component Assistant is not running (expected at http://127.0.0.1:8001).",
      }),
    });
    const user = userEvent.setup();
    render(<App />);
    const section = await openSolution(user);
    expect(within(section).getByText(/is not running/)).toBeInTheDocument();
  });

  it("downloads a component file, and shows download errors", async () => {
    const file = new Blob(["sql"]);
    let fail = false;
    const fetch = mockBackend({
      "/api/ai/analyze": withComponents(["PO Delta extract"]),
      "/api/components/files/11/download": () =>
        fail
          ? reply({ detail: "The file couldn't be read from Oracle: ORA-12541" }, 502)
          : { ok: true, status: 200, blob: async () => file },
    });
    vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => "blob:f"), revokeObjectURL: vi.fn() });
    const saved = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
      saved.push(this.download);
    });
    const user = userEvent.setup();
    render(<App />);
    const section = await openSolution(user);

    await user.click(within(section).getByRole("button", { name: "Download PO DELTA EXTRACT.sql" }));
    await vi.waitFor(() => expect(saved).toEqual(["PO DELTA EXTRACT.sql"]));
    expect(callsTo(fetch, "/api/components/files/11/download")).toHaveLength(1);

    fail = true;
    await user.click(within(section).getByRole("button", { name: "Download PO DELTA EXTRACT.sql" }));
    expect(await within(section).findByRole("alert")).toHaveTextContent("ORA-12541");
  });
});

describe("password protection", () => {
  // A backend with APP_PASSWORD="secret": 401 unless the right token is sent.
  function protectedBackend() {
    const authed = (o) => o?.headers?.Authorization === "Bearer tok-1";
    const guard = (handler) => (o) => (authed(o) ? handler(o) : reply({ detail: "Please sign in." }, 401));
    return mockBackend({
      "/api/login": (o) =>
        JSON.parse(o.body).password === "secret"
          ? reply({ token: "tok-1", expires_in_hours: 12 })
          : reply({ detail: "Wrong password." }, 401),
      "/api/ai/status": guard(() => reply(CLAUDE)),
      "/api/excel/read": guard(() => reply(RESULT)),
    });
  }

  it("asks for the password, rejects a wrong one, then lets the user in", async () => {
    protectedBackend();
    const user = userEvent.setup();
    render(<App />);
    const form = await screen.findByRole("form", { name: "Sign in" });
    expect(screen.queryByLabelText("Excel file")).not.toBeInTheDocument();

    await user.type(within(form).getByLabelText("Password"), "guess");
    await user.click(within(form).getByRole("button", { name: "Sign in" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Wrong password.");

    await user.clear(within(form).getByLabelText("Password"));
    await user.type(within(form).getByLabelText("Password"), "secret");
    await user.click(within(form).getByRole("button", { name: "Sign in" }));

    expect(await screen.findByLabelText("Excel file")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Sign in" })).not.toBeInTheDocument();
    expect(sessionStorage.getItem("ticket-app-token")).toBe("tok-1");
    await upload(user); // calls now carry the token
  });

  it("goes back to sign-in when the session has expired", async () => {
    protectedBackend();
    sessionStorage.setItem("ticket-app-token", "tok-1");
    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByLabelText("Excel file")).toBeInTheDocument();

    sessionStorage.setItem("ticket-app-token", "expired"); // e.g. backend restarted
    await user.upload(screen.getByLabelText("Excel file"), new File(["x"], "TICKETS.xlsx"));
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeInTheDocument();
    expect(sessionStorage.getItem("ticket-app-token")).toBeNull();
  });
});

describe("dark mode", () => {
  it("switches theme and remembers the choice", async () => {
    localStorage.clear();
    mockBackend();
    const user = userEvent.setup();
    const { unmount } = render(<App />);
    const toggle = screen.getByRole("button", { name: "Dark mode" });
    expect(document.documentElement.dataset.theme).toBe("light"); // jsdom has no dark system setting
    expect(toggle).toHaveAttribute("aria-pressed", "false");

    await user.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(toggle).toHaveTextContent("Light");
    expect(localStorage.getItem("ticket-app-theme")).toBe("dark");

    unmount();
    render(<App />); // a new visit keeps dark
    expect(document.documentElement.dataset.theme).toBe("dark");
    await user.click(screen.getByRole("button", { name: "Dark mode" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    localStorage.clear();
  });
});

describe("AI solutions", () => {
  it("does not show which AI is in use in the header", async () => {
    const fetch = mockBackend();
    render(<App />);
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => String(url).includes("/api/ai/status"))).toBe(true));
    expect(screen.queryByText(/^AI:/)).not.toBeInTheDocument();
    expect(screen.queryByText(/claude-opus-5-5/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Demo mode:/)).not.toBeInTheDocument();
  });

  it("names Gemini when it is the provider", async () => {
    mockBackend({
      "/api/ai/status": () => reply({ mode: "gemini", model: "gemini-2.5-flash", reason: "Using the Google Gemini API." }),
      "/api/ai/analyze": (o) => reply({ ...analysisFor(JSON.parse(o.body).ticket), source: "gemini", model: "gemini-2.5-flash" }),
    });
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));
    expect(await screen.findByText(/Generated by gemini-2.5-flash/)).toBeInTheDocument();
  });

  it("warns clearly in demo mode and labels demo answers", async () => {
    mockBackend({
      "/api/ai/status": () => reply(DEMO),
      "/api/ai/analyze": (o) => reply(analysisFor(JSON.parse(o.body).ticket, "demo")),
    });
    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByText(/answers are sample text, not real AI/)).toBeInTheDocument();

    await upload(user);
    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));
    expect(await screen.findByText(/Demo answer: sample text from simple rules/)).toBeInTheDocument();
  });

  it("gets a solution for one ticket and shows it in the detail panel and the table", async () => {
    const fetch = mockBackend();
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));

    const analysis = await screen.findByLabelText("AI analysis");
    expect(within(analysis).getByText("Summary of Problem with PO Extract")).toBeInTheDocument();
    expect(within(analysis).getByText("Concurrent program error.")).toBeInTheDocument();
    expect(within(analysis).getByText("Open the request log.")).toBeInTheDocument();
    expect(within(analysis).getByText("What is the exact error?")).toBeInTheDocument();
    expect(within(analysis).getByText(/Generated by claude-opus-5-5/)).toBeInTheDocument();

    const row = screen.getByRole("row", { name: /T-0002/ });
    expect(within(row).getByText("Category for T-0002")).toBeInTheDocument();
    expect(screen.getByText("1 of 3 analysed")).toBeInTheDocument();

    const sent = JSON.parse(callsTo(fetch, "/api/ai/analyze")[0][1].body);
    expect(sent.ticket).toEqual(RESULT.tickets[1]);
  });

  it("shows an AI error and lets the user try again", async () => {
    let attempts = 0;
    mockBackend({
      "/api/ai/analyze": (o) =>
        ++attempts === 1
          ? reply({ detail: "Claude rate limit reached. Wait a minute and try again." }, 429)
          : reply(analysisFor(JSON.parse(o.body).ticket)),
    });
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("rate limit");
    expect(within(screen.getByRole("row", { name: /T-0002/ })).getByText("Failed")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByLabelText("AI analysis")).toBeInTheDocument();
  });

  it("analyses all tickets, skipping ones already solved", async () => {
    const fetch = mockBackend();
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));
    await screen.findByLabelText("AI analysis");

    await user.click(screen.getByRole("button", { name: "Analyse all" }));
    expect(await screen.findByText("3 of 3 analysed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Analyse all" })).toBeDisabled();
    expect(screen.getByText("Category for T-0001")).toBeInTheDocument();
    expect(screen.getByText("Category for T-0003")).toBeInTheDocument();
    expect(callsTo(fetch, "/api/ai/analyze")).toHaveLength(3); // T-0002 was not sent twice
  });

  it("shows progress and can cancel 'Analyse all'", async () => {
    const pending = [];
    mockBackend({ "/api/ai/analyze": (o) => new Promise((resolve) => pending.push(() => resolve(reply(analysisFor(JSON.parse(o.body).ticket))))) });
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Analyse all" }));

    expect(await screen.findByText("Analysing 0 of 3")).toBeInTheDocument();
    expect(screen.getByLabelText("Analysis progress")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("0 of 3 analysed")).toBeInTheDocument();

    pending.forEach((resolve) => resolve()); // late answers after cancel are ignored
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.getByText("0 of 3 analysed")).toBeInTheDocument();
  });

  it("shows the key numbers in the hero: tickets, analysed, high or critical", async () => {
    mockBackend({
      "/api/ai/analyze": (o) => {
        const t = JSON.parse(o.body).ticket;
        const a = analysisFor(t);
        a.analysis.priority = t.id === "T-0002" ? "Low" : "Critical";
        return reply(a);
      },
    });
    const user = userEvent.setup();
    render(<App />);
    const stats = () => within(screen.getByLabelText("Key numbers")).getAllByRole("definition").map((d) => d.textContent);
    expect(stats()).toEqual(["–", "–", "–", "–", "–"]);

    await upload(user);
    expect(stats()).toEqual(["3", "0", "0", "0", "1"]);
    await user.click(screen.getByRole("button", { name: "Analyse all" }));
    await screen.findByText("3 of 3 analysed");
    expect(stats()).toEqual(["3", "3", "2", "0", "1"]);
  });

  it("exports tickets with their AI solutions to Excel", async () => {
    const xlsx = new Blob(["xlsx-bytes"]);
    const fetch = mockBackend({ "/api/excel/export": () => ({ ok: true, status: 200, blob: async () => xlsx }) });
    const createURL = vi.fn(() => "blob:export");
    vi.stubGlobal("URL", { ...URL, createObjectURL: createURL, revokeObjectURL: vi.fn() });
    const clicked = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
      clicked.push({ href: this.getAttribute("href"), download: this.download });
    });

    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    const exportButton = screen.getByRole("button", { name: "Export to Excel" });
    expect(exportButton).toBeDisabled(); // nothing analysed yet

    await user.click(screen.getByText("Problem with PO Extract"));
    await user.click(screen.getByRole("button", { name: "Get solution" }));
    await screen.findByLabelText("AI analysis");
    await user.click(exportButton);

    await vi.waitFor(() => expect(clicked).toHaveLength(1));
    expect(createURL).toHaveBeenCalledWith(xlsx);
    expect(clicked[0]).toEqual({ href: "blob:export", download: "TICKETS - AI solutions.xlsx" });

    const sent = JSON.parse(callsTo(fetch, "/api/excel/export")[0][1].body);
    expect(sent.file_name).toBe("TICKETS.xlsx");
    expect(sent.items.map((i) => [i.ticket.id, i.result?.analysis.summary ?? null])).toEqual([
      ["T-0001", null],
      ["T-0002", "Summary of Problem with PO Extract"],
      ["T-0003", null],
    ]);
  });

  it("shows an export error", async () => {
    mockBackend({ "/api/excel/export": () => reply({ detail: "There are no tickets to export." }, 400) });
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Analyse all" }));
    await screen.findByText("3 of 3 analysed");
    await user.click(screen.getByRole("button", { name: "Export to Excel" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("There are no tickets to export.");
  });

  it("searches by AI category once tickets are analysed", async () => {
    mockBackend();
    const user = userEvent.setup();
    render(<App />);
    await upload(user);
    await user.click(screen.getByRole("button", { name: "Analyse all" }));
    await screen.findByText("3 of 3 analysed");

    await user.type(screen.getByLabelText("Search tickets"), "category for t-0003");
    expect(screen.getByText("Showing 1 of 3")).toBeInTheDocument();
  });
});
