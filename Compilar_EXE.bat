@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   COMPILANDO MACROAUTOMACAO PARA PROGRAMA EXECUTAVEL (MacroAutomacao.exe)
echo ============================================================================
echo.

if not exist ".venv\Scripts\pyinstaller.exe" (
    echo Instalando compilador PyInstaller no ambiente .venv...
    ".venv\Scripts\pip.exe" install pyinstaller
)

:: Se o usuario colocou uma imagem 'icone.png', converte automaticamente para 'icone.ico'
if exist "icone.png" (
    echo Convertendo icone.png para icone.ico em alta definicao...
    ".venv\Scripts\python.exe" -c "from PIL import Image; img = Image.open('icone.png').convert('RGBA'); img.save('icone.ico', format='ICO', sizes=[(256,256), (128,128), (64,64), (48,48), (40,40), (32,32), (24,24), (20,20), (16,16)])"
)

echo Gerando executavel unico a partir do MacroAutomacao.spec...
taskkill /F /IM MacroAutomacao.exe >nul 2>&1
timeout /t 1 /nobreak >nul

".venv\Scripts\pyinstaller.exe" --noconfirm --clean MacroAutomacao.spec

if exist "dist\MacroAutomacao.exe" (
    copy /y "dist\MacroAutomacao.exe" "MacroAutomacao.exe" >nul
    echo.
    echo ============================================================================
    echo   [SUCESSO] Programa compilado: MacroAutomacao.exe
    echo   Com icone personalizado aplicado!
    echo ============================================================================
) else (
    echo.
    echo [ERRO] Falha ao compilar o executavel.
)
echo.
pause
