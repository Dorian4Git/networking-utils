@echo off
title HEG Auto-Correct Config - Demarrage
echo ==============================================================
echo   HEG Geneve - Correcteur Automatique Cisco IOS (63-13 / 64-21)
echo ==============================================================
echo.

echo [1/3] Nettoyage des ports 8001 (Backend) et 5173 (Frontend)...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8001 ^| findstr LISTENING') do taskkill /F /PID %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :5173 ^| findstr LISTENING') do taskkill /F /PID %%a >nul 2>&1

echo [2/3] Demarrage du serveur Backend FastAPI sur http://127.0.0.1:8001 ...
start "HEG Backend (Port 8001)" cmd /k "cd /d %~dp0backend && .venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001"

echo [3/3] Demarrage de l'interface Web sur http://localhost:5173 ...
start "HEG Frontend (Port 5173)" cmd /k "cd /d %~dp0frontend && npm run dev -- --host 127.0.0.1 --port 5173"

timeout /t 3 >nul
start http://localhost:5173
echo.
echo Application lancee sur http://localhost:5173 !

