@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE=python"
)

echo === Compilation d'Arcanum en .exe avec Nuitka ===
"%PYTHON_EXE%" packaging\build_nuitka.py %*
if errorlevel 1 (
    echo.
    echo [ERREUR] La compilation Nuitka a echoue.
    exit /b 1
)

echo.
echo [OK] Termine !
endlocal
