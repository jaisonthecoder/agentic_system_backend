#!/bin/bash
# ═══════════════════════════════════════════════════
#  AgentOS — One-command startup script
# ═══════════════════════════════════════════════════

set -e
cd "$(dirname "$0")"

echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║           AgentOS — Starting Up              ║"
echo "╚══════════════════════════════════════════════╝"
echo ""

# 1. Check Python
if ! command -v python3 &>/dev/null; then
  echo "❌  Python 3 not found. Install from https://python.org"
  exit 1
fi
echo "✓  Python: $(python3 --version)"

# 2. Check dependencies
if ! python3 -c "import fastapi" 2>/dev/null; then
  echo "→  Installing dependencies..."
  pip install -r requirements.txt -q
fi
echo "✓  Dependencies installed"

# 3. Check .env
if [ ! -f config/.env ]; then
  echo "→  Creating config/.env from example..."
  cp config/.env.example config/.env
  echo "⚠  Edit config/.env and add your ANTHROPIC_API_KEY for full functionality"
  echo "   (System works in demo mode without it)"
fi
echo "✓  Config ready"

# 4. Start the server
echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║  🚀  Backend:  http://localhost:8000          ║"
echo "║  📖  API docs: http://localhost:8000/docs     ║"
echo "║  🖥  Open ui.html in your browser            ║"
echo "╚══════════════════════════════════════════════╝"
echo ""
echo "Press Ctrl+C to stop."
echo ""

uvicorn src.layer0_interface.api:app \
  --host 0.0.0.0 \
  --port 8000 \
  --reload \
  --log-level info
