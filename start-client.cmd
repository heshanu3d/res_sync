@echo off
cd /d "%~dp0"
start "" /b pythonw.exe "%~dp0ui\main.py" client
