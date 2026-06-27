# Register DesktopOrganizer context menu + SendTo
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\common.ps1"

$ToolDir    = $PSScriptRoot
$ScriptPath = Join-Path $ToolDir "organizer.py"
$py         = Get-OrganizerPython
$PythonW    = $py.PythonW
$MenuId     = "DesktopOrganizerArchive"
function Get-MenuLabel([string]$FilePath) {
    $line = Get-Content $FilePath -Encoding UTF8 |
        ForEach-Object { $_.Trim() } |
        Where-Object { $_ -and -not $_.StartsWith("#") } |
        Select-Object -First 1
    if (-not $line) { throw "Menu label file is empty: $FilePath" }
    return $line
}

$MenuLabel  = Get-MenuLabel (Join-Path $ToolDir "menu_label.txt")
$CmdLine    = "`"$PythonW`" `"$ScriptPath`" --archive `"%1`""

$MenuIdAll  = "DesktopOrganizerArchiveAll"
$MenuLabelAll = Get-MenuLabel (Join-Path $ToolDir "menu_label_all.txt")
$CmdLineAll = "`"$PythonW`" `"$ScriptPath`" --archive-all"

function Register-ShellMenuReg([string]$Root) {
    $base = "HKCU\Software\Classes\$Root\shell\$MenuId"
    reg add "$base" /ve /d $MenuLabel /f | Out-Null
    reg add "$base" /v Icon /d "$PythonW,0" /f | Out-Null
    reg add "$base\command" /ve /d $CmdLine /f | Out-Null
    Write-Host "  OK $Root"
}

function Register-DesktopBackgroundMenu {
    $base = "HKCU\Software\Classes\DesktopBackground\shell\$MenuIdAll"
    reg add "$base" /ve /d $MenuLabelAll /f | Out-Null
    reg add "$base" /v Icon /d "$PythonW,0" /f | Out-Null
    reg add "$base\command" /ve /d $CmdLineAll /f | Out-Null
    Write-Host "  OK DesktopBackground"
}

Write-Host "[1/4] Register shell menus (single file)..." -ForegroundColor Cyan
Register-ShellMenuReg "*"
Register-ShellMenuReg "AllFilesystemObjects"

Write-Host "[2/4] Register desktop background menu (batch)..." -ForegroundColor Cyan
Register-DesktopBackgroundMenu

Write-Host "[3/4] Register SendTo..." -ForegroundColor Cyan
$SendToDir = Join-Path $env:APPDATA "Microsoft\Windows\SendTo"
New-Item -ItemType Directory -Path $SendToDir -Force | Out-Null

$RunnerBat = Join-Path $ToolDir "archive_now.bat"
$runnerContent = "@echo off`r`nchcp 65001 >nul`r`n`"$PythonW`" `"$ScriptPath`" --archive `"%~1`"`r`n"
[System.IO.File]::WriteAllText($RunnerBat, $runnerContent, [System.Text.Encoding]::ASCII)

$RunnerAllBat = Join-Path $ToolDir "archive_all.bat"
$runnerAllContent = "@echo off`r`nchcp 65001 >nul`r`n`"$PythonW`" `"$ScriptPath`" --archive-all`r`n"
[System.IO.File]::WriteAllText($RunnerAllBat, $runnerAllContent, [System.Text.Encoding]::ASCII)

Get-ChildItem $SendToDir -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Name -match "DesktopOrganizer|归档.*SyncDesktop|SyncDesktop.*归档|整理桌面") {
        Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue
    }
}

$LinkPath = Join-Path $SendToDir "$MenuLabel.lnk"
if (Test-Path $LinkPath) { Remove-Item $LinkPath -Force }

$Wsh = New-Object -ComObject WScript.Shell
$Sc = $Wsh.CreateShortcut($LinkPath)
$Sc.TargetPath = $RunnerBat
$Sc.WorkingDirectory = $ToolDir
$Sc.IconLocation = "$PythonW,0"
$Sc.Save()
Write-Host "  OK SendTo -> $MenuLabel.lnk"

Write-Host "[4/4] Refresh Explorer..." -ForegroundColor Cyan
Stop-Process -Name explorer -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Start-Process explorer

Write-Host "[OK] Single file: $MenuLabel" -ForegroundColor Green
Write-Host "[OK] Batch desktop: $MenuLabelAll" -ForegroundColor Green
