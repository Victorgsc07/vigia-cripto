@echo off
cd /d "%~dp0..\backend"
set PYTHONIOENCODING=utf-8
title Vigia Cripto - probar Ollama
".venv\python.exe" -m app.herramientas probar-ollama > "%~dp0..\evidencia\evidencia_ollama.txt" 2>&1
type "%~dp0..\evidencia\evidencia_ollama.txt"
pause
