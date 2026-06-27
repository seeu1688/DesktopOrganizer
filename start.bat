@echo off
setlocal
set "PYW="
for /f "delims=" %%i in ('where pythonw 2^>nul') do (
    set "PYW=%%i"
    goto :found
)
for %%v in (313 312 311) do (
    if exist "C:\Python%%v\pythonw.exe" (
        set "PYW=C:\Python%%v\pythonw.exe"
        goto :found
    )
)
echo [FAIL] pythonw.exe not found.
echo        Install Python 3.11+ and ensure it is on PATH, then retry.
exit /b 1
:found
start "" "%PYW%" "%~dp0organizer.py"
echo DesktopOrganizer started in background. See organizer.log
