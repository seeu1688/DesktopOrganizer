# Shared helpers for install.ps1 / register_menu.ps1

function Get-OrganizerPython {
    $candidates = @()

    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }

    foreach ($fixed in @("C:\Python313\python.exe", "C:\Python312\python.exe")) {
        if (Test-Path $fixed) { $candidates += $fixed }
    }

    foreach ($py in ($candidates | Select-Object -Unique)) {
        $dir = Split-Path $py -Parent
        $pyw = Join-Path $dir "pythonw.exe"
        if (Test-Path $pyw) {
            return @{ Python = $py; PythonW = $pyw }
        }
    }

    throw "Python/pythonw not found. Install Python 3.11+ and ensure it is on PATH."
}
