# Shared helpers for install.ps1 / register_menu.ps1

function Get-OrganizerPython {
    $candidates = @()

    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }

    foreach ($fixed in @(
        "C:\Python313\python.exe",
        "C:\Python312\python.exe",
        "C:\Python311\python.exe"
    )) {
        if (Test-Path $fixed) { $candidates += $fixed }
    }

    foreach ($py in ($candidates | Select-Object -Unique)) {
        $dir = Split-Path $py -Parent
        $pyw = Join-Path $dir "pythonw.exe"
        if (-not (Test-Path $pyw)) { continue }
        # Verify version >= 3.11
        try {
            $verOut = & $py -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($LASTEXITCODE -ne 0) { continue }
            $parts = $verOut.Trim().Split('.')
            $major = [int]$parts[0]
            $minor = [int]$parts[1]
            if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 11)) {
                Write-Warning "Skipping $py (version $verOut, need >= 3.11)"
                continue
            }
        } catch {
            continue
        }
        return @{ Python = $py; PythonW = $pyw }
    }

    throw "Python 3.11+ with pythonw.exe not found. Install Python 3.11+ and ensure it is on PATH."
}
