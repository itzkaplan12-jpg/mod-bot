@echo off
cd /d "%~dp0"
title Mod bot

REM Everything lives in config.json. No prompts, no pasting.
if not exist "config.json" (
    echo config.json is missing. Copy config.example.json to config.json and fill it in.
    pause
    exit /b 1
)

where python >nul 2>nul
if errorlevel 1 (
    echo Python not found. Install it from python.org and tick "Add to PATH".
    pause
    exit /b 1
)

python -c "import discord" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies...
    python -m pip install --quiet -r requirements.txt
    if errorlevel 1 (
        echo pip install failed.
        pause
        exit /b 1
    )
)

echo Starting bot...
python bot.py
pause
