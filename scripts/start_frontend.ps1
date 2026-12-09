$ErrorActionPreference = "Stop"
Write-Host "Starting MedRelay AI React Frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
Push-Location frontend
npm run dev
Pop-Location
