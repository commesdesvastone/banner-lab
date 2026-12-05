@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Program is not installed yet. Run INSTALL.bat first.
  pause & exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" main.py
