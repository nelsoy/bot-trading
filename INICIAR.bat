@echo off
chcp 65001 >nul
title Bot de trading SIMULADO
cd /d "%~dp0"
set PYTHONUTF8=1
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 goto conpy
python -c "import sys" >nul 2>nul
if not errorlevel 1 goto conpython
echo No encontre Python. Instalalo desde https://www.python.org/downloads/
echo y marca la casilla "Add python.exe to PATH". Luego abre este archivo otra vez.
pause
exit /b 1
:conpy
py -3 lanzador.py
pause
exit /b
:conpython
python lanzador.py
pause
