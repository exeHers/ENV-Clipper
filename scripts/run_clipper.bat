@echo off
title ENV Clipper
chcp 65001 >nul
cd /d "%~dp0.."

if not exist "run_auto_pipeline.py" (
    echo [!] ERROR: Could not find run_auto_pipeline.py in the repository root.
    echo.
    pause
    exit /b 1
)

python -u run_auto_pipeline.py

echo.
echo JOB FINISHED (Exit Code: %ERRORLEVEL%)
echo.
pause
