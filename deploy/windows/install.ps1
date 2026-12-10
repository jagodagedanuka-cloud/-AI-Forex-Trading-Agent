# AI Forex Trading Agent - backend installer for a WINDOWS VPS / PC (MT5 only runs on Windows).
# Run in an elevated PowerShell from the repository's deploy\windows folder:  .\install.ps1
$ErrorActionPreference = "Stop"
$root = Resolve-Path "$PSScriptRoot\..\..\backend"
Set-Location $root
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python 3.11+ (64-bit) is required: https://www.python.org/downloads/windows/" }
$v = python -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])"
if ([int]$v -lt 311) { throw "Python 3.11+ required" }
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Write-Host "Running backend tests..."
& .\.venv\Scripts\python.exe -m pytest tests -q
if (-not (Test-Path ".env")) { & .\.venv\Scripts\python.exe scripts\set_api_key.py } else { Write-Host ".env exists - keeping it (run scripts\set_api_key.py to rotate the API key)" }
$port = 8443
New-NetFirewallRule -DisplayName "AI Forex Agent" -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow -ErrorAction SilentlyContinue | Out-Null
$action = New-ScheduledTaskAction -Execute "$root\start.bat" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtStartup
Register-ScheduledTask -TaskName "AIForexAgent" -Action $action -Trigger $trigger -RunLevel Highest -Force | Out-Null
Write-Host "`nInstalled. NEXT STEPS:"
Write-Host " 1. Open MetaTrader 5, log in to your IC Markets account, enable Tools > Options > Expert Advisors > 'Allow algorithmic trading'."
Write-Host " 2. Provide HTTPS: put a certificate at backend\certs\fullchain.pem + privkey.pem (e.g. Let's Encrypt) OR use deploy\windows\Caddyfile / a Cloudflare Tunnel."
Write-Host " 3. Start now:  Start-ScheduledTask AIForexAgent   (or run backend\start.bat)"
