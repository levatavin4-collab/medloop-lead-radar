@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .env copy .env.example .env >nul
where py >nul 2>nul
if %errorlevel%==0 (py -3 radar.py once) else (python radar.py once)
if exist data\dashboard.html start "" "%~dp0data\dashboard.html"
pause
