@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment .venv not found. Please run Phase 1 setup first.
    pause
    exit /b 1
)

echo Starting Garmin Sports Analytics Lab (http://localhost:8501)...
start "GarminAnalyticsServer" /min .venv\Scripts\python.exe -m streamlit run app.py --server.port 8501 --server.headless true

timeout /t 3 /nobreak >nul

if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --app=http://localhost:8501
) else if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" --app=http://localhost:8501
) else (
    start "" http://localhost:8501
)
