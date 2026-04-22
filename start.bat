@echo off
REM ═══════════════════════════════════════════════════════════════
REM  AgentOS — Windows startup script (production-ready)
REM ═══════════════════════════════════════════════════════════════

echo.
echo  AgentOS - Starting Up
echo.

cd /d "%~dp0"

REM ── Check Python ──────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found. Install from https://python.org
    pause
    exit /b 1
)

REM ── Install deps if needed ────────────────────────────────────
python -c "import fastapi" >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies...
    pip install -r requirements.txt
)

REM ── Create .env if missing ────────────────────────────────────
if not exist "config\.env" (
    if exist "config\.env.example" (
        copy "config\.env.example" "config\.env" >nul
    ) else (
        echo # Auto-generated > "config\.env"
    )
    echo Created config\.env - add your ANTHROPIC_API_KEY
)

REM ── Release port 8000 if already in use ──────────────────────
echo Checking port 8000...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":8000 " ^| findstr "LISTENING" 2^>nul') do (
    echo   Releasing stale process on port 8000 ^(PID %%P^)...
    taskkill /F /PID %%P >nul 2>&1
)
timeout /t 1 /nobreak >nul

echo.
echo  Backend:  http://localhost:8000
echo  API docs: http://localhost:8000/docs
echo  MCP:      http://localhost:8000/mcp/info
echo  Health:   http://localhost:8000/health
echo.
echo Press Ctrl+C to stop.
echo.

python -m uvicorn src.layer0_interface.api:app --host 127.0.0.1 --port 8000 --reload
