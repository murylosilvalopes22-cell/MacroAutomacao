@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "publicar_github.py" %*
) else (
    python "publicar_github.py" %*
)
