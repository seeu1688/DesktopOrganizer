@echo off
setlocal
for /f "delims=" %%i in ('where pythonw 2^>nul') do set "PYW=%%i" & goto :found
set "PYW=C:\Python313\pythonw.exe"
:found
start "" "%PYW%" "%~dp0organizer.py"
echo DesktopOrganizer started in background. See organizer.log
