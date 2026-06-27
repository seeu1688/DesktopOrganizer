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

# 清理历史残留：旧版本生成的 .bat 与 .lnk
$LegacyBats = @(
    (Join-Path $ToolDir "archive_now.bat"),
    (Join-Path $ToolDir "archive_all.bat")
)
foreach ($b in $LegacyBats) {
    if (Test-Path $b) {
        Remove-Item $b -Force -ErrorAction SilentlyContinue
        Write-Host "  cleaned legacy: $b"
    }
}
Get-ChildItem $SendToDir -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Name -match "DesktopOrganizer|归档.*SyncDesktop|SyncDesktop.*归档|整理桌面") {
        Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue
    }
}

$LinkPath = Join-Path $SendToDir "$MenuLabel.lnk"
if (Test-Path $LinkPath) { Remove-Item $LinkPath -Force }

# 直接以 pythonw 为 Target，SendTo 会把所选文件路径作为额外参数追加到末尾。
# 这样消除了 .bat 中间层：(1) 不再有 cmd 窗口闪烁；(2) 路径含 CJK 也不会被 ASCII 编码破坏。
$Wsh = New-Object -ComObject WScript.Shell
$Sc = $Wsh.CreateShortcut($LinkPath)
$Sc.TargetPath = $PythonW
$Sc.Arguments  = "`"$ScriptPath`" --archive"
$Sc.WorkingDirectory = $ToolDir
$Sc.IconLocation = "$PythonW,0"
$Sc.Description = "$MenuLabel"
$Sc.Save()
Write-Host "  OK SendTo -> $MenuLabel.lnk (pythonw direct, no .bat)"

Write-Host "[4/4] Refresh Explorer..." -ForegroundColor Cyan
# Use SHChangeNotify(SHCNE_ASSOCCHANGED) to refresh shell namespace without killing user windows.
try {
    $sig = @'
[DllImport("shell32.dll", CharSet = CharSet.Auto)]
public static extern void SHChangeNotify(int wEventId, int uFlags, IntPtr dwItem1, IntPtr dwItem2);
'@
    Add-Type -MemberDefinition $sig -Namespace WinAPI -Name Shell -ErrorAction Stop
    # SHCNE_ASSOCCHANGED = 0x08000000, SHCNF_IDLIST = 0x0000
    [WinAPI.Shell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)
    Write-Host "  OK shell notified" -ForegroundColor Green
} catch {
    Write-Warning "  [WARN] SHChangeNotify failed: $($_.Exception.Message)"
    Write-Warning "  Right-click menu will apply after next Explorer restart or sign-out."
}

Write-Host "[OK] Single file: $MenuLabel" -ForegroundColor Green
Write-Host "[OK] Batch desktop: $MenuLabelAll" -ForegroundColor Green
