@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe run_arcanum.py --data-dir .\.arcanum-dev-profile --debug