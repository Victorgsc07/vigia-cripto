@echo off
REM Solo para editar el panel con recarga en caliente (http://localhost:5173). Requiere el backend encendido.
cd /d "%~dp0..\frontend"
title Vigia Cripto - panel (desarrollo)
npm run dev
