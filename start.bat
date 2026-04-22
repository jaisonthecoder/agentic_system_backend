@echo off
REM ═══════════════════════════════════════════════════
REM  AgentOS — Windows startup script
REM ═══════════════════════════════════════════════════

echo.
echo  AgentOS - Starting Up
echo.

cd /d "%~dp0"

REM Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found. Install from https://python.org
    pause
    exit /b 1
)

REM Install deps if needed
python -c "import fastapi" >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies...
    pip install -r requirements.txt
)

REM Create .env if missing
if not exist "config\.env" (
    copy "config\.env.example" "config\.env"
    echo Created config\.env - add your ANTHROPIC_API_KEY for full functionality
)

echo.
echo  Backend:  http://localhost:8000
echo  API docs: http://localhost:8000/docs
echo  Open ui.html in your browser
echo.
echo Press Ctrl+C to stop.
echo.

uvicorn src.layer0_interface.api:app --host 0.0.0.0 --port 8000 --reload
