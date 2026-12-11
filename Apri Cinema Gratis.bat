@echo off
rem Aggiorna i film di oggi (se i dati hanno piu di qualche ora) e apre la pagina.
cd /d "%~dp0"
python aggiorna.py
start "" "%~dp0index.html"
