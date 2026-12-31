@echo off
setlocal
title IntelliVendor - BCA Final Year Project
cd /d "%~dp0"

set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if not defined PY_CMD (
    where py >nul 2>nul && set "PY_CMD=py -3"
)

if not defined PY_CMD (
    echo Python was not found. Please install Python 3.10+ and enable "Add Python to PATH".
    pause
    exit /b 1
)

if not exist ".env" if exist ".env.example" copy ".env.example" ".env" >nul

echo [1/3] Checking ML model and dataset...
%PY_CMD% -c "from pathlib import Path; assert Path('models/rf_delay_risk.joblib').exists()" >nul 2>nul
if errorlevel 1 (
    %PY_CMD% train_models.py
    if errorlevel 1 goto error
)

echo [2/3] Ensuring demo database is ready...
%PY_CMD% seed_demo.py
if errorlevel 1 goto error

echo [3/3] Starting IntelliVendor at http://127.0.0.1:5000
echo Demo Admin Login: admin@intellivendor.local / Admin@123
echo Demo Staff Login: staff@intellivendor.local / Staff@123
start "" http://127.0.0.1:5000
%PY_CMD% app.py
goto end

:error
echo.
echo Startup failed. Check that Flask, NumPy, Pandas, Scikit-learn and Joblib are installed:
echo   pip install -r requirements.txt
pause

:end
endlocal
