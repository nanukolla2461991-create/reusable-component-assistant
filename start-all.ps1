<#
.SYNOPSIS
  Starts the Reusable Component Assistant, the backend and the frontend, each in its own window.

.EXAMPLE
  .\start-all.ps1                 # local use: dev server on http://localhost:5173
  .\start-all.ps1 -Share          # build, serve on port 4173 and open a Cloudflare tunnel
  .\start-all.ps1 -NoComponents   # skip the Reusable Component Assistant
#>
param(
    [switch]$Share,
    [switch]$NoComponents,
    [string]$RcaDir = "D:\RU app\reusable-component-assistant"
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot

function Test-PortInUse([int]$Port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

function Start-ServerWindow([string]$Title, [string]$Dir, [string]$Command) {
    $script = "`$Host.UI.RawUI.WindowTitle = '$Title'; Set-Location -LiteralPath '$Dir'; $Command"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    Start-Process powershell -ArgumentList "-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $encoded | Out-Null
}

function Wait-Url([string]$Name, [string]$Url, [int]$TimeoutSec = 90) {
    Write-Host "  Waiting for $Name ..." -NoNewline
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 5 | Out-Null
            Write-Host " ready" -ForegroundColor Green
            return $true
        } catch {
            # A 401 still means the server is up.
            if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 401) {
                Write-Host " ready" -ForegroundColor Green
                return $true
            }
            Start-Sleep -Seconds 2
        }
    }
    Write-Host " not responding after $TimeoutSec s; check its window" -ForegroundColor Yellow
    return $false
}

function Start-Server([string]$Name, [int]$Port, [string]$Dir, [string]$Command, [string]$CheckUrl, [int]$TimeoutSec = 90) {
    Write-Host "$Name (port $Port)"
    if (Test-PortInUse $Port) {
        Write-Host "  Already running; skipped" -ForegroundColor DarkGray
        return
    }
    if (-not (Test-Path -LiteralPath $Dir)) {
        Write-Host "  Folder not found: $Dir; skipped" -ForegroundColor Yellow
        return
    }
    Start-ServerWindow $Name $Dir $Command
    Wait-Url $Name $CheckUrl $TimeoutSec | Out-Null
}

# 1. Reusable Component Assistant
if ($NoComponents) {
    Write-Host "Reusable Component Assistant: skipped (-NoComponents)" -ForegroundColor DarkGray
} else {
    Start-Server "Reusable Component Assistant" 8001 $RcaDir `
        '$env:PORT="8001"; $env:HOST="127.0.0.1"; .\.venv\Scripts\python.exe app.py' `
        "http://127.0.0.1:8001/"
}

# 2. Backend
Start-Server "Backend" 8000 (Join-Path $Root "Backend") `
    '.\.venv\Scripts\python -m uvicorn app.main:app --port 8000' `
    "http://127.0.0.1:8000/api/health" 120

# 3. Frontend
$frontend = Join-Path $Root "Frontend"
if (-not $Share) {
    Start-Server "Frontend" 5173 $frontend 'npm run dev' "http://localhost:5173/"
    Write-Host ""
    Write-Host "Open http://localhost:5173" -ForegroundColor Cyan
    return
}

Write-Host "Frontend build"
Push-Location $frontend
try {
    npm run build | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "npm run build failed" }
} finally {
    Pop-Location
}
Start-Server "Frontend preview" 4173 $frontend 'npm run preview' "http://localhost:4173/"

# 4. Cloudflare tunnel
Write-Host "Cloudflare tunnel"
if (Get-Process cloudflared -ErrorAction SilentlyContinue) {
    Write-Host "  A tunnel is already running; skipped. Its window shows the link." -ForegroundColor DarkGray
    return
}
$cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cloudflared) { $cloudflared = Join-Path $env:USERPROFILE "cloudflared\cloudflared.exe" }
if (-not (Test-Path -LiteralPath $cloudflared)) {
    Write-Host "  cloudflared not found. See 'Sharing with a password' in README.md." -ForegroundColor Yellow
    return
}

$log = Join-Path $env:TEMP "ticket-reader-tunnel.log"
Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
Start-ServerWindow "Cloudflare tunnel" $Root "& '$cloudflared' tunnel --url http://localhost:4173 --logfile '$log'"

Write-Host "  Waiting for the link ..." -NoNewline
$url = $null
$deadline = (Get-Date).AddSeconds(60)
while (-not $url -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    if (Test-Path -LiteralPath $log) {
        $m = Select-String -LiteralPath $log -Pattern "https://[a-z0-9.-]+\.trycloudflare\.com" | Select-Object -First 1
        if ($m) { $url = $m.Matches[0].Value }
    }
}
if ($url) {
    Write-Host " ready" -ForegroundColor Green
    Write-Host ""
    Write-Host "Share this link with the password from Backend\.env:" -ForegroundColor Cyan
    Write-Host "  $url" -ForegroundColor Cyan
} else {
    Write-Host " no link after 60 s; check the tunnel window" -ForegroundColor Yellow
}
