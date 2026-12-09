$ErrorActionPreference = "Stop"
Write-Host "Starting MedRelay AI FastAPI Backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
