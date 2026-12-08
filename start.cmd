@echo off
chcp 65001 >nul
title Air Quality Monitor
cd /d "%~dp0"
echo ============================================
echo   Air Quality Monitor - start services
echo   MySQL + Flask, then open:
echo   http://localhost:5000
echo ============================================
echo.
echo Keep this window open while using the system.
echo Press Ctrl+C to stop.
echo.
wsl -u root bash /data/start_services.sh
echo.
echo ============================================
echo   Service stopped.
echo ============================================
pause
