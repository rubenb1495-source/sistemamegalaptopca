@echo off
chcp 65001 >nul
title MESH MEGALAPTOP - Extractor de Diagnostico, Preparacion y Reparaciones Adicionales (31 Columnas)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0mesh_megalaptop.ps1"
echo.
pause
