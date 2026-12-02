# ==============================================================================
# HEG Genève — Script de lancement de l'Auto-Correcteur Cisco IOS & Topologie
# ==============================================================================

$ErrorActionPreference = "Stop"

function Stop-PortListener {
    param([int[]]$Ports)
    foreach ($port in $Ports) {
        $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        foreach ($c in $conns) {
            if ($c.OwningProcess -gt 0) {
                Write-Host "Arrêt du processus existant sur le port $port (PID $($c.OwningProcess))..." -ForegroundColor DarkGray
                Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

Write-Host "Nettoyage des ports 8000, 8001 et 5173..." -ForegroundColor DarkGray
Stop-PortListener -Ports @(8000, 8001, 5173)

$backendPython = Join-Path $PSScriptRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $backendPython)) {
    throw "Environnement virtuel Python introuvable : $backendPython"
}

Write-Host "Démarrage du Backend FastAPI (Port 8001)..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "Set-Location '$PSScriptRoot\backend'; & '$backendPython' -m uvicorn main:app --host 127.0.0.1 --port 8001 --reload"
)

Write-Host "Démarrage du Frontend React + Vite (Port 5173)..." -ForegroundColor Green
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "Set-Location '$PSScriptRoot\frontend'; npm run dev -- --port 5173"
)

# Attente que le backend et le frontend répondent avant d'ouvrir le navigateur
$deadline = (Get-Date).AddSeconds(20)
$backendReady = $false
$frontendReady = $false
while ((Get-Date) -lt $deadline -and (-not ($backendReady -and $frontendReady))) {
    if (-not $backendReady) {
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8001/api/health" -TimeoutSec 1
            if ($resp.status -eq "ok") { $backendReady = $true }
        } catch {}
    }
    if (-not $frontendReady) {
        try {
            $r = Invoke-WebRequest -Uri "http://localhost:5173" -UseBasicParsing -TimeoutSec 1
            if ($r.StatusCode -eq 200) { $frontendReady = $true }
        } catch {}
    }
    if (-not ($backendReady -and $frontendReady)) {
        Start-Sleep -Milliseconds 500
    }
}

if ($backendReady -and $frontendReady) {
    Write-Host "Backend (8001) et Frontend (5173) prêts !" -ForegroundColor Green
} else {
    Write-Host "Avertissement : un serveur met plus de temps à démarrer (Backend=$backendReady, Frontend=$frontendReady)." -ForegroundColor Yellow
}

Start-Process "http://localhost:5173"
Write-Host "Application ouverte sur http://localhost:5173" -ForegroundColor Yellow
