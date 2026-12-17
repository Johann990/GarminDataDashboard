@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment .venv not found. Please check Phase 1 setup.
    pause
    exit /b 1
)

echo ============================================================
echo   Garmin Sports Analytics - Auto-Sync & Desktop Shortcut Setup
echo ============================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$proj = (Get-Location).Path; " ^
    "$py = if (Test-Path \"$proj\.venv\Scripts\pythonw.exe\") { \"$proj\.venv\Scripts\pythonw.exe\" } else { \"$proj\.venv\Scripts\python.exe\" }; " ^
    "$action = New-ScheduledTaskAction -Execute $py -Argument 'scripts/run_pipeline.py --non-interactive --push-gas --log-file logs/pipeline.log' -WorkingDirectory $proj; " ^
    "$trigger = New-ScheduledTaskTrigger -Daily -At 7:30AM; " ^
    "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1); " ^
    "Register-ScheduledTask -TaskName 'GarminDataPipeline' -Action $action -Trigger $trigger -Settings $settings -Description 'Daily 07:30 Garmin Connect sync, analytics, coach plan, and Google Sheets push' -Force | Out-Null; " ^
    "$desktop = [Environment]::GetFolderPath('Desktop'); " ^
    "$lnkName = 'Garmin ' + [char]0x904B + [char]0x52D5 + [char]0x5206 + [char]0x6790 + '.lnk'; " ^
    "$lnkPath = Join-Path $desktop $lnkName; " ^
    "$shell = New-Object -ComObject WScript.Shell; " ^
    "$sc = $shell.CreateShortcut($lnkPath); " ^
    "$sc.TargetPath = \"$proj\launch_app.bat\"; " ^
    "$sc.WorkingDirectory = $proj; " ^
    "$sc.Description = 'Launch Garmin Sports Analytics Lab'; " ^
    "$sc.Save(); " ^
    "Write-Host ('[OK] Scheduled Task registered: GarminDataPipeline (Daily 07:30, StartWhenAvailable)'); " ^
    "Write-Host ('[OK] Desktop shortcut created: ' + $lnkPath)"

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] Setup failed with exit code %ERRORLEVEL%.
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo Setup complete! You do not need to run this script again.
pause
