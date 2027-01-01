@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")
start "SEC Credit Monitor" cmd /k "%PY% monitor.py"
timeout /t 2 /nobreak >nul
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
 start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" "http://127.0.0.1:8766/"
) else if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" (
 start "" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "http://127.0.0.1:8766/"
) else (
 start "" chrome "http://127.0.0.1:8766/"
)
