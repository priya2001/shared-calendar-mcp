from __future__ import annotations

from pathlib import Path
import sys

# Ensure backend/ is importable when deployed as a Vercel Serverless Function
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402, F401
