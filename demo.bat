@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% radar.py --data preview seed
start "" http://127.0.0.1:8765
%PY% webapp.py --data preview
pause
