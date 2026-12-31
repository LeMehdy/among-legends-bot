@echo off
rem Lance DOGaming et le relance s'il s'arrete tout seul. Ctrl+C pour l'arreter.
chcp 65001 >nul
title DOGaming
cd /d "%~dp0"
rem Reglages propres a ce PC, jamais envoyes sur GitHub.
if exist "data\reglages.cmd" call "data\reglages.cmd"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\..\.venv\Scripts\python.exe"
:go
"%PY%" -m web
if errorlevel 4 goto again
if errorlevel 3 goto open
if errorlevel 1 goto again
goto :eof
:again
echo Le site s'est arrete. Nouvel essai dans 5 secondes.
ping -n 6 127.0.0.1 >nul
goto go
:open
echo DOGaming est deja ouvert dans une autre fenetre. Celle-ci va se fermer.
ping -n 9 127.0.0.1 >nul
