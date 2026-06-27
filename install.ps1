# DesktopOrganizer installer
# Run as normal user (task is registered for current account)

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\common.ps1"

$ToolDir    = $PSScriptRoot
$ScriptPath = Join-Path $ToolDir "organizer.py"
$py         = Get-OrganizerPython
$Python     = $py.Python
$PythonW    = $py.PythonW

function Write-Step($msg)  { Write-Host $msg -ForegroundColor Cyan }
function Write-Ok($msg)    { Write-Host $msg -ForegroundColor Green }
function Write-Warn($msg)  { Write-Host $msg -ForegroundColor Yellow }
function Write-Err($msg)   { Write-Host $msg -ForegroundColor Red }

$configPath = Join-Path $ToolDir "config.json"
$examplePath = Join-Path $ToolDir "config.example.json"
if (-not (Test-Path $configPath) -and (Test-Path $examplePath)) {
    Copy-Item $examplePath $configPath
    Write-Warn "[WARN] Created config.json from config.example.json - please edit api_key and paths."
}

Write-Step "[1/3] Installing Python dependencies..."
Write-Host "      python: $Python"

$pipArgs = @(
    "-m", "pip", "install",
    "--no-cache-dir",
    "--timeout", "120",
    "-r", (Join-Path $ToolDir "requirements.txt")
)

& $Python @pipArgs
if ($LASTEXITCODE -ne 0) {
    Write-Warn "[WARN] pip install failed (exit $LASTEXITCODE)."
    Write-Warn "       Checking if required packages are already available..."

    $required = @("litellm", "watchdog", "pdfplumber", "python-docx", "openpyxl")
    $missing = @()
    foreach ($pkg in $required) {
        & $Python -m pip show $pkg 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { $missing += $pkg }
    }

    if ($missing.Count -gt 0) {
        Write-Err "[FAIL] Missing packages: $($missing -join ', ')"
        Write-Err "       Close other pip/python processes and retry, or run:"
        Write-Err "       $Python -m pip install --no-cache-dir -r `"$ToolDir\requirements.txt`""
        exit 1
    }
    Write-Ok "[OK] Required packages already installed, continuing."
} else {
    Write-Ok "[OK] Dependencies installed."
}

Write-Host ""
Write-Step "[2/3] Registering logon scheduled task..."

$Action = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$ScriptPath`"" `
    -WorkingDirectory $ToolDir

$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$Settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable

try {
    Register-ScheduledTask `
        -TaskName "DesktopOrganizer" `
        -Action $Action `
        -Trigger $Trigger `
        -Settings $Settings `
        -User $env:USERNAME `
        -Description "Desktop file organizer" `
        -Force | Out-Null
} catch {
    Write-Err "[FAIL] Could not register scheduled task: $($_.Exception.Message)"
    exit 1
}

Write-Ok "[OK] Task 'DesktopOrganizer' registered (starts at logon)."

Write-Host ""
Write-Step "[3/3] Registering context menu..."
$RegScript = Join-Path $ToolDir "register_menu.ps1"
if (Test-Path $RegScript) {
    & $RegScript
} else {
    Write-Warn "[WARN] register_menu.ps1 not found, skip context menu."
}

Write-Host ""
Write-Host "Start now:"
Write-Host "  Start-Process '$PythonW' -ArgumentList '\`"$ScriptPath\`"' -WorkingDirectory '$ToolDir' -WindowStyle Hidden"
Write-Host ""
Write-Host "View log:"
Write-Host "  $ToolDir\organizer.log"
Write-Host "  $ToolDir\archive_history.jsonl"
