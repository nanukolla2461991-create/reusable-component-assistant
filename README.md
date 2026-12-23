# Ticket Reader

Phase 1 reads tickets from an Excel or CSV file and displays them. You upload a `.xlsx`, `.xlsm` or `.csv` file and the app finds the ticket columns. It then shows the tickets in a table you can search, with a detail panel for each ticket.

Phase 2 adds an AI-suggested solution for each ticket (see below).

## Excel format

The header row is found automatically: title lines above it are skipped, as long as the header is within the first 10 non-empty rows. If the first sheet has no ticket columns, the app uses the first sheet that does. Column names are matched without regard to case, spaces or punctuation.

| Field | Accepted column names (examples) |
|---|---|
| Subject | SUBJECT, Title, Summary, Short Description, Issue |
| Description | DESC, Description, Details, Problem, Long Description |
| Ticket ID (optional) | ID, Ticket ID, Ticket Number, Incident, Case Number, Request ID |

- At least a subject or a description column is required.
- Without an ID column, the app numbers the tickets `T-0001`, `T-0002` and so on.
- Rows with no subject and no description are skipped.
- Any other columns appear under **Other fields** in the detail panel.
- If a workbook has several sheets, you can pick the sheet in the summary bar.
- **CSV files** work the same way and are read as one sheet. The separator (comma, semicolon, tab or `|`) is detected from the header row. Files saved as UTF-8 and files saved by Excel on Windows are both read correctly.
- **Limits:** set these in `Backend/.env`, then restart the backend.
  - `MAX_UPLOAD_MB`: the largest file, 100 MB by default. Through the Cloudflare tunnel, uploads over 100 MB are refused before they reach the app.
  - `MAX_TICKETS`: the most tickets in one sheet or CSV file, 10,000 by default. All tickets are sent to the browser at once, so very large values can make the page slow.

The `samples/` folder has files you can try. `demo_tickets.xlsx` has 57 tickets.

## Phase 2: AI solutions

Open a ticket and click **Get solution**, or click **Analyse all** to analyse every ticket, three at a time. Each answer has:
- a category and a priority
- a short summary
- the likely root cause
- numbered resolution steps
- questions to ask the user
- a confidence level

**Export to Excel** downloads `<file> - AI solutions.xlsx`. It contains every ticket with its original columns, followed by:
- AI priority, with a colour fill
- category and summary
- likely root cause
- numbered resolution steps
- questions for the user
- confidence, and which AI produced the answer

Tickets that weren't analysed are marked "Not analysed". An **About** sheet records the source file, the export time and a "not verified" note. Text that starts with `=` is always written as plain text, never as a formula.

**Choosing the AI.** Copy `Backend/.env.example` to `Backend/.env`, set `AI_PROVIDER`, add that provider's key, and restart the backend.

| `AI_PROVIDER` | Key | Notes |
|---|---|---|
| `gemini` | `GEMINI_API_KEY` | Free key at https://aistudio.google.com/apikey. Default model `gemini-3.7-flash` (change it with `GEMINI_MODEL`). The free tier has daily limits, and Google may use free-tier data to improve its products. Don't send confidential tickets on the free tier. |
| `claude` | `ANTHROPIC_API_KEY` | Needs prepaid credit. Default model `claude-opus-5-5` (change it with `CLAUDE_MODEL`), with server-side refusal fallback turned on. |
| `demo` | none | Sample answers from simple keyword rules, labelled clearly on the page. |

If `AI_PROVIDER` is not set, the app uses Claude when its key is present, then Gemini, then demo mode.

## Reusable components (connected to the Reusable Component Assistant)

When you analyse a ticket, the backend also searches the Reusable Component Assistant (RCA) for matching components:

1. It searches with the ticket's subject and description and keeps the top 5 components.
2. It sends only the name, type, module, status and a short description of each component to the AI. File contents are never sent.
3. The AI names the ones that would help. Names it makes up are dropped.

The ticket's detail panel lists the matches, with the AI's picks first, marked "Recommended by AI". Each file has a download button; downloads come from RCA, which reads them from Oracle. The table shows a "♻ N reusable" pill on each ticket with picks. The Excel export has a "Suggested reusable components" column.

RCA runs as its own app. Start it on port 8001, without changing its files:

```powershell
cd "D:\RU app\reusable-component-assistant"
$env:PORT="8001"; $env:HOST="127.0.0.1"; .\.venv\Scripts\python.exe app.py
```

To use a different address, set `COMPONENTS_URL` in `Backend/.env`. Set it to an empty value to turn the feature off. If RCA isn't running, tickets are still analysed and the panel says why there are no components.

## Run

Backend (Python 3.11 or later):

```powershell
cd Backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Frontend (Node 20 or later), in a second terminal:

```powershell
cd Frontend
npm install
npm run dev
```

Open http://localhost:5173. The dev server forwards `/api` requests to the backend on port 8000.

### Start everything with one command

After the one-time setup, run this from the project folder, or double-click `start-all.cmd`:

```powershell
.\start-all.cmd            # local use: opens http://localhost:5173
.\start-all.cmd -Share     # also builds the app and starts the Cloudflare tunnel
```

Each server opens in its own window, and closing a window stops that server. The script waits until each server answers. With `-Share`, it prints the `trycloudflare.com` link to share. A server that is already running is skipped. Add `-NoComponents` to skip the Reusable Component Assistant.

### Start each server by hand

The setup above is needed only once. To start the servers without the script, open three PowerShell terminals, run one block in each, and leave them open.

1. Reusable Component Assistant (port 8001). This is optional: without it, no reusable components are suggested.

   ```powershell
   cd "D:\RU app\reusable-component-assistant"
   $env:PORT="8001"; $env:HOST="127.0.0.1"; .\.venv\Scripts\python.exe app.py
   ```

   It's ready when it shows `Uvicorn running on http://127.0.0.1:8001`.

