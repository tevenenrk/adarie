@echo off
rem Uruchomienie z kodu źródłowego (bez budowania exe) – po wykonaniu build_windows.bat lub
rem po ręcznym: python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
cd /d "%~dp0"
if exist .venv\Scripts\pythonw.exe (
  start "" .venv\Scripts\pythonw.exe run_adarie.py %*
) else (
  start "" pythonw run_adarie.py %*
)
