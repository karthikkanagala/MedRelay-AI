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
    if (-not (Test-Path ".env")) {
        Copy-Item ".env.example" ".env"
        $genCmd = "import secrets; p=open('.env', encoding='utf-8').read(); p=p.replace('MEDRELAY_JWT_SECRET=', 'MEDRELAY_JWT_SECRET=' + secrets.token_hex(32), 1); p=p.replace('MEDRELAY_LOCAL_ADMIN_PASSWORD=', 'MEDRELAY_LOCAL_ADMIN_PASSWORD=' + secrets.token_urlsafe(16), 1); p=p.replace('MEDRELAY_LOCAL_PHARMACIST_PASSWORD=', 'MEDRELAY_LOCAL_PHARMACIST_PASSWORD=' + secrets.token_urlsafe(16), 1); p=p.replace('MEDRELAY_LOCAL_AUDITOR_PASSWORD=', 'MEDRELAY_LOCAL_AUDITOR_PASSWORD=' + secrets.token_urlsafe(16), 1); open('.env', 'w', encoding='utf-8').write(p)"
        Invoke-SetupStep $python @("-c", $genCmd)
        Write-Host "Generated gitignored .env with fresh local-only JWT secret and operator passwords." -ForegroundColor Yellow
    }
    if (-not (Test-Path "data/seed/manifest.json")) {
        Invoke-SetupStep $python @("scripts/generate_dataset.py", "--output", "data/seed")
    }
    Invoke-SetupStep $python @("scripts/bootstrap.py")
    Invoke-SetupStep npm.cmd @("--prefix", "frontend", "ci", "--no-audit", "--no-fund")
    Write-Host "MedRelay AI setup complete." -ForegroundColor Green
} finally {
    Pop-Location
}