2. Backend (port 8000):

   ```powershell
   cd D:\AI_Ticket_analysis_and_resolution_applcation\Backend
   .\.venv\Scripts\python -m uvicorn app.main:app --port 8000
   ```

   It's ready when it shows `Uvicorn running on http://127.0.0.1:8000`, which takes about 30 seconds.

3. Frontend (port 5173):

   ```powershell
   cd D:\AI_Ticket_analysis_and_resolution_applcation\Frontend
   npm run dev
   ```

   It's ready when it shows `Local: http://localhost:5173/`.

Open http://localhost:5173. If `APP_PASSWORD` is set in `Backend/.env`, sign in with that password. Press **Ctrl+C** in a terminal to stop that server. If a server fails with "port already in use", a copy of it is already running.

## Sharing with a password (Cloudflare tunnel)

In `Backend/.env`, set `APP_PASSWORD=<password>`. Every API call then needs a sign-in. After 5 wrong passwords, that address is blocked for 15 minutes. Remove `APP_PASSWORD` to turn sign-in off.

**One-time setup: get cloudflared.** No admin rights are needed. Download Cloudflare's standalone program to `%USERPROFILE%\cloudflared\cloudflared.exe`:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\cloudflared"
Invoke-WebRequest "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile "$env:USERPROFILE\cloudflared\cloudflared.exe"
```

If you have admin rights, you can instead run `winget install --id Cloudflare.cloudflared` and approve the UAC prompt. Then run `cloudflared` directly.

**Start everything.** Open a PowerShell terminal for each step and leave each one open.

1. Reusable Component Assistant (port 8001):

   ```powershell
   cd "D:\RU app\reusable-component-assistant"
   $env:PORT="8001"; $env:HOST="127.0.0.1"; .\.venv\Scripts\python.exe app.py
   ```

2. Backend (port 8000). It takes about 30 seconds to start.

   ```powershell
   cd D:\AI_Ticket_analysis_and_resolution_applcation\Backend
   .\.venv\Scripts\python -m uvicorn app.main:app --port 8000
   ```

3. Built frontend (port 4173). Run `npm run build` again only after code changes.

   ```powershell
   cd D:\AI_Ticket_analysis_and_resolution_applcation\Frontend
   npm run build
   npm run preview
   ```

4. Tunnel:

   ```powershell
   & "$env:USERPROFILE\cloudflared\cloudflared.exe" tunnel --url http://localhost:4173
   ```

   Find the `https://….trycloudflare.com` line in its output.

5. Share that link and the password.

The link works only while this computer is awake and the servers and the tunnel are running. It changes every time the tunnel restarts, so share the new one each time. Press **Ctrl+C** in a terminal to stop that server.

## Deploying on Render

Deploy the backend as a **Web Service** and the frontend as a **Static Site**. They get different addresses, so each needs the other's address.

**1. Backend (Web Service)**

| Setting | Value |
|---|---|
| Root Directory | `Backend` |
| Runtime | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/api/health` |

Environment variables: the same ones as `Backend/.env` (`AI_PROVIDER`, the AI key, `APP_PASSWORD` and so on), plus:
- `CORS_ORIGINS`: the Static Site's address, for example `https://tickets-frontend.onrender.com`. Separate several with commas. Without this, the browser blocks every call from the frontend.
- `COMPONENTS_URL`: set it to an empty value. The Reusable Component Assistant runs on your own computer, so Render can't reach it.

**2. Frontend (Static Site)**

| Setting | Value |
|---|---|
| Root Directory | `Frontend` |
| Build Command | `npm ci && npm run build` |
| Publish Directory | `dist` |

Environment variable:
- `VITE_API_URL`: the backend's address, for example `https://tickets-backend.onrender.com`.

**Notes:**
- `VITE_API_URL` is built into the page, so after changing it, run **Manual Deploy → Clear build cache & deploy** on the Static Site.
- After changing `CORS_ORIGINS`, the backend redeploys by itself.
- On Render's free plan, the backend sleeps after 15 minutes without use, and the first request afterwards takes up to a minute.

## Tests

```powershell
cd Backend;  .\.venv\Scripts\python -m pytest
cd Frontend; npm test
```

## API

- `POST /api/excel/export`
  - Send JSON: `{file_name, sheet, items: [{ticket, result | null}]}`.
  - It returns the .xlsx file.
- `GET /api/ai/status` returns `{mode: "claude" | "gemini" | "demo", model, reason}`.
- `POST /api/ai/analyze`
  - Send JSON: `{"ticket": {row, id, subject, description, other_fields}}`.
  - It returns `{ticket_id, row, source, model, analysis, components, components_note}`. `analysis.suggested_components` holds the names of the components the AI picked.
- `GET /api/components/status` returns `{available, components, reason}`.
- `GET /api/components/files/{file_id}/download` streams a component file from RCA.
- `GET /api/health`
- `POST /api/excel/read`
  - Send it as multipart form data: `file` (required: `.xlsx`, `.xlsm` or `.csv`) and `sheet` (optional).
  - It returns the file name, the sheet, the sheet list, the detected columns, the tickets, the count of blank rows skipped and any warnings.
