$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot

function Invoke-SetupStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program failed with exit code $LASTEXITCODE"
    }
}

Push-Location -LiteralPath $projectRoot
try {
    if (-not (Test-Path ".venv/Scripts/python.exe")) {
        Invoke-SetupStep python @("-m", "venv", ".venv")
    }
    $python = ".venv/Scripts/python.exe"
    Invoke-SetupStep $python @("-m", "pip", "install", "-r", "backend/requirements.txt")
    if (-not (Test-Path "data/seed/manifest.json")) {
        Invoke-SetupStep $python @("scripts/generate_dataset.py", "--output", "data/seed")
    }
    Invoke-SetupStep $python @("scripts/bootstrap.py")
    Invoke-SetupStep npm.cmd @("--prefix", "frontend", "ci", "--no-audit", "--no-fund")
    Write-Host "MedRelay AI setup complete." -ForegroundColor Green
} finally {
    Pop-Location
}
