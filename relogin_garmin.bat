@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment .venv not found.
    pause
    exit /b 1
)

echo ============================================================
echo   Garmin Connect Re-Authentication (MFA / Token Reset)
echo ============================================================
echo.

.venv\Scripts\python.exe scripts/auth_login.py --reset

echo.
if %ERRORLEVEL% EQU 0 (
    echo [OK] Garmin login token refreshed successfully.
) else (
    echo [ERROR] Re-authentication failed. Please check .env credentials or network.
)
pause
