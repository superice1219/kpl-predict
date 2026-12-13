@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "分析脚本/publish_pages.py" %*
echo.
pause
