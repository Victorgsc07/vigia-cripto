@echo off
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
title Vigia Cripto - demo
"%~dp0..\backend\.venv\python.exe" -u "%~dp0demo_vigia.py" %*
pause
