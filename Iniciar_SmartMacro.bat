@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title SmartMacro Vision - Inicializador e Instalador Automatico

:: ============================================================================
:: 1. Verifica se o ambiente virtual (.venv) ja existe e funciona neste PC
:: ============================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import cv2, mss, pynput, PIL, numpy, webview, certifi" >nul 2>&1
    if !errorlevel! equ 0 (
        echo [OK] Ambiente pronto! Iniciando SmartMacro Vision...
        start "" ".venv\Scripts\pythonw.exe" "smart_macro.py"
        exit /b 0
    ) else (
        echo [AVISO] O ambiente .venv veio de outro computador ou esta incompleto.
        echo Recriando ambiente virtual para este computador...
        rmdir /s /q ".venv" >nul 2>&1
    )
)

echo ============================================================================
echo   PRIMEIRA EXECUCAO NESTE COMPUTADOR - CONFIGURANDO AUTOMATICAMENTE
echo ============================================================================
echo.

:: ============================================================================
:: 2. Procura uma instalacao real do Python 3 no computador
:: ============================================================================
set "PY_CMD="

:: Tenta pelos caminhos padrao do instalador oficial / winget
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
    "C:\Python310\python.exe"
    "C:\Program Files\Python312\python.exe"
    "C:\Program Files\Python311\python.exe"
) do (
    if not defined PY_CMD (
        if exist "%%~P" (
            "%%~P" -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
            if !errorlevel! equ 0 set "PY_CMD=%%~P"
        )
    )
)

:: Tenta pelo launcher py.exe ou python no PATH (ignorando o atalho vazio da Microsoft Store)
if not defined PY_CMD (
    py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
    if !errorlevel! equ 0 set "PY_CMD=python"
)

:: ============================================================================
:: 3. Se nao tiver Python instalado, instala automaticamente via Winget!
:: ============================================================================
if not defined PY_CMD (
    echo [1/3] Python 3 nao encontrado neste PC. Instalando Python 3.12 automaticamente...
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
        set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    ) else (
        echo.
        echo [ERRO] Nao foi possivel localizar/instalar o Python automaticamente.
        echo Baixe e instale o Python 3.12 em: https://www.python.org/downloads/
        pause
        exit /b 1
    )
)

echo [1/3] Python encontrado: !PY_CMD!

:: ============================================================================
:: 4. Cria a pasta .venv e baixa todos os requerimentos do requirements.txt
:: ============================================================================
echo [2/3] Criando ambiente virtual isolado (.venv)...
if "!PY_CMD!"=="py -3" (
    py -3 -m venv .venv
) else if "!PY_CMD!"=="python" (
    python -m venv .venv
) else (
    "!PY_CMD!" -m venv .venv
)

if not exist ".venv\Scripts\pip.exe" (
    echo [ERRO] Falha ao criar o ambiente virtual .venv.
    pause
    exit /b 1
)

echo [3/3] Baixando e instalando os requerimentos (OpenCV, MSS, Pynput, Pillow, OCR)...
echo       Aguarde, isso leva cerca de 30 a 60 segundos apenas na primeira vez...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\pip.exe" install -r requirements.txt

if !errorlevel! neq 0 (
    echo.
    echo [ERRO] Ocorreu um problema ao baixar os requerimentos. Verifique sua conexao com a internet.
    pause
    exit /b 1
)

echo.
echo ============================================================================
echo   INSTALACAO CONCLUIDA COM SUCESSO! ABRINDO O PROGRAMA...
echo ============================================================================
start "" ".venv\Scripts\pythonw.exe" "smart_macro.py"
exit /b 0
