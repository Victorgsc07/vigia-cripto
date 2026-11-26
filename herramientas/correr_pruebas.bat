@echo off
cd /d "%~dp0..\backend"
set PYTHONIOENCODING=utf-8
title Vigia Cripto - pruebas
".venv\python.exe" -m pytest -v -p no:cacheprovider > "%~dp0..\evidencia\pytest_ultimo.txt" 2>&1
type "%~dp0..\evidencia\pytest_ultimo.txt"
pause
