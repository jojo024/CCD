# Camera Control Dashboard Startup Script (Windows PowerShell)
# Usage: .\scripts\start-ccd-windows.ps1

$ErrorActionPreference = "Stop"

# Colors for output
$Blue = "Blue"
$Green = "Green"
$Red = "Red"
$Yellow = "Yellow"

Write-Host "╔════════════════════════════════════════════════════════════╗" -ForegroundColor $Blue
Write-Host "║  Camera Control Dashboard (CCD) — Windows Startup          ║" -ForegroundColor $Blue
Write-Host "╚════════════════════════════════════════════════════════════╝" -ForegroundColor $Blue

# Check Python is installed
Write-Host "`n[1/5] Checking Python installation..." -ForegroundColor $Green
try {
    $pythonVersion = python --version 2>&1
    Write-Host "      ✓ $pythonVersion" -ForegroundColor $Green
} catch {
    Write-Host "      ✗ Python not found. Install from https://www.python.org/" -ForegroundColor $Red
    exit 1
}

# Check virtual environment
Write-Host "`n[2/5] Checking virtual environment..." -ForegroundColor $Green
$venvPath = ".\venv"
if (-Not (Test-Path "$venvPath\Scripts\activate")) {
    Write-Host "      ✗ Virtual environment not found at $venvPath" -ForegroundColor $Red
    Write-Host "      Creating virtual environment..." -ForegroundColor $Yellow
    python -m venv $venvPath
    if ($LASTEXITCODE -ne 0) {
        Write-Host "      ✗ Failed to create virtual environment" -ForegroundColor $Red
        exit 1
    }
    Write-Host "      ✓ Virtual environment created" -ForegroundColor $Green
}
Write-Host "      ✓ Virtual environment exists at $venvPath" -ForegroundColor $Green

# Activate virtual environment
Write-Host "`n[3/5] Activating virtual environment..." -ForegroundColor $Green
& "$venvPath\Scripts\Activate.ps1"
Write-Host "      ✓ Virtual environment activated" -ForegroundColor $Green

# Install dependencies
Write-Host "`n[4/5] Installing Python dependencies..." -ForegroundColor $Green
pip install -q -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "      ✗ Failed to install dependencies" -ForegroundColor $Red
    exit 1
}
Write-Host "      ✓ Dependencies installed" -ForegroundColor $Green

# Check .env exists
Write-Host "`n[5/5] Checking configuration..." -ForegroundColor $Green
if (-Not (Test-Path ".env")) {
    Write-Host "      ⚠ .env file not found. Creating from template..." -ForegroundColor $Yellow
    if (Test-Path ".env.example") {
        Copy-Item ".env.example" ".env"
        Write-Host "      ℹ Created .env file. PLEASE EDIT IT with your credentials:" -ForegroundColor $Yellow
        Write-Host "        - SECRET_KEY: Change to a random string" -ForegroundColor $Yellow
        Write-Host "        - ADMIN_PASSWORD: Change to your desired password" -ForegroundColor $Yellow
        Write-Host "        - ALLOWED_ORIGINS: Set to your server hostname/IP" -ForegroundColor $Yellow
        Write-Host "      Press Enter to continue, or Ctrl+C to cancel and edit .env first" -ForegroundColor $Yellow
        Read-Host
    } else {
        Write-Host "      ✗ .env.example not found. Unable to create .env" -ForegroundColor $Red
        exit 1
    }
} else {
    Write-Host "      ✓ Configuration file (.env) exists" -ForegroundColor $Green
}

# Start the application
Write-Host "`n╔════════════════════════════════════════════════════════════╗" -ForegroundColor $Green
Write-Host "║  Starting Camera Control Dashboard                          ║" -ForegroundColor $Green
Write-Host "║  Open browser: http://localhost:5000                        ║" -ForegroundColor $Green
Write-Host "║  Press Ctrl+C to stop                                       ║" -ForegroundColor $Green
Write-Host "╚════════════════════════════════════════════════════════════╝" -ForegroundColor $Green
Write-Host ""

python main.py
