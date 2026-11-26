@echo off
cd /d "%~dp0..\backend"
set PYTHONIOENCODING=utf-8
title Vigia Cripto - entrenar activos
".venv\python.exe" -u entrenar_activos.py %* > "%~dp0..\evidencia\entrenamiento_activos.log" 2>&1
type "%~dp0..\evidencia\entrenamiento_activos.log"
pause
