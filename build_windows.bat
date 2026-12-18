@echo off
rem Budowanie przenośnej wersji Adarie na Windows (wymaga Python 3.10+).
rem Wynik: dist\Adarie\Adarie.exe
setlocal
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt || goto :error
python packaging\get_tessdata.py || goto :error
pyinstaller packaging\adarie.spec --noconfirm || goto :error
copy /y packaging\CZYTAJ_MNIE.txt dist\Adarie\ >nul
echo.
echo Gotowe: dist\Adarie\Adarie.exe
pause
exit /b 0
:error
echo Blad budowania.
pause
exit /b 1
