@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .env copy .env.example .env >nul
where py >nul 2>nul
if %errorlevel%==0 (py -3 webapp.py) else (python webapp.py)
pause
