import { useEffect, useMemo, useRef, useState } from "react";
import {
  AuthRequiredError,
  analyzeTicket,
  downloadComponentFile,
  exportExcel,
  getAIStatus,
  login,
  readExcel,
} from "./api.js";

// Saves a Blob as a file through a temporary link.
function saveBlob(blob, fileName) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function formatBytes(n) {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

const PREVIEW_LENGTH = 120;
const PARALLEL_REQUESTS = 3; // how many tickets "Analyse all" sends to the AI at once

function preview(text) {
  return text.length > PREVIEW_LENGTH ? `${text.slice(0, PREVIEW_LENGTH)}…` : text;
}

function matches(ticket, analysis, query) {
  const a = analysis?.data?.analysis;
  const haystack = [ticket.id, ticket.subject, ticket.description, ...Object.values(ticket.other_fields), a?.category, a?.priority]
    .join(" ")
    .toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

function UploadZone({ onFile, busy, compact }) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const pick = (files) => files && files[0] && onFile(files[0]);

  return (
    <div
      className={`upload ${compact ? "upload-compact" : ""} ${dragging ? "dragging" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        pick(e.dataTransfer.files);
      }}
    >
      <div className="upload-text">
        <strong>{compact ? "Drop another Excel or CSV file here" : "Drop an Excel or CSV file here"}</strong>
        <span className="hint">.xlsx, .xlsm or .csv, up to 100 MB, with a SUBJECT and/or DESC column.</span>
      </div>
      <button
        type="button"
        className={`btn ${compact ? "btn-ghost" : "btn-primary"}`}
        onClick={() => inputRef.current.click()}
        disabled={busy}
      >
        {busy ? "Reading…" : "Choose file"}
      </button>
      <input
        ref={inputRef}
        type="file"
        accept=".xlsx,.xlsm,.csv"
        aria-label="Excel file"
        hidden
        onChange={(e) => {
          pick(e.target.files);
          e.target.value = "";
        }}
      />
    </div>
  );
}

// ---- Theme: "light" | "dark". Saved in localStorage; first visit follows the system setting.
// index.html applies the saved theme before React starts, so the page never flashes the wrong one.
const THEME_KEY = "ticket-app-theme";

// Storage can be blocked (strict privacy settings); the theme then simply isn't remembered.
function readSavedTheme() {
  try {
    return window.localStorage.getItem(THEME_KEY);
  } catch {
    return null;
  }
}

function saveTheme(theme) {
  try {
    window.localStorage.setItem(THEME_KEY, theme);
  } catch {
    /* not remembered */
  }
}

function initialTheme() {
  const saved = readSavedTheme();
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function ThemeToggle({ theme, onChange }) {
  const dark = theme === "dark";
  return (
    <button
      type="button"
      className="theme-toggle"
      aria-pressed={dark}
      aria-label="Dark mode"
      onClick={() => onChange(dark ? "light" : "dark")}
    >
      {dark ? "☀ Light" : "☾ Dark"}
    </button>
  );
}

function SignIn({ onSignedIn }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(password);
      onSignedIn();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <form className="signin" onSubmit={submit} aria-label="Sign in">
      <h2>Sign in</h2>
      <p className="muted">This app is password protected. Ask the person who shared the link for the password.</p>
      <label className="label" htmlFor="password">
        Password
      </label>
      <input
        id="password"
        type="password"
        autoComplete="current-password"
        autoFocus
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      {error && (
        <p className="callout callout-danger" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="btn btn-primary" disabled={busy || !password}>
        {busy ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}

function Stat({ label, value }) {
  return (
    <div className="stat">
      <dd className="stat-value">{value ?? "–"}</dd>
      <dt className="stat-label">{label}</dt>
    </div>
  );
}

function Summary({ result, onSheet, busy }) {
  const { columns } = result;
  return (
    <section className="filebar" aria-label="Summary">
      <div>
        <span className="label">File</span>
        <span>{result.file_name}</span>
      </div>
      <div>
        <span className="label">Sheet</span>
        {result.sheets.length > 1 ? (
          <select aria-label="Sheet" value={result.sheet} disabled={busy} onChange={(e) => onSheet(e.target.value)}>
            {result.sheets.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        ) : (
          <span>{result.sheet}</span>
        )}
      </div>
      <div>
        <span className="label">Tickets</span>
        <span className="num">{result.tickets.length}</span>
      </div>
      <div>
        <span className="label">Blank rows skipped</span>
        <span className="num">{result.blank_rows_skipped}</span>
      </div>
      <div>
        <span className="label">Columns used</span>
        <span>
          ID: <code>{columns.id ?? "generated"}</code> · Subject: <code>{columns.subject ?? "none"}</code> ·
          Description: <code>{columns.description ?? "none"}</code>
        </span>
      </div>
    </section>
  );
}

// Priority uses the brand status pills: colour plus the word, never colour alone.
function PriorityChip({ priority }) {
  return <span className={`pill priority-${priority.toLowerCase()}`}>{priority}</span>;
}

function AICell({ state }) {
  if (!state) return <span className="faint">—</span>;
  if (state.status === "loading") return <span className="muted">Analysing…</span>;
  if (state.status === "error") return <span className="pill pill-danger">Failed</span>;
  const a = state.data.analysis;
  const reuse = a.suggested_components?.length ?? 0;
  return (
    <span className="ai-cell">
      <PriorityChip priority={a.priority} /> <span className="muted">{a.category}</span>
      {reuse > 0 && (
        <span className="pill pill-ok" title="Reusable components suggested">
          ♻ {reuse} reusable
        </span>
      )}
    </span>
  );
}

const STATUS_PILL = { APPROVED: "pill-ok", PENDING: "", REJECTED: "pill-danger" };

function titleCase(s) {
  return s ? s.charAt(0) + s.slice(1).toLowerCase() : "";
}

// Components for the selected ticket: only the ones the AI judged relevant to it.
// The other search hits stay folded away, clearly marked as not judged relevant.
function ComponentsView({ components, note, suggested }) {
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(null);
  const picked = new Set(suggested);
  const relevant = components.filter((c) => picked.has(c.name));
  const others = components.filter((c) => !picked.has(c.name));

  const renderList = (list) => (
    <ul className="components">
      {list.map((c) => (
        <li key={c.component_id} className={picked.has(c.name) ? "component recommended" : "component"}>
          <div className="component-head">
            <strong>{c.name}</strong>
          </div>
          <div className="component-meta">
            {c.status && <span className={`pill ${STATUS_PILL[c.status] ?? ""}`}>{titleCase(c.status)}</span>}
            <span className="muted small">{[c.type, c.module].filter(Boolean).join(" · ")}</span>
          </div>
          {c.description && <p className="muted small">{c.description}</p>}
          <ul className="component-files">
            {c.files.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  className="link"
                  onClick={() => download(f)}
                  disabled={downloading === f.id}
                  aria-label={`Download ${f.file_name}`}
                >
                  {downloading === f.id ? "Downloading…" : f.file_name}
                </button>{" "}
                <span className="faint small">{[f.attachment_type, formatBytes(f.size_bytes)].filter(Boolean).join(" · ")}</span>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );

  const download = async (file) => {
    setError("");
    setDownloading(file.id);
    try {
      saveBlob(await downloadComponentFile(file.id), file.file_name);
    } catch (e) {
      setError(e.message);
    } finally {
      setDownloading(null);
    }
  };

  return (
    <section aria-label="Reusable components">
      <h3 className="kicker">Reusable components for this ticket</h3>
      {components.length === 0 ? (
        <p className="muted small">{note || "No matching components found in the library."}</p>
      ) : (
        <>
          {relevant.length > 0 ? (
            renderList(relevant)
          ) : (
            <p className="muted small">No component in the library fits this ticket.</p>
          )}
          {others.length > 0 && (
            <details className="other-matches">
              <summary className="small">
                Other library matches ({others.length}), not judged relevant to this ticket
              </summary>
              {renderList(others)}
            </details>
          )}
        </>
      )}
      {error && (
        <p className="callout callout-danger small" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

function AnalysisView({ state, onAnalyze }) {
  if (!state) {
    return (
      <div className="empty-state">
        <p>No solution yet for this ticket.</p>
        <button type="button" className="btn btn-ghost btn-red" onClick={onAnalyze}>
          Get solution
        </button>
      </div>
    );
  }
  if (state.status === "loading") return <p className="muted">Analysing the ticket…</p>;
  if (state.status === "error") {
    return (
      <>
        <div className="callout callout-danger" role="alert">
          {state.error}
        </div>
        <button type="button" className="btn btn-ghost" onClick={onAnalyze}>
          Try again
        </button>
      </>
    );
  }

  const { analysis: a, source, model } = state.data;
  return (
    <div className="analysis" aria-label="AI analysis">
      {source === "demo" && (
        <p className="callout callout-warning small">
          Demo answer: sample text from simple rules, not from an AI. Add an API key for real analysis.
        </p>
      )}
      <div className="analysis-meta">
        <PriorityChip priority={a.priority} />
        <span className="pill">{a.category}</span>
        <span className="muted small">Confidence: {a.confidence}</span>
      </div>
      <div className="so-what">
        <strong>Summary</strong>
        <p>{a.summary}</p>
      </div>
      <h3 className="kicker">Likely root cause</h3>
      <p>{a.likely_root_cause}</p>
      <h3 className="kicker">Resolution steps</h3>
      <ol>
        {a.resolution_steps.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>
      {a.questions_for_user.length > 0 && (
        <>
          <h3 className="kicker">Ask the user</h3>
          <ul>
            {a.questions_for_user.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </>
      )}
      <ComponentsView
        key={state.data.row}
        components={state.data.components ?? []}
        note={state.data.components_note}
        suggested={a.suggested_components ?? []}
      />
      <p className="caption">
        {source !== "demo" ? `Generated by ${model}. AI suggestion, not verified: check before acting.` : "Demo mode."}{" "}
        <button type="button" className="link" onClick={onAnalyze}>
          Analyse again
        </button>
      </p>
    </div>
  );
}

function TicketDetail({ ticket, analysis, onAnalyze, onClose }) {
  const extras = Object.entries(ticket.other_fields);
  return (
    <aside className="detail" aria-label="Ticket detail">
      <div className="detail-head">
        <span className="ticket-id">{ticket.id}</span>
        <span className="faint small">Excel row {ticket.row}</span>
        <button type="button" className="close" onClick={onClose} aria-label="Close detail">
          ×
        </button>
      </div>
      <h2>{ticket.subject || <span className="muted">(no subject)</span>}</h2>
      <h3 className="kicker">Description</h3>
      <p className="description">{ticket.description || <span className="muted">(no description)</span>}</p>
      {extras.length > 0 && (
        <>
          <h3 className="kicker">Other fields</h3>
          <dl className="fields">
            {extras.map(([key, value]) => (
              <div key={key}>
                <dt>{key}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
      <h3 className="kicker">AI solution</h3>
      <AnalysisView state={analysis} onAnalyze={onAnalyze} />
    </aside>
  );
}

export default function App() {
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [selectedRow, setSelectedRow] = useState(null);
  const [aiStatus, setAIStatus] = useState(null);
  const [analyses, setAnalyses] = useState({}); // row -> { status, data?, error? }
  const [batch, setBatch] = useState(null); // { done, total } while "Analyse all" runs
  const batchRun = useRef(0); // changes on cancel / new file, so a running batch stops

  const [needsSignIn, setNeedsSignIn] = useState(false);
  const [theme, setTheme] = useState(initialTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    saveTheme(theme);
  }, [theme]);

  useEffect(() => {
    loadStatus();
  }, []);

  // Also tells us whether sign-in is needed: the backend answers 401 when a password is set.
  function loadStatus() {
    getAIStatus()
      .then((status) => {
        setAIStatus(status);
        setNeedsSignIn(false);
      })
      .catch((e) => (e instanceof AuthRequiredError ? setNeedsSignIn(true) : setAIStatus(null)));
  }

  const load = async (newFile, sheet) => {
    setBusy(true);
    setError("");
    try {
      const data = await readExcel(newFile, sheet);
      batchRun.current += 1;
      setBatch(null);
      setFile(newFile);
      setResult(data);
      setAnalyses({});
      setQuery("");
      setSelectedRow(null);
    } catch (e) {
      if (e instanceof AuthRequiredError) setNeedsSignIn(true);
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const runAnalysis = async (ticket, run) => {
    setAnalyses((prev) => ({ ...prev, [ticket.row]: { status: "loading" } }));
    let next;
    try {
      next = { status: "done", data: await analyzeTicket(ticket) };
    } catch (e) {
      if (e instanceof AuthRequiredError) setNeedsSignIn(true);
      next = { status: "error", error: e.message };
    }
    // Ignore answers for a file that has since been replaced.
    if (run === undefined || run === batchRun.current) {
      setAnalyses((prev) => ({ ...prev, [ticket.row]: next }));
    }
    return next.status;
  };

  const analyzeAll = async () => {
    const run = ++batchRun.current;
    // Already-solved tickets are skipped; failed ones are retried.
    const queue = result.tickets.filter((t) => analyses[t.row]?.status !== "done");
    const total = queue.length;
    let done = 0;
    setBatch({ done, total });
    const worker = async () => {
      while (queue.length && run === batchRun.current) {
        await runAnalysis(queue.shift(), run);
        done += 1;
        if (run === batchRun.current) setBatch({ done, total });
      }
    };
    await Promise.all(Array.from({ length: PARALLEL_REQUESTS }, worker));
    if (run === batchRun.current) setBatch(null);
  };

  const [exporting, setExporting] = useState(false);

  const downloadExcel = async () => {
    setExporting(true);
    setError("");
    try {
      const items = result.tickets.map((t) => ({
        ticket: t,
        result: analyses[t.row]?.status === "done" ? analyses[t.row].data : null,
      }));
      const blob = await exportExcel(result.file_name, result.sheet, items);
      saveBlob(blob, `${result.file_name.replace(/\.[^.]+$/, "")} - AI solutions.xlsx`);
    } catch (e) {
      if (e instanceof AuthRequiredError) setNeedsSignIn(true);
      setError(e.message);
    } finally {
      setExporting(false);
    }
  };

  const cancelBatch = () => {
    batchRun.current += 1;
    setBatch(null);
    setAnalyses((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([, state]) => state.status !== "loading")),
    );
  };

  const visible = useMemo(
    () => (result ? result.tickets.filter((t) => matches(t, analyses[t.row], query)) : []),
    [result, analyses, query],
  );
  const selected = result?.tickets.find((t) => t.row === selectedRow) ?? null;
  const analysedCount = Object.values(analyses).filter((a) => a.status === "done").length;

  const urgentCount = Object.values(analyses).filter(
    (a) => a.status === "done" && ["High", "Critical"].includes(a.data.analysis.priority),
  ).length;
  const reuseCount = Object.values(analyses).filter(
    (a) => a.status === "done" && a.data.analysis.suggested_components?.length > 0,
  ).length;

  return (
    <>
      <header className="topbar">
        <div className="wordmark" aria-label="Doyensys">
          <span className="wm-box">
            <span className="wm-text">DOYENSYS</span>
          </span>
          <span className="wm-tag">VALUE INNOVATION</span>
        </div>
        <span className="topbar-divider" />
        <span className="context-chip">Data and Cloud Services · Ticket Resolution</span>
        <span className="spacer" />
        <ThemeToggle theme={theme} onChange={setTheme} />
      </header>

      <section className="hero">
        <div className="hero-inner">
          <div className="hero-text">
            <p className="eyebrow eyebrow-dark">AI ticket resolution</p>
            <h1>Tickets in. Fixes out.</h1>
            <p className="lead">Each ticket gets a priority, a likely root cause and the steps to fix it.</p>
          </div>
          <dl className="stat-strip" aria-label="Key numbers">
            <Stat label="Tickets" value={result?.tickets.length} />
            <Stat label="Analysed" value={result ? analysedCount : undefined} />
            <Stat label="High or critical" value={result ? urgentCount : undefined} />
            <Stat label="Reuse suggested" value={result ? reuseCount : undefined} />
            <Stat label="Warnings" value={result?.warnings.length} />
          </dl>
        </div>
      </section>

      {needsSignIn ? (
        <main className="work">
          <SignIn
            onSignedIn={() => {
              setError("");
              loadStatus();
            }}
          />
        </main>
      ) : (
      <main className="work">
      {aiStatus?.mode === "demo" && (
        <p className="callout callout-warning">
          <strong>Demo mode:</strong> answers are sample text, not real AI. {aiStatus.reason}
        </p>
      )}

      <UploadZone onFile={(f) => load(f)} busy={busy} compact={!!result} />

      {error && (
        <div className="callout callout-danger" role="alert">
          {error}
        </div>
      )}

      {result && (
        <>
          <Summary result={result} busy={busy || !!batch} onSheet={(sheet) => load(file, sheet)} />

          {result.warnings.length > 0 && (
            <ul className="callout callout-warning warnings" aria-label="Warnings">
              {result.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}

          <div className="toolbar">
            <input
              type="search"
              placeholder="Search tickets…"
              aria-label="Search tickets"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <span className="muted">
              Showing {visible.length} of {result.tickets.length}
            </span>
            <span className="spacer" />
            {batch ? (
              <>
                <progress max={batch.total} value={batch.done} aria-label="Analysis progress" />
                <span>
                  Analysing {batch.done} of {batch.total}
                </span>
                <button type="button" className="btn btn-ghost" onClick={cancelBatch}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <span className="muted">
                  {analysedCount} of {result.tickets.length} analysed
                </span>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={analyzeAll}
                  disabled={result.tickets.length === 0 || analysedCount === result.tickets.length}
                >
                  Analyse all
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={downloadExcel}
                  disabled={exporting || analysedCount === 0}
                  title={analysedCount === 0 ? "Analyse at least one ticket first" : "Download tickets with their AI solutions"}
                >
                  {exporting ? "Exporting…" : "Export to Excel"}
                </button>
              </>
            )}
          </div>

          <div className={`content ${selected ? "with-detail" : ""}`}>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Subject</th>
                    <th>Description</th>
                    <th>AI</th>
                    <th className="num">Row</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((t) => (
                    <tr
                      key={t.row}
                      className={t.row === selectedRow ? "selected" : ""}
                      onClick={() => setSelectedRow(t.row)}
                      tabIndex={0}
                      onKeyDown={(e) => e.key === "Enter" && setSelectedRow(t.row)}
                    >
                      <td className="ticket-id">{t.id}</td>
                      <td>{t.subject}</td>
                      <td className="muted">{preview(t.description)}</td>
                      <td>
                        <AICell state={analyses[t.row]} />
                      </td>
                      <td className="num">{t.row}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {visible.length === 0 && <p className="empty">No tickets match your search.</p>}
            </div>
            {selected && (
              <TicketDetail
                ticket={selected}
                analysis={analyses[selected.row]}
                onAnalyze={() => runAnalysis(selected, batchRun.current)}
                onClose={() => setSelectedRow(null)}
              />
            )}
          </div>
        </>
      )}
      </main>
      )}
    </>
  );
}
