@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "分析脚本/dashboard_server.py" %*
if %errorlevel% neq 0 pause
